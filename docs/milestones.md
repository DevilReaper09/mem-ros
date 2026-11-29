# Release gates

This is a **single-host research harness**, not a trained policy, a driver, or a robot controller. A gate closes on a reproducible artifact or observation, not a plan. Run commands from the checkout root.

| Order | Owner → reviewer | Gate | Evidence to inspect |
|---|---|---|---|
| 1 | Systems architect → robotics + QA | Each stage can be replaced behind a stable policy interface. Boundaries state what happens to late answers, stale beliefs and missing evidence. | [Architecture](architecture.md), [prior art](prior-art.md), [acceptance protocol](../verification/acceptance.md). |
| 2 | Robotics engineer → QA | Synthetic failed Pick spans a recording rotation. Demand-only and background arms can query the same trace. | Fresh `demo` and `compare` outputs using the [README commands](../README.md#try-the-pick-demo). |
| 3 | QA → PM | Independent tests compare to fixture truth, rule out future evidence, exercise recovery/fallback, and record observed limits. | [Tests](../tests/), [verification](../verification/). Native-ROS skips must be reported separately. |
| 4 | QA + robotics → PM | Optimize only if a repeatable bottleneck affects the target metric. No changes to the policy, input trace or deadline for the optimized arm. | Current measurements compare **when** to do the work, not two optimized implementations. No unmeasured speedup is claimed. |

## What was verified

- **Entry points:** On Linux x86-64, Python 3.12.14 and SQLite 3.53.1, the PM ran the README demo and comparison from new directories and the packaged `memory-lab` command outside the checkout. Seed 7's failed-pick evidence crossed two real output files. All three segment checksums matched their manifests. The matched input produced `slip` then `rack` (moved) or `shelf` (unchanged). The separate `simulate` command applied an authored retry transition.
- **Independent checks:** [Core log](../verification/results/tests-core.txt) and [with MCAP installed](../verification/results/tests-mcap.txt). The MCAP test opens actual MCAP files and checks message content; those messages contain fixture JSON, not ROS-native serialized messages. A missing optional dependency is a skip, not a pass.
- **Paired timing:** [16 observations](../verification/results/paired16/summary.json) and [128 observations](../verification/results/paired128/summary.json). Each run has 48 matched pairs: 12 seeds × two scene conditions × two deadlines. Inspect correctness by deadline alongside host-specific query latency, idle CPU and disk use. Both arms have the same recorded input. A faster query may simply have moved work before the question.

### Overnight verification

On **2026-11-29 at 06:06 UTC** two jobs started on a frozen copy of commit `7b521cd`. The suite passed its first 34 checks with real MCAP support and no skips; the first seeded CLI comparison also passed. **That is a start checkpoint, not an overnight completion.** Native ROS transport, later edits and hardware are not being verified by those two jobs. Initial timing manifests identify the exact source bytes.

To reproduce with fresh log paths (example uses the README’s `$RUN_DIR`):

```sh
python3 verification/soak.py --output "$RUN_DIR/suite.jsonl" --max-hours 6.5 --max-rounds 39 --interval-seconds 600 --round-timeout-seconds 90
python3 scripts/overnight.py --out "$RUN_DIR/compare.jsonl" --trials 30 --interval 720 --seed 19
```

These sample commands run in the foreground; use separate terminals to run them concurrently. The first repeats the **full suite**, including the MCAP test only if that dependency is installed. The second varies the seed on the **synthetic CLI comparison**. A start record alone means neither that a job is still running nor that it completed. Check the final JSONL record and failed/missing rounds.

**Go:** use the portable SDK to develop and compare compatible plugins on labeled traces. **No-go:** claims of improved manipulation, controller-rate guarantees, lifetime retention, or production readiness. Next gate: record and replay the same fixture with native Jazzy/rosbag2; verify source timestamps, QoS drops, split coverage and deadlines before trying a policy on hardware.

**Release/redistribution:** No project license has been selected for this local checkout. A dependency, paper or publicly readable repository is not permission to relicense its code or redistribute sensor logs. Choose a project license and check applicable notices and data rights before public release.
