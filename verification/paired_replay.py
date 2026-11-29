#!/usr/bin/env python3
"""Paired CPU-fixture probe, not ROS transport, a VLM, or a robot policy."""
import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import sqlite3
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from robot_memory import Config, Memory, Query, SensorSample  # noqa: E402

# Public plugin schema. A structured observation is given, not perceived.
TOPIC, FIELD, PREDICATE = "/object/location", "location", "last_location"
LABELS = ("shelf", "drawer")
BASE = 100_000_000_000
ARMS = ("task_only", "bounded_idle")
MODES = {"task_only": "task_only", "bounded_idle": "always_on"}
NS_TO_MS = 1e-6


def iso():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def encode(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(o):
    return hashlib.sha256(encode(o).encode("utf-8")).hexdigest()


def source_digest(directory):
    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(directory.rglob("*.py"))}


def make_trace(seed, changed, n):
    r = random.Random(seed)
    initial = seed % 2
    ground_truth = LABELS[(initial + int(changed)) % 2]
    trace = []
    # Before task: initial observation, intervening distractors, one further
    # observation of the target, then distractors. No oracle hints are given
    # to the writer or retriever; the harness alone holds ground_truth.
    for seq in range(1, n + 1):
        if seq == 1:
            entity, value = "target", LABELS[initial]
        elif seq == n - 2:
            entity, value = "target", ground_truth
        else:
            entity, value = "distractor-" + str(r.randrange(5)), r.choice(LABELS)
        trace.append({"session": "episode", "seq": seq, "t_ns": BASE + seq * 1_000_000,
                      "topic": TOPIC, "payload": {"entity": entity, FIELD: value}})
    return trace, ground_truth


def disk_bytes(path):
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def watch():
    return time.perf_counter_ns(), time.process_time_ns()


def elapsed(start):
    w, c = watch()
    return {"wall_ms": round((w - start[0]) * NS_TO_MS, 6),
            "cpu_ms": round((c - start[1]) * NS_TO_MS, 6)}


def qtile(values, p):
    return sorted(values)[max(0, math.ceil(len(values) * p) - 1)]


def answer_evidence(evidence):
    def convert(e):
        if dataclasses.is_dataclass(e):
            return dataclasses.asdict(e)
        if isinstance(e, (str, int, float, bool, dict, list, tuple)) or e is None:
            return e
        return str(e)
    return [convert(e) for e in evidence]


def run_arm(arm, trace, truth, deadline_ms):
    with tempfile.TemporaryDirectory(prefix="memory-paired-") as tmp:
        path = Path(tmp)
        start = watch()
        cfg = Config(root=path, mode=MODES[arm], segment_size=4, read_limit=4096, write_limit=len(trace))
        receipts = []
        with Memory(cfg) as mem:
            for sample in trace:
                receipts.append(mem.capture(SensorSample(**sample)))
            mem.flush()
            ingestion = elapsed(start)
            cutoff = trace[-1]
            i_start = watch()
            if arm == "bounded_idle":
                mem.process("episode", cutoff["seq"], cutoff["t_ns"])
            prep = elapsed(i_start) if arm == "bounded_idle" else {"wall_ms": 0.0, "cpu_ms": 0.0}
            qstart = watch()
            answer = mem.recall(Query("episode", "target", PREDICATE, cutoff["t_ns"],
                                      cutoff["seq"], deadline_ms=deadline_ms))
            # Deadline is externally scored. Even a correct late answer is a miss.
            observed_finish_ns = time.perf_counter_ns()
            latency_ns = observed_finish_ns - qstart[0]
            qcpu_ms = round((time.process_time_ns() - qstart[1]) * NS_TO_MS, 6)
            evidence = answer_evidence(answer.evidence)
            status = str(answer.status)
            value = answer.value
            # A correct guess without the last observed target record is not
            # a grounded last-location answer.
            last_target = next(x for x in reversed(trace) if x["payload"]["entity"] == "target")
            correct_source = f'{last_target["session"]}:{last_target["seq"]}'
            valid_ids = {f'{x["session"]}:{x["seq"]}' for x in trace}
            groundable = status == "ok" and correct_source in evidence and all(x in valid_ids for x in evidence)
            supported = groundable and value == truth
            false_answer = status == "ok" and value != truth
            within = latency_ns <= deadline_ms * 1_000_000
            open_bytes = disk_bytes(path)
        total = elapsed(start)
        closed_bytes = disk_bytes(path)
        # Audit stored content only AFTER closing the measured run. No
        # pre-query read-through warms a cache for either arm.
        with Memory(cfg) as audit:
            window = audit.read_window("episode", trace[0]["t_ns"], cutoff["t_ns"]+1, cutoff["seq"])
        readback = [{k: getattr(sample, k) for k in trace[0]} for sample in window.samples]
        if window.status != "complete" or readback != trace or receipts != [f'episode:{x["seq"]}' for x in trace]:
            raise RuntimeError("stored trace/ingest receipts differ; paired comparison invalid")
        return {
            "arm": arm, "mode": MODES[arm], "status": status, "value": value, "origin": str(answer.origin),
            "expected": truth, "expected_evidence_id": correct_source, "evidence": evidence, "input_delivered": len(receipts), "fixture_readback_count": len(readback), "fixture_delivery_loss": len(trace)-len(readback), "readback_sha256": digest(readback), "idle_process_calls": int(arm == "bounded_idle"),
            "observed_answer_correct": supported, "false_answer": false_answer,
            "without_grounded_answer": not groundable, "met_wall_deadline": within,
            "correct_by_deadline": supported and within, "latency_ms": round(latency_ns * NS_TO_MS, 6),
            "query_cpu_ms": qcpu_ms, "ingest_wall_ms": ingestion["wall_ms"], "ingest_cpu_ms": ingestion["cpu_ms"],
            "idle_wall_ms": prep["wall_ms"], "idle_cpu_ms": prep["cpu_ms"], "total_wall_ms": total["wall_ms"],
            "total_cpu_ms": total["cpu_ms"], "open_store_bytes": open_bytes,
            "closed_store_bytes": closed_bytes, "sensor_transport_drops": None,
        }


