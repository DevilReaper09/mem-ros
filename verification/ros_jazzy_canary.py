"""Record a local DDS marker to native MCAP, decode its ROS CDR and recall it."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time

import rclpy
from rclpy.duration import Duration
from rclpy.serialization import deserialize_message
from rclpy.utilities import get_rmw_implementation_identifier
from rosbag2_py import ConverterOptions, SequentialReader, StorageOptions
from std_msgs.msg import String

from robot_memory import Config, Memory, Query, SensorSample

TOPIC = "/object/location"


def read_native(source):
    reader = SequentialReader()
    reader.open(StorageOptions(uri=str(source), storage_id="mcap"), ConverterOptions("", ""))
    types = {t.name: (t.type, t.serialization_format) for t in reader.get_all_topics_and_types()}
    if types.get(TOPIC) != ("std_msgs/msg/String", "cdr"):
        raise RuntimeError(f"Unexpected topic type or encoding: {types}")
    rows = []
    while reader.has_next():
        topic, data, timestamp = reader.read_next()
        if topic == TOPIC:
            rows.append((timestamp, json.loads(deserialize_message(data, String).data)))
    return types, rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--split", action="store_true", help="require a native duration-triggered file split")
    args = p.parse_args()
    if os.environ.get("ROS_AUTOMATIC_DISCOVERY_RANGE") != "LOCALHOST" or not os.environ.get("ROS_DOMAIN_ID"):
        p.error("Set ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST and an unused ROS_DOMAIN_ID")
    args.out.mkdir(parents=True, exist_ok=False)
    root = args.out.resolve()
    bag = root / "recorded"
    # Publisher-side ground truth; marker IDs are independent of bag order.
    sent = [{"entity": "cup", "location": value, "fixture_seq": i}
            for i, value in enumerate(("shelf", "shelf", "drawer", "drawer"), 1)]
    (root / "expected.json").write_text(json.dumps(sent, indent=2) + "\n")
    rclpy.init()
    node = rclpy.create_node("memory_canary_source")
    pub = node.create_publisher(String, TOPIC, 10)
    open_segment_recall = None
    try:
        with (root / "recorder.log").open("w") as log:
            cmd = ["ros2", "bag", "record", "--storage", "mcap", "--output", str(bag),
                   "--topics", TOPIC]
            if args.split:
                cmd += ["--max-bag-duration", "1"]
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            try:
                stop = time.monotonic() + 25
                while not pub.get_subscription_count():
                    if proc.poll() is not None or time.monotonic() >= stop:
                        raise RuntimeError("Recorder did not subscribe; see recorder.log")
                    rclpy.spin_once(node, timeout_sec=.05)
                for marker in sent:
                    pub.publish(String(data=json.dumps(marker)))
                    rclpy.spin_once(node, timeout_sec=.05)
                    if args.split and marker["fixture_seq"] == 2:
                        time.sleep(1.35)
                    if args.split and marker["fixture_seq"] == 3:
                        # The split closes file 0 before opening file 1. Read
                        # only file 0, while the recorder is still active.
                        split_wait = time.monotonic() + 5
                        while len(list(bag.glob("*.mcap"))) < 2:
                            if proc.poll() is not None or time.monotonic() >= split_wait:
                                raise RuntimeError("Expected an active second bagfile")
                            time.sleep(.02)
                        first = sorted(bag.glob("*.mcap"))[0]
                        _, prefix = read_native(first)
                        if [m for _, m in prefix] != sent[:2] or proc.poll() is not None:
                            raise RuntimeError("Active split prefix differs from publisher ledger")
                        with Memory(Config(root / "sealed-prefix", mode="task_only")) as m:
                            for ts, row in prefix:
                                m.capture(SensorSample("prefix", row["fixture_seq"], ts, TOPIC, row))
                            m.flush()
                            a = m.recall(Query("prefix", "cup", "last_location", prefix[-1][0], 2, 1000))
                            if (a.status, a.value, a.evidence) != ("ok", "shelf", ("prefix:2",)):
                                raise RuntimeError(f"Incorrect sealed-prefix recall: {a}")
                        if proc.poll() is not None:
                            raise RuntimeError("Recorder exited before the live prefix recall finished")
                        open_segment_recall = {"value": a.value, "evidence": a.evidence, "while_recording": True}
                if not pub.wait_for_all_acked(Duration(seconds=5)):
                    raise RuntimeError("DDS publish acknowledgement timed out")
                # DDS ack is not proof of recorder callback completion; the
                # subsequent readback is the assertion.
                rclpy.spin_once(node, timeout_sec=.25)
            finally:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                    try:
                        proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                        raise
            if proc.returncode:
                raise RuntimeError(f"Recorder exited {proc.returncode}; see recorder.log")
        files = sorted(f.name for f in bag.glob("*.mcap"))
        if len(files) < (2 if args.split else 1):
            raise RuntimeError(f"Expected native bagfile split: {files}")
        types, rows = read_native(bag)
        if [m for _, m in rows] != sent:
            raise RuntimeError(f"Native MCAP readback does not exactly match sent ledger: {rows}")
        results = {}
        for mode in ("task_only", "always_on"):
            with Memory(Config(root / mode, mode=mode)) as mem:
                for timestamp, marker in rows:
                    mem.capture(SensorSample("canary", marker["fixture_seq"], timestamp, TOPIC, marker))
                mem.flush()
                last = rows[-1][0]
                if mode == "always_on":
                    mem.process("canary", len(sent), last)
                a = mem.recall(Query("canary", "cup", "last_location", last, len(sent), 1000))
                if (a.status, a.value, a.evidence) != ("ok", "drawer", ("canary:4",)):
                    raise RuntimeError(f"Incorrect recall in {mode}: {a}")
                results[mode] = {"status": a.status, "value": a.value, "evidence": a.evidence}
        report = {"scope": "local DDS -> rosbag2 MCAP -> native CDR -> SDK; structured markers, not camera or robot",
                  "rmw": get_rmw_implementation_identifier(), "recorded": len(rows), "type": types[TOPIC],
                  "bagfiles": files, "split_required": args.split, "open_segment_recall": open_segment_recall,
                  "ids": [m["fixture_seq"] for _, m in rows], "recall": results}
        (root / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
