# ROS 2 Memory Lab

**A test bench for robot memory.** Plug in a writer, retriever, consolidator, or database and compare what the policy can recall from the same sensor history. The memory layer returns answers with evidence. The policy still decides what to do.

[Watch the evidence trail](#see-it-run) · [Run the demo](#quickstart) · [Explore the architecture](#how-it-works) · [Read the results](#what-we-measured)

![ROS 2 Memory Lab architecture: capture observations, write and consolidate memory, store events and facts, then retrieve evidence for the policy.](docs/assets/memory-flow.svg)

## See it run

**Native ROS 2 Jazzy → rosbag2 MCAP → memory recall.** In the captured run, a publisher reported a cup on the shelf, then in the drawer. The recorder split the stream across two MCAP files.

| When we asked | What Memory Lab returned |
| --- | --- |
| While the next bag file was still open | **Shelf**, citing observation `2` in the first file |
| After both files were finalized | **Drawer**, citing observation `4` in both memory modes |
| Full recording readback | **1, 2, 3, 4**, each recovered exactly once |

[Captured report](verification/results/readme-demo/report.json) · [Recorder log](verification/results/readme-demo/recorder.log) · [Publisher ledger](verification/results/readme-demo/publisher-ledger.json) · [Replayable MCAP](verification/results/readme-demo/native-mcap.zip) ([checksum](verification/results/readme-demo/SHA256SUMS))

The run used real ROS 2 messages with scripted observations, not a camera or robot. [Reproduce the Jazzy test](verification/native-jazzy.md#reproduce) or inspect the [four prior runs](verification/results/jazzy-native-canary.json).

## Quickstart

The Python demo runs without ROS, a GPU, or a model. From the repo root on a POSIX host with Python 3.10+:

```sh
export PYTHONPATH="$PWD/src"
OUT="$(mktemp -d)"
python3 -m robot_memory demo --root "$OUT/pick" --seed 7 --mode always_on
python3 -m robot_memory compare --root "$OUT/comparison" --seed 7
python3 -m unittest discover -s tests -v
```

The Pick demo reports a slip supported by `pick-7:5` and a last-known location of **rack** supported by `pick-7:8`. Look in `$OUT/pick/result.json` for the answers and `$OUT/pick/evidence/pick-7/` for the underlying observations.

## How it works

- **Capture independently.** Keep raw sensor history separate from the events and facts the memory algorithms produce.
- **Swap components.** Configure how episodic events and semantic facts are written, stored, consolidated, and retrieved. Start with the [sample config](examples/config.json) or [custom retriever](examples/custom_retriever.py).
- **Keep the policy in control.** Recall is bounded by a deadline and a cutoff on eligible observations. The response includes evidence IDs or a non-answer status. A model can propose a memory without making it authoritative.

[Architecture and API contracts](docs/architecture.md) · [Related systems](docs/prior-art.md)

## What we measured

We held the observation history, question, evidence cutoff, and deadline fixed. Only the timing of memory processing changed: **on demand** vs. **pre-indexed**.

| Synthetic replay condition | On demand | Pre-indexed |
| --- | ---: | ---: |
| 128 observations; moved cup; 5 ms deadline; no added contention | 2.43 ms median recall | 0.65 ms median recall |
| Shared CPU with one competing process; 5 ms deadline | 11/128 correct and on time | 104/128 correct and on time |
| Same shared-CPU test; 20 ms deadline | 128/128 correct and on time | 128/128 correct and on time |

Pre-indexing moved work ahead of the query; it did not make the system free to run. In the first condition it used 3.99 ms median CPU before the query. Under contention the misses were timeouts, not wrong answers. These are local structured-fixture measurements, not hard real-time guarantees or robot success rates.

[Methods, raw runs, and reproduction](verification/README.md) · [CPU stress test](verification/cpu-pressure.md) · [Acceptance checks](verification/acceptance.md)

## Scope

The repo includes an optional [ROS 2 shadow node](ros2/shadow_node.py) and a separate [sensor recorder](ros2/record_sensors.sh). The native demo uses a test-specific adapter; it does not automatically turn arbitrary bag topics into memory evidence. Live cameras, VLM inference, physical manipulation, and long-duration retention have not been verified.

For development handoffs, see the [milestone ledger](docs/milestones.md) and [agent briefs](prompts/).
