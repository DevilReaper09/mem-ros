"""Replay one published synthetic trace at a time. Never overwrite a populated run."""

from __future__ import annotations
import argparse
from dataclasses import asdict, replace
from pathlib import Path
import json
import random
import time

from .model import Config, Query, SensorSample, canonical, digest
from .memory import Memory, select_action

BASE = 1_000_000_000
STEP = 1_000_000


def fixture(seed, condition):
    rng = random.Random(seed)
    session = f"pick-{seed}"
    old, new = rng.sample(["rack", "bin", "shelf", "tray"], 2)
    locations = [old, new if condition == "moved" else old]
    raw = [
        ("/object/location", {"entity": "cup", "location": locations[0]}),
        ("/camera", {"frame": 0, "visible": ["cup"]}),
        ("/joint_states", {"gripper": "closing"}),
        ("/camera", {"frame": 1, "visible": ["cup"]}),
        ("/pick/outcome", {"entity": "cup", "outcome": "slip"}),
        ("/joint_states", {"gripper": "open"}),
        ("/camera", {"frame": 2, "visible": ["cup"]}),
        ("/object/location", {"entity": "cup", "location": locations[1]}),
        ("/camera", {"frame": 3, "visible": []}),
        ("/joint_states", {"gripper": "idle"}),
    ]
    samples = [
        asdict(
            SensorSample(
                session, i, BASE + i * STEP, topic, payload, BASE + i * STEP - 10
            )
        )
        for i, (topic, payload) in enumerate(raw, 1)
    ]
    return {
        "schema": "robot-memory.pick-fixture.v1",
        "seed": seed,
        "condition": condition,
        "samples": samples,
        "checkpoints": [
            {"after": 6, "predicate": "last_outcome", "expected": "slip"},
            {"after": 10, "predicate": "last_location", "expected": locations[1]},
        ],
    }


def fresh(path):
    path.mkdir(parents=True, exist_ok=True)
    if any(path.iterdir()):
        raise ValueError("output directory is not empty; choose a fresh --root")


