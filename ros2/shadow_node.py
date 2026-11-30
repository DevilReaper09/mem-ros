"""mem-ros ROS 2 Jazzy node. Run inside a sourced, compatible ROS 2 environment.

Subscribes to two std_msgs/String JSON observation topics, never publishes robot commands.
Exposes read-only std_srvs/Trigger services for a single configured entity. Run rosbag2
independently for full-fidelity, original sensor CDR; it is not the SDK's JSON evidence.
"""

from __future__ import annotations
import argparse
from dataclasses import asdict, replace
import importlib
import json
from pathlib import Path
import queue
import threading
import uuid

from robot_memory import Config, Memory, Query, Registry, SensorSample

TOPICS = ("/pick/outcome", "/object/location")


def load(a, p):
    cfg = Config.from_file(a.config, root=a.root) if a.config else Config(a.root, topics=TOPICS)
    if not set(TOPICS) <= set(cfg.topics):
        p.error(f"config topics must include {', '.join(TOPICS)}")
    cfg = replace(cfg, mode=a.mode or cfg.mode, evidence_format=a.format or cfg.evidence_format)
    registry = None
    if a.plugins:
        module, _, attr = a.plugins.partition(":")
        registry = getattr(importlib.import_module(module), attr or "registry")()
        if not isinstance(registry, Registry):
            p.error("--plugins must name a function that returns a robot_memory.Registry")
    return cfg, registry


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--entity", default="cup")
    p.add_argument("--config", type=Path, help="robot-memory.config.v1 JSON")
    p.add_argument(
        "--plugins", help="module:function returning a Registry with your memory plugins"
    )
    p.add_argument("--mode", choices=["always_on", "task_only"])
    p.add_argument("--format", choices=["jsonl", "mcap"])
    p.add_argument(
        "--session",
        default="shadow-" + uuid.uuid4().hex[:12],
        help="unique per recording/clock epoch",
    )
    p.add_argument("--queue-cap", type=int, default=64)
    p.add_argument("--deadline-ms", type=float, default=100)
    a, ros_args = p.parse_known_args(argv)
    if not 1 <= a.queue_cap <= 65536:
        p.error("--queue-cap must be in 1..65536")
    Query(a.session, a.entity, "last_outcome", 0, 0, a.deadline_ms)
    cfg, registry = load(a, p)
    try:
        import rclpy
        from rclpy.node import Node
        from rclpy.callback_groups import MutuallyExclusiveCallbackGroup
        from rclpy.executors import MultiThreadedExecutor
        from std_msgs.msg import String
        from std_srvs.srv import Trigger
    except ImportError:
        p.exit(
            2,
            "Requires sourced ROS 2 Jazzy (rclpy, std_msgs, std_srvs); no native ROS runtime detected.\n",
        )
    with Memory(cfg, registry) as mem:
        if mem.seal_version(a.session):
            p.error("existing session; choose a fresh --session for a new clock epoch")
        rclpy.init(args=ros_args)
        node = Node("robot_memory_shadow")
        capture_group = MutuallyExclusiveCallbackGroup()
        query_group = MutuallyExclusiveCallbackGroup()
        pending = queue.Queue(a.queue_cap)
        stop = threading.Event()
        lock = threading.Lock()
        state = {
            "received": 0,
            "accepted": 0,
            "queue_dropped": 0,
            "invalid": 0,
            "last_seq": 0,
            "last_t": 0,
            "fault": False,
        }

        def receive(topic, msg):
            # Deliberately small, typed marker API. Never put unbounded sensor bytes on this callback.
            with lock:
                state["received"] += 1
                seq = state["received"]
            try:
                if len(msg.data) > 8192:
                    raise ValueError("oversized marker")
                payload = json.loads(msg.data)
                sample = SensorSample(
                    a.session, seq, node.get_clock().now().nanoseconds, topic, payload
                )
                pending.put_nowait(sample)
            except queue.Full:
                with lock:
                    state["queue_dropped"] += 1
            except (TypeError, ValueError):
                with lock:
                    state["invalid"] += 1

        def capture_loop():
            try:
                while not stop.is_set() or not pending.empty():
                    try:
                        s = pending.get(timeout=0.1)
                    except queue.Empty:
                        mem.flush()  # expose a short idle tail without waiting for the next task
                        continue
                    mem.capture(s)
                    with lock:
                        state.update(
                            accepted=state["accepted"] + 1,
                            last_seq=s.seq,
                            last_t=s.t_ns,
                        )
                mem.flush()
            except Exception as e:
                with lock:
                    state["fault"] = True
                node.get_logger().error(f"capture halted: {e}")

        def writer_loop():
            try:
                while not stop.wait(0.15):
                    with lock:
                        seq = state["last_seq"]
                        t = state["last_t"]
                    if seq:
                        mem.process(a.session, seq, t)
            except Exception as e:
                with lock:
                    state["fault"] = True
                node.get_logger().error(f"writer halted: {e}")

        def status(pred, _request, response):
            with lock:
                s = state.copy()
            if s["fault"]:
                answer = {
                    "status": "unavailable",
                    "detail": "adapter fault",
                    "evidence": [],
                }
            else:
                query = Query(
                    a.session,
                    a.entity,
                    pred,
                    node.get_clock().now().nanoseconds,
                    s["last_seq"],
                    a.deadline_ms,
                )
                answer = asdict(mem.client().recall(query))
            response.success = answer["status"] == "ok"
            response.message = json.dumps(
                {"session": a.session, "answer": answer, "ingress": s}
            )
            return response

        _subscriptions = [
            node.create_subscription(
                String,
                topic,
                lambda msg, t=topic: receive(t, msg),
                10,
                callback_group=capture_group,
            )
            for topic in TOPICS
        ]
        _services = [
            node.create_service(
                Trigger,
                "/mem_ros/recall_" + pred,
                lambda req, res, pred=pred: status(pred, req, res),
                callback_group=query_group,
            )
            for pred in ("last_outcome", "last_location")
        ]
        capture = threading.Thread(target=capture_loop, name="evidence-spool")
        worker = threading.Thread(target=writer_loop, name="memory-index")
        capture.start()
        worker.start()
        executor = MultiThreadedExecutor(num_threads=2)
        executor.add_node(node)
        node.get_logger().info(f"Read-only shadow recorder: {a.session} ({cfg.mode})")
        try:
            executor.spin()
        except KeyboardInterrupt:
            pass
        finally:
            executor.shutdown()
            stop.set()
            capture.join()
            worker.join()
            node.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()


if __name__ == "__main__":
    main()
