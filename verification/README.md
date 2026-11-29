# What we verified

**Both schedules answered 192/192 queries correctly by their assigned deadline** in this labeled CPU fixture. Pre-indexing did not improve accuracy here. For a moved target among 128 observations at a 5 ms deadline, median recall took **2.43 ms on demand vs 0.65 ms after indexing**. The latter paid 3.99 ms of median idle CPU and used 102,233 rather than 57,177 bytes on disk. This is a shift in when work happens, not faster overall or a robotics result.

## What ran

- **Core:** 37 passed; 1 optional MCAP check skipped. **With MCAP installed:** 38 passed; 0 skipped. See [core log](results/tests-core.txt) and [MCAP log](results/tests-mcap.txt).
- The SDK and CLI checks cover interchangeable stages, two sessions, ID/clock/commit/segment boundaries, proposed vs trusted facts, stale/conflicting inputs, checked source bytes, cold restart, phase rollback, and fail-closed timeout, saturation and plugin failure. MCAP was decoded with a second reader; its messages are JSON, not ROS CDR.
- [Pre-run acceptance protocol](acceptance.md). [Flushed soak log](results/soak-smoke.jsonl): a short multi-round smoke; it is not evidence that a full night ran.

## Paired result by condition

Numbers below are measured local wall time (ms). Each cell contains 12 pairs on distinct fixture seeds, with one cold store and one query per arm per deadline. At n=12 nearest-rank p95 is the largest observed value.

| Observations | Target | Deadline | On-time correct, demand / idle | Demand p50 / p95 | Indexed p50 / p95 | Idle CPU p50 |
|---:|---|---:|:---:|---:|---:|---:|
| 16 | no change | 5 | 12/12 · 12/12 | 0.87 / 1.16 | 0.62 / 1.33 | 0.96 |
| 16 | no change | 100 | 12/12 · 12/12 | 0.86 / 1.60 | 0.61 / 0.79 | 0.99 |
| 16 | changed | 5 | 12/12 · 12/12 | 0.85 / 0.96 | 0.70 / 0.87 | 0.97 |
| 16 | changed | 100 | 12/12 · 12/12 | 0.79 / 0.92 | 0.61 / 0.91 | 0.96 |
| 128 | no change | 5 | 12/12 · 12/12 | 2.53 / 3.11 | 0.67 / 0.90 | 3.52 |
| 128 | no change | 100 | 12/12 · 12/12 | 2.52 / 3.82 | 0.67 / 1.05 | 3.73 |
| 128 | changed | 5 | 12/12 · 12/12 | 2.43 / 2.65 | 0.65 / 0.76 | 3.99 |
| 128 | changed | 100 | 12/12 · 12/12 | 2.44 / 3.20 | 0.68 / 0.83 | 3.49 |

Across both input sizes: 0 wrong returned labels, 0 answers without the required supporting observation, 0 external deadline misses, and 0 missing inputs in post-run fixture readback. **ROS transport drops: not measured.**

**What was held fixed.** Both arms received the identical ordered sensor observation IDs, payloads, cutoffs, query and reader. A target and up to five distinct distractor entities were observed; the target was last seen at its original or a changed location before two final distractor observations. The on-demand arm had the full eligible recording when queried. The other arm ran one configured writer tick, capped at the trace length, before the query. Each arm received a fresh store. Run order was counterbalanced by seed, scenario and deadline. After timing, the store was reopened and its full trace compared byte-canonically to the input digest.

**What the timing excludes.** Recall latency excludes ingest and indexing; both are recorded separately. CPU uses process CPU time, not hardware utilization. Disk is summed logical file sizes, not bytes written; open/closed figures are both in the raw rows. File caching, host load and scheduler jitter were not controlled. Inputs are structured, object identity is provided, and no real sensor stream, model inference, ROS transport, physical manipulation or day/week-long memory was tested.

## Inspect or repeat

- The measured SDK sources match commit `7b521cd` byte for byte. Later release fixes, including explicit rejection of a reserved semantic predicate, are covered by the final test logs; the latency table was not rerun to select more favorable results.
- Raw traces, manifests with SHA-256 fingerprints, per-query rows and summaries: [16 observations](results/paired16/) and [128 observations](results/paired128/). An [independent audit](results/paired-audit.jsonl) rederived known labels, trace/readback hashes and score denominators without importing the SDK.

From the checkout root (choose a new output path for every run):

```sh
export PYTHONPATH="$PWD/src" PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s tests -v
# In the optional MCAP environment (pip install ".[mcap]"): run the same suite.
OUT="$(mktemp -d)"
python3 verification/paired_replay.py --out "$OUT/paired16" --seeds 12 --frames 16 --deadlines-ms 5 100
python3 verification/paired_replay.py --out "$OUT/paired128" --seeds 12 --frames 128 --deadlines-ms 5 100
python3 verification/check_results.py "$OUT/paired16" "$OUT/paired128"
# Bounded, fail-fast repeat of the full suite; not a busy-loop or load test.
python3 verification/soak.py --output "$OUT/night.jsonl" --max-hours 8 --max-rounds 64 --interval-seconds 600
```

Measurement environment: Python 3.12.14, SQLite 3.53.1, Linux-6.18.57-x86_64-with-glibc2.41; MCAP-enabled test log used Python MCAP 1.6.0. No native ROS 2 runtime was present in the Python test environment. All stored traces in this folder are synthetic and safe to regenerate.
