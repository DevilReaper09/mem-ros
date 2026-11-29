#!/usr/bin/env python3
"""Run matched synthetic replay with and without one competing process on the same Linux CPU."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys

from check_results import check


@contextmanager
def contender(cpu):
    child = subprocess.Popen(
        ["taskset", "-c", str(cpu), sys.executable, "-u", "-c",
         "print('ready'); x=1\nwhile True: x=(x*1664525+1013904223)&0xffffffff"],
        stdout=subprocess.PIPE, text=True,
    )
    try:
        if child.stdout.readline().strip() != "ready":
            raise RuntimeError("Could not start pinned CPU contender")
        yield child
    finally:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        child.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seeds", type=int, default=24)
    a = parser.parse_args()
    if not 1 <= a.seeds <= 256:
        parser.error("--seeds must be 1–256")
    cpu = min(os.sched_getaffinity(0))
    a.out.mkdir(parents=True, exist_ok=False)
    replay = Path(__file__).with_name("paired_replay.py").resolve()
    audits = []
    for run, loaded in enumerate((False, True, True, False), start=1):
        folder = a.out / f"{run}-{'loaded' if loaded else 'baseline'}"
        cmd = ["taskset", "-c", str(cpu), sys.executable, str(replay),
               "--out", str(folder), "--frames", "128", "--seeds", str(a.seeds),
               "--deadlines-ms", "1", "5", "20"]
        if loaded:
            with contender(cpu) as child:
                subprocess.run(cmd, check=True, timeout=300)
                if child.poll() is not None:
                    raise RuntimeError("CPU contender did not survive through the trial")
        else:
            subprocess.run(cmd, check=True, timeout=300)
        audits.append(dict(check(folder), loaded=loaded))
    (a.out / "audit.json").write_text(json.dumps({
        "core": cpu, "schedule": "baseline/load/load/baseline",
        "contender": "one continuously runnable child sharing benchmark CPU",
        "scope": "structured synthetic replay, no ROS transport, VLM or robot",
        "audits": audits,
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