def aggregate(rows):
    out = []
    for scenario, budget in sorted({(row["scenario"], row["deadline_ms"]) for row in rows}):
        for arm in ARMS:
            group = [r for r in rows if (r["scenario"], r["deadline_ms"], r["arm"]) == (scenario, budget, arm)]
            vals = lambda key: [r[key] for r in group]
            out.append({"scenario": scenario, "deadline_ms": budget, "arm": arm, "n": len(group),
                        "correct_by_deadline": sum(vals("correct_by_deadline")),
                        "grounded_correct": sum(vals("observed_answer_correct")), "grounded_wrong": sum(vals("false_answer")),
                        "no_grounded_answer": sum(vals("without_grounded_answer")), "wall_deadline_misses": len(group) - sum(vals("met_wall_deadline")),
                        "latency_p50_ms": qtile(vals("latency_ms"), .5), "latency_p95_ms": qtile(vals("latency_ms"), .95),
                        "peak_latency_ms": max(vals("latency_ms")), "idle_cpu_p50_ms": qtile(vals("idle_cpu_ms"), .5),
                        "query_cpu_p50_ms": qtile(vals("query_cpu_ms"), .5), "total_cpu_p50_ms": qtile(vals("total_cpu_ms"), .5),
                        "disk_closed_p50_bytes": qtile(vals("closed_store_bytes"), .5)})
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="new directory; refuses to reuse one")
    p.add_argument("--seeds", type=int, default=12, help="number of consecutive seeds, starting at 0")
    p.add_argument("--frames", type=int, default=16, help="synthetic observations per trace, not images")
    p.add_argument("--deadlines-ms", type=int, nargs="+", default=[5, 100])
    a = p.parse_args(argv)
    if not 1 <= a.seeds <= 256 or not 4 <= a.frames <= 256 or len(a.deadlines_ms) > 4 or not all(1 <= d <= 10000 for d in a.deadlines_ms) or len(set(a.deadlines_ms)) != len(a.deadlines_ms):
        p.error("require 1-256 seeds, 4-256 observations, 1-4 distinct integer deadlines (1..10000 ms)")
    a.out.mkdir(parents=True, exist_ok=False)
    rows, manifest = [], {
        "utc_started": iso(), "scope": "local paired structured-observation fixture; no ROS/DDS, video, model, or robot",
        "command": [sys.executable, *sys.argv], "python": sys.version, "platform": platform.platform(),
        "sqlite": sqlite3.sqlite_version, "sources_sha256": source_digest(ROOT / "src"),
        "benchmark_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "truth": {"no_change": "target last observed at its initial location",
                  "changed": "target last observed at the other location"},
        "accepted_inputs_per_arm": a.frames, "seeds": list(range(a.seeds)), "deadlines_ms": a.deadlines_ms,
        "budgets": {"query": "same external wall deadline within a pair", "read_limit": 4096, "segment_size": 4,
                    "write_limit": a.frames, "idle": "one explicit writer tick per bounded-idle episode; zero for on-demand"},
        "paired": "same ordered trace and query cutoff; independent fresh store for each condition and deadline",
        "notes": ["CPU is process CPU time, not isolated hardware utilization; disk bytes are logical file sizes, not physical writes.",
                  "Grounding requires the latest target observation ID and no invalid or future evidence ID.",
                  "Only in-process emitted synthetic input counts are directly known; ROS transport loss is not observable.",
                  "One cold-store query per arm; OS caches are not flushed; alternate arm order on consecutive seeds.",
                  "No 'winner' release threshold. Timings are observations on this machine, not real-time guarantees."],
    }
    (a.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    with (a.out / "traces.jsonl").open("w") as traces, (a.out / "rows.jsonl").open("w", buffering=1) as raw:
        for seed in range(a.seeds):
            for changed in (False, True):
                trace, truth = make_trace(seed, changed, a.frames)
                h = digest(trace)
                scenario = "changed" if changed else "no_change"
                traces.write(encode({"seed": seed, "scenario": scenario, "digest": h, "trace": trace, "truth": truth}) + "\n")
                for j, deadline in enumerate(a.deadlines_ms):
                    order = ARMS if (seed + j + int(changed)) % 2 == 0 else ARMS[::-1]
                    for index, arm in enumerate(order):
                        result = run_arm(arm, trace, truth, deadline)
                        row = dict(seed=seed, scenario=scenario, deadline_ms=deadline, run_order=index+1, trace_sha256=h,
                                   cutoff_seq=trace[-1]["seq"], cutoff_ns=trace[-1]["t_ns"], **result)
                        rows.append(row)
                        raw.write(encode(row) + "\n")
    summary = aggregate(rows)
    (a.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(encode({"complete": True, "n_rows": len(rows), "n_pairs": len(rows)//2, "out": str(a.out)}))


if __name__ == "__main__":
    main()
