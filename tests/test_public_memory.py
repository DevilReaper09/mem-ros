"""Fixture ground truth is set here, never by reading answers from a previous run."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from robot_memory import Config, Memory, Query, SensorSample, select_action


ROOT = Path(__file__).resolve().parents[1]
BASE = 100_000_000_000


def observation(seq, outcome, *, session="trial", entity="cup", stamp=None):
    return SensorSample(session, seq, BASE + seq if stamp is None else stamp,
                        "/pick/outcome", {"entity": entity, "outcome": outcome})


def ask(memory, *, seq=1, t=BASE + 100, session="trial",
        entity="cup", deadline=1000):
    return memory.recall(Query(session, entity, "last_outcome", t, seq, deadline_ms=deadline))


def tick(memory, *, seq=1, t=BASE + 100, session="trial"):
    memory.flush()
    return memory.process(session, seq, t)


def cli(*argv, timeout=15):
    return subprocess.run([sys.executable, "-m", "robot_memory", *argv],
                          cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
                          text=True, capture_output=True, timeout=timeout,
                          check=False)


class PublicMemory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = Config(root=self.root, segment_size=2)

    def assert_grounded(self, answer, expected):
        self.assertEqual(expected, answer.value, repr(answer))
        self.assertTrue(answer.evidence, repr(answer))

    def test_capture_process_recall_then_fallback_for_an_unseen_entity(self):
        with Memory(self.config) as mem:
            mem.capture(observation(1, "slip"))
            tick(mem)
            grounded = ask(mem)
            self.assert_grounded(grounded, "slip")
            self.assertEqual("retry_carefully", select_action(grounded))
            missing = ask(mem, entity="unobserved")
            self.assertNotEqual("slip", missing.value)
            self.assertEqual("observe", select_action(missing))

    def test_sessions_do_not_share_their_episodic_outcomes(self):
        with Memory(self.config) as mem:
            mem.capture(observation(1, "slip", session="trial"))
            mem.capture(observation(1, "ok", session="other"))
            tick(mem, session="trial")
            tick(mem, session="other")
            self.assert_grounded(ask(mem, session="trial"), "slip")
            self.assert_grounded(ask(mem, session="other"), "ok")

    def test_equal_timestamps_use_sequence_cutoff_not_just_wall_time(self):
        t = BASE + 3
        with Memory(self.config) as mem:
            mem.capture(observation(1, "ok", stamp=t))
            tick(mem, seq=1, t=t)
            mem.capture(observation(2, "slip", stamp=t))
            tick(mem, seq=2, t=t)
            self.assert_grounded(ask(mem, seq=1, t=t), "ok")
            self.assert_grounded(ask(mem, seq=2, t=t), "slip")

    def test_cold_restart_preserves_grounded_answer(self):
        with Memory(self.config) as mem:
            mem.capture(observation(1, "slip"))
            tick(mem)
            before = ask(mem)
            self.assert_grounded(before, "slip")
        with Memory(self.config) as reopened:
            after = ask(reopened)
            self.assert_grounded(after, "slip")
            self.assertEqual(before.evidence, after.evidence)

    def test_task_only_and_preread_use_same_evidence_for_unconstrained_query(self):
        answers = {}
        for mode in ("always_on", "task_only"):
            with Memory(Config(root=self.root / mode, mode=mode, segment_size=2)) as mem:
                for seq, value in enumerate(("ok", "ok", "slip"), 1):
                    mem.capture(observation(seq, value))
                mem.flush()
                if mode == "always_on":
                    mem.process("trial", 3, BASE + 10)
                answer = ask(mem, seq=3, t=BASE + 10)
                self.assert_grounded(answer, "slip")
                answers[mode] = answer.value
        self.assertEqual(answers["always_on"], answers["task_only"])

    def test_module_cli_runs_on_fresh_root_and_emits_json(self):
        proc = cli("demo", "--root", str(self.root / "demo"), "--seed", "7",
                   "--mode", "always_on")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIsInstance(json.loads(proc.stdout), dict)

    def test_cli_unknown_mode_is_not_silently_substituted(self):
        proc = cli("demo", "--root", str(self.root / "bad"),
                   "--mode", "typo_that_should_fail")
        self.assertNotEqual(0, proc.returncode, proc.stdout)
        self.assertIn("mode", proc.stderr.lower())
