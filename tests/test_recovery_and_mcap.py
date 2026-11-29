import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from robot_memory import Config, Memory

from tests.test_public_memory import BASE, ROOT, observation, ask, tick


class FixtureRecovery(unittest.TestCase):
    def test_abrupt_exit_with_an_open_segment_does_not_invent_a_seal(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = """
import os, sys
from robot_memory import Config, Memory, SensorSample
m=Memory(Config(root=sys.argv[1], segment_size=8))
m.capture(SensorSample('interrupted', 1, 10, '/pick/outcome', {'entity':'cup','outcome':'slip'}))
os._exit(17)
"""
            p = subprocess.run([sys.executable, "-c", code, tmp], cwd=ROOT,
                               env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
                               capture_output=True, timeout=10)
            self.assertEqual(17, p.returncode, p.stderr.decode())
            files = list(Path(tmp).rglob("*.open"))
            self.assertTrue(files)
            with self.assertRaises(Exception) as exc:
                with Memory(Config(root=tmp)):
                    pass
            self.assertIn("unfinished", str(exc.exception).lower())
            self.assertTrue(all(f.exists() for f in files))

    @unittest.skipUnless(importlib.util.find_spec("mcap"), "optional mcap Python package not installed")
    def test_real_mcap_container_has_correct_ids_times_topics_and_cross_split_slice(self):
        # The independent generic MCAP reader decodes the file's JSON payloads.
        # This is NOT ROS CDR data and does not exercise rosbag2/DDS.
        from mcap.reader import make_reader
        with tempfile.TemporaryDirectory() as tmp, Memory(Config(root=tmp, evidence_format="mcap", segment_size=2)) as mem:
            for i in range(1,5):
                sample = observation(i, "ok" if i<4 else "slip")
                mem.capture(sample)
            tick(mem, seq=4)
            wire = []
            paths = sorted(Path(tmp).rglob("*.mcap"))
            self.assertEqual(2,len(paths))
            for f in paths:
                with f.open("rb") as stream:
                    for _schema,ch,msg in make_reader(stream).iter_messages(log_time_order=False):
                        payload = json.loads(msg.data)
                        wire.append((ch.topic, ch.message_encoding, msg.log_time, payload["seq"]))
            self.assertEqual([("/pick/outcome", "json", BASE+i, i) for i in range(1,5)], wire)
            cross = mem.read_window("trial",BASE+2,BASE+4,4)
            self.assertEqual(("complete", [2,3]), (cross.status, [s.seq for s in cross.samples]))
            self.assertEqual("slip", ask(mem, seq=4).value)