def run(cfg, trace, deadline):
    fresh(cfg.root)
    (cfg.root / "trace.json").write_bytes(canonical(trace) + b"\n")
    queries = []
    work = 0
    checkpoints = {v["after"]: v for v in trace["checkpoints"]}
    with Memory(cfg) as mem:
        for row in trace["samples"]:
            s = SensorSample(**row)
            mem.capture(s)
            if s.seq not in checkpoints:
                continue
            # Both schedules receive the identical seal, journal prefix and decision instant.
            mem.flush()
            t = s.t_ns + 1
            chk = checkpoints[s.seq]
            batch = mem.process(s.session, s.seq, t)
            work += batch
            q = Query(
                s.session, "cup", chk["predicate"], t, s.seq, deadline, task="pick"
            )
            start = time.perf_counter_ns()
            a = mem.client().recall(q)
            elapsed = (time.perf_counter_ns() - start) / 1e6
            queries.append(
                {
                    "query": asdict(q),
                    "answer": asdict(a),
                    "expected": chk["expected"],
                    "correct": a.status == "ok" and a.value == chk["expected"],
                    "policy_action": select_action(a)
                    if q.predicate == "last_outcome"
                    else None,
                    "elapsed_ms": round(elapsed, 4),
                }
            )
        cross = mem.read_window(
            trace["samples"][0]["session"], BASE + 3 * STEP, BASE + 6 * STEP, 6
        )
    result = {
        "schema": "robot-memory.demo.v1",
        "workload": "synthetic fixed-trace replay, not manipulation success",
        "seed": trace["seed"],
        "condition": trace["condition"],
        "mode": cfg.mode,
        "evidence_format": cfg.evidence_format,
        "manifest_sha256": digest(trace),
        "captured_samples": len(trace["samples"]),
        "writer_samples": work,
        "deadline_ms": deadline,
        "queries": queries,
        "slip_window": {"status": cross.status, "ids": [s.id for s in cross.samples]},
    }
    (cfg.root / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def simulate(cfg, seed, deadline):
    """Closed loop only in this explicit, two-state toy. No hardware or physics model."""
    fresh(cfg.root)
    s = f"toy-{seed}"
    history = []
    with Memory(cfg) as m:

        def event(seq, outcome):
            t = BASE + seq * STEP
            m.capture(
                SensorSample(
                    s, seq, t, "/pick/outcome", {"entity": "cup", "outcome": outcome}
                )
            )
            m.flush()
            m.process(s, seq, t, during_task=False)
            return t

        t = event(1, "slip")
        q = Query(s, "cup", "last_outcome", t, 1, deadline)
        a = m.client().recall(q)
        decision = select_action(a)
        next_state = "held" if decision == "retry_carefully" else "awaiting_observation"
        event(2, "held" if next_state == "held" else "not_retried")
        history = [
            {"state": "slipped", "observed": asdict(a), "policy_action": decision},
            {"state": next_state},
        ]
    out = {
        "schema": "robot-memory.toy-loop.v1",
        "workload": "authored two-state transition; not physics, hardware, or task success evidence",
        "steps": history,
    }
    (cfg.root / "result.json").write_text(json.dumps(out, indent=2) + "\n")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for sub in ("demo", "compare", "replay", "simulate"):
        p = commands.add_parser(sub)
        p.add_argument(
            "--root", type=Path, required=True, help="new empty output directory"
        )
        p.add_argument("--config", type=Path, help="robot-memory.config.v1 JSON")
        p.add_argument("--deadline-ms", type=float, default=100)
        p.add_argument("--format", choices=["jsonl", "mcap"], dest="format_")
        if sub != "compare":
            p.add_argument("--mode", choices=["always_on", "task_only"])
        if sub != "replay":
            p.add_argument("--seed", type=int, default=7)
            if sub != "simulate":
                p.add_argument(
                    "--condition", choices=["moved", "no_change"], default="moved"
                )
        else:
            p.add_argument("--trace", type=Path, required=True)
    a = parser.parse_args(argv)
    try:
        cfg = Config.from_file(a.config, root=a.root) if a.config else Config(a.root)
        if a.format_:
            cfg = replace(cfg, evidence_format=a.format_)
        if getattr(a, "mode", None):
            cfg = replace(cfg, mode=a.mode)
        # Validate input before writing anything.
        Query("validate", "cup", "last_outcome", 0, 0, a.deadline_ms)
        if a.command == "simulate":
            out = simulate(cfg, a.seed, a.deadline_ms)
        else:
            if a.command == "replay":
                tr = json.loads(a.trace.read_text())
                if tr.get("schema") != "robot-memory.pick-fixture.v1" or tr != fixture(
                    tr["seed"], tr["condition"]
                ):
                    raise ValueError(
                        "replay expects an unchanged, supported recorded Pick fixture"
                    )
            else:
                tr = fixture(a.seed, a.condition)
            if a.command == "compare":
                if (cfg.writer, cfg.retriever) != ("pick_events", "evidence"):
                    raise ValueError(
                        "this paired fixture validates only the pick_events/evidence algorithm pair"
                    )
                fresh(a.root)
                arms = {}
                for mode in ("always_on", "task_only"):
                    arms[mode] = run(
                        replace(cfg, root=a.root / mode, mode=mode), tr, a.deadline_ms
                    )
                out = {
                    "schema": "robot-memory.pair.v1",
                    "matched_input": arms["always_on"]["manifest_sha256"]
                    == arms["task_only"]["manifest_sha256"],
                    "manifest_sha256": digest(tr),
                    "arms": arms,
                }
                (a.root / "comparison.json").write_text(
                    json.dumps(out, indent=2) + "\n"
                )
            else:
                out = run(cfg, tr, a.deadline_ms)
        print(json.dumps(out, allow_nan=False, sort_keys=True))
    except (ValueError, TypeError, KeyError, RuntimeError, OSError) as e:
        parser.exit(2, f"memory-lab: {e}\n")
    return 0
