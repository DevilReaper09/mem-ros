"""Exercise sealed evidence and causal cutoffs while the SDK's next segment is open."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest

from robot_memory import Config, Memory, Query, SensorSample


class CaptureDuringRecall(unittest.TestCase):
    def test_recall_does_not_see_open_segment_or_change_a_pinned_result(self):
        session = "split"
        topic = "/object/location"
        for mode in ("task_only", "always_on"):
            with self.subTest(mode=mode), TemporaryDirectory() as d:
                cfg = Config(Path(d), mode=mode, segment_size=4)
                def sample(seq, location):
                    return SensorSample(session, seq, seq, topic,
                                        {"entity": "cup", "location": location})

                with Memory(cfg) as mem:
                    for seq in range(1, 5):
                        mem.capture(sample(seq, "shelf"))
                    mem.flush()
                    if mode == "always_on":
                        mem.process(session, 4, 4)
                    appeared, finish = Event(), Event()
                    failures = []
                    def producer():
                        try:
                            mem.capture(sample(5, "drawer"))
                            appeared.set()
                            if not finish.wait(5):
                                raise RuntimeError("recall did not finish")
                            for seq in range(6, 9):
                                mem.capture(sample(seq, "drawer"))
                            mem.flush()
                            if mode == "always_on":
                                mem.process(session, 8, 8)
                        except Exception as exc:
                            failures.append(exc)
                            appeared.set()

                    t = Thread(target=producer, daemon=True)
                    t.start()
                    try:
                        self.assertTrue(appeared.wait(5))
                        self.assertFalse(failures)
                        old = mem.recall(Query(session, "cup", "last_location", 4, 4, 1000))
                        self.assertEqual((old.status, old.value, old.evidence),
                                         ("ok", "shelf", ("split:4",)))
                        raw = mem.read_window(session, 0, 10, 8)
                        self.assertEqual([s.id for s in raw.samples],
                                         [f"split:{n}" for n in range(1, 5)])
                        self.assertEqual(1, old.seal_version)
                    finally:
                        finish.set()
                        t.join(5)
                    self.assertFalse(t.is_alive())
                    self.assertFalse(failures)
                    newest = mem.recall(Query(session, "cup", "last_location", 8, 8, 1000))
                    pinned = mem.recall(Query(session, "cup", "last_location", 4, 4, 1000,
                                              as_of_version=old.version, as_of_seal=old.seal_version))
                    self.assertEqual((newest.status, newest.value, newest.evidence),
                                     ("ok", "drawer", ("split:8",)))
                    self.assertEqual((pinned.status, pinned.value, pinned.evidence),
                                     (old.status, old.value, old.evidence))
                with Memory(cfg) as audit:
                    raw = audit.read_window(session, 0, 10, 8)
                    self.assertEqual("complete", raw.status)
                    self.assertEqual([s.id for s in raw.samples],
                                     [f"split:{n}" for n in range(1, 9)])
