#!/usr/bin/env python3
"""Bounded replay of the deterministic suite, not an uncontrolled load generator."""
import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SUITE = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def run_round(timeout, env):
    # A temporary file avoids accumulating child stdout in RAM. Keep only a tail
    # in the JSONL, including the unittest summary or diagnostic on failure.
    with tempfile.TemporaryFile() as output:
        child = subprocess.Popen(SUITE, cwd=ROOT, env=env, stdout=output,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        timed_out = False
        try:
            child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            if os.name == "posix":
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                child.kill()
            child.wait()
        except BaseException:
            if os.name == "posix":
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                child.kill()
            child.wait()
            raise
        nbytes = output.seek(0, os.SEEK_END)
        output.seek(max(0, nbytes - 8000))
        tail = output.read().decode("utf-8", "replace")
    matches = re.findall(r"^Ran (\d+) tests? in", tail, re.MULTILINE)
    n = int(matches[-1]) if matches else 0
    result = "timeout" if timed_out else "passed" if child.returncode == 0 and n else "failed"
    skipped = re.search(r"^OK \(skipped=(\d+)\)", tail, re.MULTILINE)
    row = {"status": result, "returncode": child.returncode, "tests": n,
           "skipped": int(skipped.group(1)) if skipped else 0, "output_bytes": nbytes}
    if result != "passed":
        row["output_tail"] = tail
    return row


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True, help="NEW JSONL file; refuses to overwrite")
    p.add_argument("--max-hours", type=float, default=8., help="wall-clock cap (0,12]")
    p.add_argument("--max-rounds", type=int, default=64, help="round cap [1,512]")
    p.add_argument("--interval-seconds", type=float, default=600., help="spacing after each completed round (0..3600)")
    p.add_argument("--round-timeout-seconds", type=float, default=120., help="hard wall cap for a suite (0,600]")
    args = p.parse_args(argv)
    options = (args.max_hours, args.interval_seconds, args.round_timeout_seconds)
    if not all(math.isfinite(x) for x in options) or not (0 < args.max_hours <= 12 and
        1 <= args.max_rounds <= 512 and 0 <= args.interval_seconds <= 3600 and
        0 < args.round_timeout_seconds <= 600):
        p.error("invalid bounds (see --help)")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    end = start + 3600 * args.max_hours
    with args.output.open("x", encoding="utf-8", buffering=1) as out:
        def emit(event, **kws):
            out.write(json.dumps({"kind": event, "utc": utc(), **kws}, sort_keys=True) + "\n")
            out.flush()
            os.fsync(out.fileno())

        emit("start", suite=SUITE, python=platform.python_version(), platform=platform.platform(),
             max_hours=args.max_hours, max_rounds=args.max_rounds,
             interval_s=args.interval_seconds, timeout_s=args.round_timeout_seconds)
        rounds = 0
        total_tests = 0
        reason = "max_rounds"
        code = 0
        try:
            for i in range(1, args.max_rounds + 1):
                left = end - time.monotonic()
                if left <= .05:
                    reason = "max_hours"
                    break
                tik = time.monotonic()
                response = run_round(min(left, args.round_timeout_seconds), env)
                rounds += 1
                total_tests += response["tests"]
                emit("round", round=i, duration_s=round(time.monotonic() - tik, 5), **response)
                if response["status"] != "passed":
                    reason, code = response["status"], 1
                    break
                if i < args.max_rounds:
                    time.sleep(min(args.interval_seconds, max(0, end-time.monotonic())))
        except KeyboardInterrupt:
            reason, code = "interrupted", 130
        emit("end", reason=reason, rounds=rounds, total_test_invocations=total_tests,
             duration_s=round(time.monotonic()-start, 5), exit=code)
    return code


if __name__ == "__main__":
    if os.name == "posix":
        def terminate(_signum, _frame):
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, terminate)
    raise SystemExit(main())
