# Shared-CPU stress test

The Memory Lab and one continuously runnable competitor were pinned to the same Linux CPU. Runs went baseline, loaded, loaded, baseline. Each run used 32 fixture seeds, changed and unchanged object locations, 128 observations per trace, three deadlines, and paired memory modes. The replay audit verified trace hashes, readback, evidence IDs, and scoring for all 1,536 query attempts. The two repeats reuse seeds; these are timings, not 128 independent task episodes per cell.

| Deadline | On demand, baseline | Pre-indexed, baseline | On demand, loaded | Pre-indexed, loaded |
|---:|---:|---:|---:|---:|
| 1 ms | 0/128 | 126/128 | 0/128 | 66/128 |
| 5 ms | 128/128 | 128/128 | 11/128 | 104/128 |
| 20 ms | 128/128 | 128/128 | 128/128 | 128/128 |

Counts are correct, evidence-backed answers returned by the external wall-clock deadline. All other answers reported timeout, and no incorrect answer or fixture readback loss was observed. Under load at 5 ms, p95 *return* time was 7.95 ms on demand and 6.84 ms pre-indexed, including timeouts. Thus the timeout is not a hard real-time bound on wall-clock return time. This setup does not measure live concurrent ROS traffic, algorithm-specific VLM compute, or manipulation.

A separate deterministic regression test checks that while the next evidence segment is still open, a query can cite an earlier sealed sample, and that a pinned historical answer survives after the later segment seals. The core suite found 38 passing tests and one optional MCAP test skipped on this host. Native bridge and recorder preflight found neither ROS 2 Jazzy nor its dependencies here, so the live path is not tested.

Repeat from the repository root on Linux with `taskset` available:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
OUT="$(mktemp -d)"
python3 verification/cpu_pressure.py --out "$OUT/pressure" --seeds 32
```

Output includes per-query JSONL, source hashes, per-condition summaries and an independent consistency audit. The comparison intentionally creates one temporary competing process and terminates it after each loaded run.
