"""Negatively test callbacks, input availability and commit availability independently."""
from pathlib import Path
import tempfile
import threading
import time
import unittest

from robot_memory import Config, Memory, Proposal, Query, Registry, select_action
from robot_memory.model import Answer

from tests.test_public_memory import BASE, ask, observation, tick


class WorkersAndSnapshots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_throwing_reader_abstains_and_slot_is_reusable(self):
        class CrashOnce:
            def __init__(self):
                self.broken = True
            def retrieve(self, query, snapshot):
                if self.broken:
                    self.broken = False
                    raise RuntimeError("synthetic plugin failure")
                return Answer("unknown")
        plugin = CrashOnce()
        reg = Registry(); reg.register("retriever", "crash_once", lambda: plugin)
        with Memory(Config(root=self.root, retriever="crash_once", read_slots=1), registry=reg) as mem:
            mem.capture(observation(1, "slip")); tick(mem)
            failed = ask(mem)
            self.assertEqual("unavailable", failed.status)
            self.assertEqual("observe", select_action(failed))
            self.assertEqual("unknown", ask(mem).status)

    def test_blocked_reader_abandons_late_answer_and_refuses_extra_work(self):
        entered, released, finished = threading.Event(), threading.Event(), threading.Event()
        class BlockOnce:
            def retrieve(self, query, snapshot):
                if not entered.is_set():
                    entered.set()
                    released.wait(2.0)  # finite secondary watchdog
                    finished.set()
                return Answer("unknown")
        reg = Registry(); reg.register("retriever", "blocked", BlockOnce)
        with Memory(Config(root=self.root, retriever="blocked", read_slots=1), registry=reg) as mem:
            mem.capture(observation(1, "slip")); tick(mem)
            start = time.monotonic()
            try:
                abandoned = ask(mem, deadline=50)
                self.assertTrue(entered.is_set())
                self.assertEqual("timeout", abandoned.status)
                self.assertEqual("observe", select_action(abandoned))
                self.assertLess(time.monotonic()-start, 1.0, "caller waited for the stalled callback")
                saturated = ask(mem, deadline=100)
                self.assertEqual("unavailable", saturated.status)
                self.assertEqual("observe", select_action(saturated))
            finally:
                released.set()
            self.assertTrue(finished.wait(1.0))
            until = time.monotonic() + 1.0
            while True:
                fresh = ask(mem, deadline=100)
                if fresh.status == "unknown" or time.monotonic() > until:
                    break
                time.sleep(.005)
            self.assertEqual("unknown", fresh.status)
            self.assertEqual("timeout", abandoned.status)  # late output cannot mutate returned answer

    def test_pin_metadata_version_when_two_commits_share_seq_and_time(self):
        with Memory(Config(root=self.root, retriever="index_only")) as mem:
            for i in (1, 2):
                mem.capture(observation(i, "ok"))
            mem.flush()
            def assert_location(value, source, seq):
                mem.assert_fact(Proposal("trial","cup","place",value,BASE+2,source,(f"trial:{seq}",)),
                                committed_ns=BASE+4, through_seq=2)
            assert_location("drawer", "operator-a", 1)
            original = mem.recall(Query("trial","cup","place",BASE+5,2,1000))
            self.assertEqual(("ok","drawer"), (original.status,original.value))
            self.assertIsNotNone(original.version)
            assert_location("shelf", "operator-b", 2)
            self.assertEqual("conflict", mem.recall(Query("trial","cup","place",BASE+5,2,1000)).status)
            pinned = mem.recall(Query("trial","cup","place",BASE+5,2,1000,as_of_version=original.version,
                                      as_of_seal=original.seal_version))
            self.assertEqual((original.status, original.value, original.evidence),
                             (pinned.status, pinned.value, pinned.evidence))

    def test_pin_seal_version_cannot_gain_raw_evidence_after_finalization(self):
        with Memory(Config(root=self.root, segment_size=3, mode="task_only")) as mem:
            mem.capture(observation(1, "slip"))
            before = ask(mem)
            self.assertNotEqual("ok", before.status)
            mem.flush()
            self.assertEqual("slip", ask(mem).value)
            old = mem.recall(Query("trial", "cup", "last_outcome", BASE+100, 1, 1000,
                                   as_of_version=before.version, as_of_seal=before.seal_version))
            self.assertNotEqual("ok", old.status)
            self.assertFalse(old.evidence)

    def test_store_can_change_without_changing_query_or_input(self):
        for rev in ("sqlite", "volatile"):
            with self.subTest(rev), Memory(Config(root=self.root / rev, store=rev)) as mem:
                mem.capture(observation(1, "slip")); tick(mem)
                a = ask(mem)
                self.assertEqual(("ok", "slip", ("trial:1",)), (a.status,a.value,a.evidence))

    def test_consolidator_swap_changes_only_requested_derived_summary(self):
        for rule, expected in (("off", "unknown"), ("slip_count", "ok")):
            with self.subTest(rule), Memory(Config(root=self.root / rule, consolidator=rule,
                                                  retriever="index_only")) as mem:
                for i, value in enumerate(("slip", "ok", "slip"), 1):
                    mem.capture(observation(i, value))
                tick(mem, seq=3)
                mem.consolidate("trial", "cup", BASE+103, 3)
                summary = mem.recall(Query("trial", "cup", "known_slip_count", BASE+105, 3, 1000))
                self.assertEqual(expected, summary.status, repr(summary))
                if expected == "ok":
                    self.assertEqual(2, summary.value)
                    self.assertTrue({"trial:1", "trial:3"}.issubset(summary.evidence))
                self.assertEqual("slip", ask(mem, seq=3, t=BASE+105).value)

    def test_a_writer_failure_cannot_half_commit_a_batch_or_skip_it_on_retry(self):
        class TripOnSecond:
            fail = True
            def write(self, sample):
                if sample.seq == 2 and self.fail:
                    raise RuntimeError("synthetic writer failure midway through batch")
                return (Proposal(sample.session, sample.payload["entity"], "tag",
                                 sample.payload["outcome"], sample.t_ns, "test", (sample.id,)),)
        plugin = TripOnSecond()
        reg = Registry(); reg.register("writer", "trip", lambda:plugin)
        with Memory(Config(root=self.root, writer="trip", retriever="index_only"), registry=reg) as mem:
            for i in (1,2):
                mem.capture(observation(i, "slip" if i == 1 else "ok", entity=f"cup{i}"))
            mem.flush()
            original = mem.version
            try:
                mem.process("trial",2,BASE+3)
            except RuntimeError:
                pass
            self.assertEqual(original, mem.version)
            for i in (1,2):
                self.assertEqual("unknown",mem.recall(Query("trial",f"cup{i}","tag",BASE+4,2,1000)).status)
            plugin.fail = False
            mem.process("trial",2,BASE+5)
            for i,val in ((1,"slip"),(2,"ok")):
                a = mem.recall(Query("trial",f"cup{i}","tag",BASE+6,2,1000))
                self.assertEqual(("ok",val,(f"trial:{i}",)),(a.status,a.value,a.evidence))

    def test_pluggable_typed_writer_can_save_episode_fact_and_non_authoritative_proposal(self):
        from robot_memory import WriteRequest
        class Typed:
            def write(self,s):
                def prop(predicate,value):
                    return Proposal(s.session,s.payload["entity"],predicate,value,s.t_ns,"trusted-test",(s.id,))
                return (WriteRequest("event",prop("pick_observed",True)),
                        WriteRequest("fact",prop("handle_texture","rough"),s.t_ns+8),
                        WriteRequest("proposal",prop("unverified_guess","pink")))
        reg=Registry(); reg.register("writer","typed",Typed)
        with Memory(Config(root=self.root,writer="typed",retriever="index_only"),registry=reg) as mem:
            mem.capture(observation(1,"ok")); tick(mem,t=BASE+2)
            def q(pred,t=BASE+3):
                return mem.recall(Query("trial","cup",pred,t,1,1000))
            event=q("pick_observed"); fact=q("handle_texture")
            self.assertEqual((True, ("trial:1",)), (event.value,event.evidence))
            self.assertEqual(("ok","rough",("trial:1",)),(fact.status,fact.value,fact.evidence))
            self.assertEqual("stale",q("handle_texture",BASE+10).status)
            self.assertEqual("unknown",q("unverified_guess").status)

    def test_zero_deadline_proposal_has_no_commit_and_healthy_retries_are_idempotent(self):
        from robot_memory import ProposalDeadline
        with Memory(Config(root=self.root)) as mem:
            mem.capture(observation(1,"ok")); mem.flush()
            p=Proposal("trial","cup","model_guess","red",BASE+1,"vlm",("trial:1",))
            v=mem.version
            with self.assertRaises(ProposalDeadline) as canceled:
                mem.client().propose_memory(p,committed_ns=BASE+2,deadline_ms=0)
            self.assertFalse(canceled.exception.may_have_committed)
            self.assertEqual(v, mem.version)
            first=mem.client().propose_memory(p,committed_ns=BASE+2,deadline_ms=1000)
            after=mem.version
            self.assertGreater(after,v)
            self.assertEqual(first,mem.client().propose_memory(p,committed_ns=BASE+2,deadline_ms=1000))
            self.assertEqual(after,mem.version)
            self.assertEqual("unknown",mem.recall(Query("trial","cup","model_guess",BASE+4,1,1000)).status)

    def test_nonexistent_future_snapshot_never_substitutes_current_answer(self):
        with Memory(Config(root=self.root)) as mem:
            mem.capture(observation(1,"slip")); tick(mem)
            self.assertEqual("slip",ask(mem).value)
            for kwargs in ({"as_of_version": mem.version+1},{"as_of_seal":mem.seal_version("trial")+1}):
                with self.subTest(kwargs):
                    a=mem.recall(Query("trial","cup","last_outcome",BASE+100,1,1000,**kwargs))
                    self.assertEqual("unavailable",a.status)
                    self.assertEqual("observe",select_action(a))
