"""Boundary fixtures: chronology ≠ receipt order, hypotheses ≠ verified memory."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from robot_memory import Config, Memory, Proposal, Query, Registry, SensorSample, select_action

from tests.test_public_memory import BASE, ask, observation, tick


class Boundaries(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_capture_rejects_duplicate_conflicting_and_old_sequence_numbers(self):
        with Memory(Config(root=self.root)) as mem:
            orig = observation(3, "slip")
            self.assertEqual("trial:3", mem.capture(orig))
            for bad in (orig, observation(3, "ok"), observation(2, "ok")):
                with self.assertRaises(ValueError):
                    mem.capture(bad)
            tick(mem, seq=3)
            window = mem.read_window("trial", BASE, BASE+101, 3)
            self.assertEqual(["trial:3"], [s.id for s in window.samples])
            self.assertEqual("slip", ask(mem, seq=3).value)

    def test_late_earlier_stamp_cannot_rewrite_old_input_prefix(self):
        # Record 2 is available at the later journal prefix only. Its timestamp
        # predates the first record. Test raw history as well as the answer.
        with Memory(Config(root=self.root)) as mem:
            mem.capture(observation(1, "slip", stamp=BASE+5))
            tick(mem, seq=1, t=BASE+10)
            mem.capture(observation(2, "ok", stamp=BASE+2))
            tick(mem, seq=2, t=BASE+20)
            a = ask(mem, seq=1, t=BASE+20)
            self.assertEqual(("slip", ("trial:1",)), (a.value, a.evidence))
            window = mem.read_window("trial", BASE, BASE+21, 1)
            self.assertEqual(["trial:1"], [s.id for s in window.samples])
            # "Last observed" is observation-time, not arrival-time.
            b = ask(mem, seq=2, t=BASE+20)
            self.assertEqual("slip", b.value, repr(b))
            self.assertNotIn("trial:2", b.evidence)

    def test_unsealed_span_is_pending_then_exact_across_a_segment_boundary(self):
        with Memory(Config(root=self.root, segment_size=2)) as mem:
            for i in range(1, 4):
                mem.capture(observation(i, "ok"))
            partial = mem.read_window("trial", BASE+2, BASE+4, 3)
            self.assertEqual("pending", partial.status)
            # Do not expose unsealed row 3 as readable evidence.
            self.assertNotIn("trial:3", [s.id for s in partial.samples])
            mem.flush()
            full = mem.read_window("trial", BASE+2, BASE+4, 3)
            self.assertEqual("complete", full.status)
            self.assertEqual(["trial:2", "trial:3"], [s.id for s in full.samples])
            short = mem.read_window("trial", BASE+2, BASE+3, 3)
            self.assertEqual(["trial:2"], [s.id for s in short.samples])

    def test_count_bound_is_explicitly_partial(self):
        with Memory(Config(root=self.root, segment_size=2, read_limit=2)) as mem:
            for i in range(1, 5):
                mem.capture(observation(i, "ok"))
            mem.flush()
            window = mem.read_window("trial", BASE, BASE+8, 4)
            self.assertEqual("partial", window.status)
            self.assertEqual(2, len(window.samples))

    def test_missing_sealed_segment_never_authorizes_a_retry(self):
        with Memory(Config(root=self.root, segment_size=1)) as mem:
            mem.capture(observation(1, "slip"))
            tick(mem)
            self.assertEqual("retry_carefully", select_action(ask(mem)))
            # Simulate loss on local disk in this test's disposable store.
            segs = list((self.root / "evidence").rglob("*.jsonl"))
            self.assertEqual(1, len(segs))
            segs[0].rename(segs[0].with_suffix(".held"))
            window = mem.read_window("trial", BASE, BASE+2, 1)
            answer = ask(mem)
            self.assertEqual("unavailable", window.status)
            self.assertNotEqual("ok", answer.status, repr(answer))
            self.assertEqual("observe", select_action(answer))

    def test_proposed_belief_is_not_a_fact_and_expiry_is_explicit(self):
        cfg = Config(root=self.root, retriever="index_only")
        with Memory(cfg) as mem:
            mem.capture(observation(1, "ok"))
            mem.flush()
            proposal = Proposal("trial", "cup", "fragile", True, BASE+1, "model", ("trial:1",))
            mem.propose_memory(proposal, committed_ns=BASE+2)
            def belief(t):
                return mem.recall(Query("trial", "cup", "fragile", t, 1, 1000))
            self.assertEqual("unknown", belief(BASE+2).status)
            trusted = Proposal("trial", "cup", "fragile", True, BASE+1, "operator", ("trial:1",))
            mem.assert_fact(trusted, committed_ns=BASE+4, through_seq=1, valid_until_ns=BASE+10)
            self.assertEqual("unknown", belief(BASE+3).status)
            self.assertEqual(("ok", True), (belief(BASE+5).status, belief(BASE+5).value))
            self.assertEqual("stale", belief(BASE+11).status)

    def test_conflicting_sources_are_not_silently_last_write_wins(self):
        with Memory(Config(root=self.root, retriever="index_only")) as mem:
            for i in (1, 2):
                mem.capture(observation(i, "ok"))
            mem.flush()
            for i, obj, source in ((1, "drawer", "operator-a"), (2, "shelf", "operator-b")):
                mem.assert_fact(Proposal("trial", "cup", "place", obj, BASE+2, source,
                                         (f"trial:{i}",)), committed_ns=BASE+3, through_seq=2)
            answer = mem.recall(Query("trial", "cup", "place", BASE+4, 2, 1000))
            self.assertEqual("conflict", answer.status, repr(answer))
            self.assertEqual({"trial:1", "trial:2"}, set(answer.evidence))
            self.assertEqual("observe", select_action(answer))

    def test_config_selects_writer_and_retriever_independently(self):
        # A shared policy caller, raw trace and request; names in config only.
        for folder, writer, retriever, mode, status in (
                ("indexed", "pick_events", "index_only", "always_on", "ok"),
                ("no-writer", "off", "index_only", "always_on", "unknown"),
                ("raw-fallback", "pick_events", "evidence", "task_only", "ok"),
                ("no-reader", "pick_events", "off", "always_on", "unknown")):
            with self.subTest(folder):
                spec = self.root / f"{folder}.json"
                spec.write_text(json.dumps({"schema":"robot-memory.config.v1",
                                            "writer":writer, "retriever":retriever,"mode":mode}))
                with Memory(Config.from_file(spec, root=self.root / folder)) as mem:
                    mem.capture(observation(1, "slip"))
                    tick(mem)
                    a = ask(mem)
                    self.assertEqual(status, a.status, repr(a))
                    self.assertEqual("retry_carefully" if status=="ok" else "observe", select_action(a))

    def test_unknown_plugin_names_fail_instead_of_falling_back(self):
        for k in ("writer", "retriever", "consolidator", "store"):
            with self.subTest(k):
                with self.assertRaises((ValueError, KeyError)):
                    with Memory(Config(root=self.root / k, **{k: "misspelled"})):
                        pass

    def test_deadline_zero_abstains_even_when_observation_is_present(self):
        with Memory(Config(root=self.root)) as mem:
            mem.capture(observation(1, "slip")); tick(mem)
            a = ask(mem, deadline=0)
            self.assertEqual("timeout", a.status)
            self.assertEqual("observe", select_action(a))

    def test_future_sensor_time_is_not_evidence_even_if_already_ingested(self):
        with Memory(Config(root=self.root, segment_size=1)) as mem:
            mem.capture(observation(1, "ok", stamp=BASE+1))
            mem.capture(observation(2, "slip", stamp=BASE+1000))
            tick(mem, seq=2, t=BASE+100)
            early = ask(mem, seq=2, t=BASE+100)
            self.assertEqual(("ok", ("trial:1",)), (early.value,early.evidence))
            tick(mem, seq=2, t=BASE+1001)
            late = ask(mem, seq=2, t=BASE+1001)
            self.assertEqual(("slip", ("trial:2",)), (late.value,late.evidence))

    def test_untrusted_client_cannot_assert_a_fact_or_cite_another_entity(self):
        with Memory(Config(root=self.root)) as mem:
            mem.capture(observation(1,"ok",entity="other"))
            mem.flush()
            client=mem.client()
            self.assertFalse(hasattr(client, "assert_fact"))
            bad=Proposal("trial","cup","fragile",True,BASE+1,"model",("trial:1",))
            with self.assertRaises(ValueError):
                client.propose_memory(bad, committed_ns=BASE+2)

    def test_compare_and_swap_rejects_stale_commit_without_hiding_newer_fact(self):
        with Memory(Config(root=self.root)) as mem:
            mem.capture(observation(1,"ok")); mem.flush()
            old = mem.version
            p=Proposal("trial","cup","fragile",True,BASE+1,"operator",("trial:1",))
            key=mem.assert_fact(p,committed_ns=BASE+3,expected_version=old)
            current=mem.version
            self.assertNotEqual(old,current)
            other=Proposal("trial","cup","fragile",False,BASE+1,"another",("trial:1",))
            with self.assertRaises(RuntimeError):
                mem.assert_fact(other,committed_ns=BASE+3,expected_version=old)
            self.assertEqual(current, mem.version)
            self.assertEqual(key,mem.assert_fact(p,committed_ns=BASE+3))
            self.assertEqual(current,mem.version)
            a=mem.recall(Query("trial","cup","fragile",BASE+4,1,1000))
            self.assertEqual(("ok",True,("trial:1",)),(a.status,a.value,a.evidence))

    def test_on_disk_checksum_detects_changed_bytes_without_a_missing_file(self):
        with Memory(Config(root=self.root, segment_size=1)) as mem:
            mem.capture(observation(1,"slip")); tick(mem)
            path=next((self.root / "evidence").rglob("*.jsonl"))
            raw=path.read_bytes()
            self.assertIn(b"slip", raw)
            path.write_bytes(raw.replace(b"slip",b"okay"))
            a=ask(mem)
            self.assertEqual("unavailable", a.status)
            self.assertEqual("observe",select_action(a))

    def test_expired_semantic_fact_cannot_hide_a_newer_last_observation(self):
        # A trusted fact producer tries to use the built-in observation predicate.
        # Reject the namespace collision or keep observations independent; never
        # answer "stale" while a newer visible sensor observation is available.
        with Memory(Config(root=self.root)) as mem:
            def location(seq, place):
                return SensorSample("trial", seq, BASE+seq, "/object/location",
                                    {"entity":"cup", "location":place})
            mem.capture(location(1,"shelf")); tick(mem, seq=1, t=BASE+1)
            revision=Proposal("trial","cup","last_location","shelf",BASE+1,
                              "operator",("trial:1",))
            try:
                mem.assert_fact(revision,committed_ns=BASE+1,valid_until_ns=BASE+2)
            except ValueError:
                pass  # explicit rejection of the reserved observation predicate is valid
            mem.capture(location(3,"drawer")); tick(mem, seq=3, t=BASE+3)
            answer=mem.recall(Query("trial","cup","last_location",BASE+4,3,1000))
            self.assertEqual(("ok","drawer",("trial:3",)),(answer.status,answer.value,answer.evidence))
