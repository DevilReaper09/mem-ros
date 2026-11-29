"""Bounded repeatability check of the synthetic compare entry point."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def check_fixture(stdout, seed):
    try:
        payload = json.loads(stdout)
        if payload["schema"] != "robot-memory.pair.v1" or payload["matched_input"] is not True:
            return "unmatched comparison"
        arms = payload["arms"]
        names = ("always_on", "task_only")
        if set(arms) != set(names):
            return "missing comparison arm"
        queries = []
        for mode, written in zip(names, (10, 0)):
            arm = arms[mode]
            if arm["manifest_sha256"] != payload["manifest_sha256"] or arm["writer_samples"] != written:
                return "trace or writer count mismatch"
            if arm["slip_window"] != {"status": "complete", "ids": [f"pick-{seed}:{i}" for i in (3, 4, 5)]}:
                return "split evidence mismatch"
            rows = arm["queries"]
            if len(rows) != 2:
                return "wrong recall count"
            queries.append([r["query"] for r in rows])
            for row, seq in zip(rows, (5, 8)):
                answer = row["answer"]
                if (row["correct"] is not True or answer["value"] != row["expected"]
                        or answer["status"] != "ok" or answer["evidence"] != [f"pick-{seed}:{seq}"]
                        or not 0 <= row["elapsed_ms"] <= row["query"]["deadline_ms"]):
                    return "wrong, ungrounded, or late recall"
        if queries[0] != queries[1]:
            return "mismatched decision prefixes"
    except (ValueError, KeyError, TypeError) as exc:
        return f"malformed comparison output ({type(exc).__name__})"
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trials", type=int, default=12)
    p.add_argument("--interval", type=float, default=300, help="seconds between trials")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--out", type=Path, required=True, help="new JSONL path")
    args = p.parse_args()
    if not 1 <= args.trials <= 120 or not 0 <= args.interval <= 900 or (args.trials - 1) * args.interval > 27000:
        p.error("require 1–120 trials, 0–900 s interval, no more than 7.5 h scheduled waits")
    root = Path(__file__).resolve().parents[1]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONPATH=str(root / "src"))
    failed = 0
    with args.out.open("x", encoding="utf-8") as log:
        def save(record):
            log.write(json.dumps({"utc": stamp(), **record}) + "\n")
            log.flush()

        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
                                  capture_output=True, text=True, check=False)
        save({"kind": "start", "scope": "synthetic", "trials": args.trials,
              "interval_s": args.interval, "revision": revision.stdout.strip() or None})
        for i in range(args.trials):
            begin = time.monotonic()
            seed = args.seed + i
            with tempfile.TemporaryDirectory(prefix="memory-lab-soak-") as scratch:
                cmd = [sys.executable, "-m", "robot_memory", "compare", "--root", scratch, "--seed", str(seed)]
                try:
                    run = subprocess.run(cmd, cwd=root, env=env, text=True, capture_output=True,
                                         timeout=60, check=False)
                    reason = check_fixture(run.stdout, seed) if run.returncode == 0 else "nonzero CLI exit"
                    ok = reason is None
                    result = {"exit": run.returncode, "reason": reason, "stdout": run.stdout[-100000:],
                              "stderr": run.stderr[-20000:]}
                except subprocess.TimeoutExpired:
                    ok = False
                    result = {"exit": None, "reason": "timeout"}
            failed += not ok
            save({"kind": "trial", "index": i + 1, "seed": seed, "ok": ok,
                  "elapsed_s": round(time.monotonic() - begin, 4), **result})
            if i + 1 < args.trials:
                time.sleep(max(0.0, args.interval - (time.monotonic() - begin)))
        save({"kind": "complete", "completed": args.trials, "failed": failed})
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
