<div align="center">

# mem-ros

**A ROS 2 SDK for building your own robot memory.**

Write the memory algorithm. mem-ros handles recording, evidence, deadlines and the policy-facing API.

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![ROS 2 Jazzy](https://img.shields.io/badge/ROS%202-Jazzy-22314E?logo=ros&logoColor=white)](https://docs.ros.org/en/jazzy/)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[**Quick start**](#quick-start) · [**Build your own**](#build-your-own-memory) · [**Examples**](#examples) · [**Docs**](docs/usage_guide.md) · [**Results**](#results) · [**Related work**](docs/prior-art.md)

<img src="docs/assets/kitchen-demo.svg" width="820" alt="Kitchen robot example: memory answers each question with cited sensor evidence, and returns unknown or timeout instead of guessing.">

</div>

## Why mem-ros?

A robot that remembers *"the mug slipped last time"* or *"I last saw the keys on the counter"* can make better decisions. But a memory that guesses, leaks future information into past decisions, or blocks the control loop is worse than none. mem-ros lets you build memory algorithms that are safe to put in a policy loop:

- 🧩 **Pluggable algorithms.** Writers, retrievers, consolidators and stores are small Python interfaces. You can swap in your own, from a simple rule to a vector-database or VLM pipeline, without touching the policy.
- 🔎 **Evidence for every answer.** Each answer cites `session:seq` observation IDs, re-verified against checksummed raw recordings before it's returned.
- ⏱️ **Deadline-bounded recall.** The caller gets an answer back within its deadline. A late result is reported as `timeout`, never returned as a delayed guess.
- 🕰️ **Causal by construction.** A query is pinned to what the robot knew at decision time, so later messages never leak into an earlier decision, and you can replay that decision exactly.
- 🤷 **Honest non-answers.** When memory can't answer reliably it returns `unknown`, `stale` or `conflict`, and the policy falls back to observing.
- 🛡️ **Model output is advisory.** A vision-language model can *propose* memories through a narrow client. Only trusted code can assert facts.
- 🤖 **From laptop to robot.** The core is pure Python with zero dependencies. The same plugin runs offline or inside the ROS 2 node, and records to JSONL or [MCAP](https://mcap.dev).

<p align="center">
  <img src="docs/assets/memory-flow.svg" width="820" alt="mem-ros architecture: capture observations, write and consolidate memory, store events and facts, then retrieve evidence for the policy.">
</p>

## Quick start

You need Python 3.10+ on macOS or Linux. You don't need ROS, a GPU or a model for this part.

```sh
git clone https://github.com/DevilReaper09/mem-ros.git && cd mem-ros
python3 -m venv .venv && source .venv/bin/activate
pip install -e .                        # add MCAP support with: pip install -e ".[mcap]"

python examples/kitchen_robot/run.py    # guided walkthrough, about 1 second
```

Use memory from your own code:

```python
from robot_memory import Config, Memory, Query, SensorSample

with Memory(Config(root="run")) as memory:
    memory.capture(SensorSample("run-1", seq=1, t_ns=100, topic="/pick/outcome",
                                payload={"entity": "mug", "outcome": "slip"}))
    memory.flush()                     # seal raw evidence
    memory.process("run-1", 1, 101)    # run the writer
    answer = memory.recall(Query("run-1", "mug", "last_outcome",
                                 as_of_ns=101, through_seq=1, deadline_ms=50))

print(answer.status, answer.value, answer.evidence)   # ok slip ('run-1:1',)
```

## Build your own memory

A memory algorithm is a class with one method. Here is a complete custom retriever:

```python
from robot_memory import Answer, Config, Memory, Registry

class LatestOnly:
    """Answer with the most recent matching event; abstain otherwise."""
    def retrieve(self, query, snapshot):
        events = [r for r in snapshot.records if r.kind == "event"]
        if snapshot.truncated or not events:
            return Answer("unknown", origin="latest")
        p = max(events, key=lambda r: r.proposal.observed_ns).proposal
        return Answer("ok", p.value, p.evidence, origin="latest")

registry = Registry().register("retriever", "latest", LatestOnly)
memory = Memory(Config("run", retriever="latest"), registry)
```

| Plugin | Implement | Built-in options |
| --- | --- | --- |
| **Writer** | `write(sample) -> proposals` | `pick_events`, `off` |
| **Retriever** | `retrieve(query, snapshot) -> Answer` | `evidence`, `index_only`, `off` |
| **Consolidator** | `consolidate(query, records) -> proposals` | `slip_count`, `off` |
| **Store** | `version`, `cursor`, `snapshot`, `commit`, `close` | `sqlite`, `volatile` |

Then run the same plugin on a ROS 2 robot:

```sh
source /opt/ros/jazzy/setup.bash
export PYTHONPATH="$PWD/src:$PWD/examples"
python ros2/shadow_node.py --root run --config examples/custom_retriever.json \
    --plugins custom_retriever:registry
ros2 service call /mem_ros/recall_last_outcome std_srvs/srv/Trigger
```

The [usage guide](docs/usage_guide.md) covers every interface, config option, CLI command and ROS 2 flag.

## Examples

| Example | What it shows | Run |
| --- | --- | --- |
| [Kitchen robot](examples/kitchen_robot/) | Eight scenarios: grasp slips, an object moved by a person, a wrong VLM guess, expiring facts, unknowns and timeouts | `python examples/kitchen_robot/run.py` |
| [Custom retriever](examples/custom_retriever.py) | Registering your own algorithm and loading it into the ROS 2 node | `python examples/custom_retriever.py` |
| Pick replay | A seeded failed-pick trace replayed through memory | `mem-ros demo --root /tmp/pick` |
| Mode comparison | The same trace with on-demand vs pre-indexed memory | `mem-ros compare --root /tmp/cmp` |

## Results

**Native ROS 2 Jazzy → rosbag2 MCAP → recall.** A ROS 2 publisher reported a cup on the shelf and then in the drawer, and rosbag2 split the stream across two MCAP files.

| When we asked | What mem-ros returned |
| --- | --- |
| While the second bag file was still open | **Shelf**, citing observation `2` in the first file |
| After both files were finalized | **Drawer**, citing observation `4`, in both memory modes |
| Full recording readback | **1, 2, 3, 4**, each recovered exactly once |

**On-demand vs pre-indexed memory.** The history, question, evidence cutoff and deadline were held fixed. Only *when* memory processing ran changed.

| Synthetic replay, 128 observations | On demand | Pre-indexed |
| --- | ---: | ---: |
| Median recall latency, 5 ms deadline, idle CPU | 2.43 ms | **0.65 ms** |
| Correct and on time, CPU shared with a competing process, 5 ms deadline | 11 / 128 | **104 / 128** |
| Same test with a 20 ms deadline | 128 / 128 | 128 / 128 |

Pre-indexing moves work ahead of the query rather than removing it: in the first row it spent a median 3.99 ms of CPU before the query. Under contention, every miss was a timeout, not a wrong answer.

The ROS 2 run used real ROS 2 messages with scripted content, not a camera or robot. The timing results are local measurements on synthetic fixtures, not real-time guarantees. [Methods and raw data](verification/README.md) · [CPU stress test](verification/cpu-pressure.md) · [ROS 2 run artifacts](verification/native-jazzy.md)

## Documentation

| | |
| --- | --- |
| [Usage guide](docs/usage_guide.md) | Python API, plugin interfaces, configuration, CLI, ROS 2 node |
| [Architecture](docs/architecture.md) | Data path, time model, evidence and consistency contracts |
| [Related work](docs/prior-art.md) | Comparison with ReMEmbR, eMEM, RobotMem, Hydra, KnowRob and others |
| [Verification](verification/README.md) | Benchmark methods, acceptance protocol, recorded results |

<details>
<summary><b>Repository layout</b></summary>

```text
src/robot_memory/   SDK: Memory, Query/Answer contracts, plugins, SQLite store, evidence log, CLI
examples/           kitchen robot walkthrough, custom retriever, sample configs
ros2/               ROS 2 Jazzy node (topics in, recall services out) and rosbag2 sensor recorder
verification/       benchmark scripts, acceptance protocol, recorded results
docs/               usage guide, architecture, related work
```

</details>

## Roadmap

- [x] Pluggable writer, retriever, consolidator and store interfaces
- [x] Checksummed JSONL and MCAP evidence log with causal, deadline-bounded recall
- [x] ROS 2 Jazzy node with custom plugin loading
- [ ] colcon/ament package with typed `.msg`/`.srv` interfaces, launch file and ROS parameters
- [ ] Generic topic ingestion (images, point clouds) with QoS allowlists
- [ ] Reference plugins backed by vector search and scene graphs (for example ReMEmbR- or Hydra-style)
- [ ] Disk-backed range index for multi-month recordings
- [ ] Process isolation for model-backed plugins

**Current limits.** The ROS 2 node ingests JSON pick and location messages over `std_msgs/String` and serves `last_outcome` and `last_location` through `std_srvs/Trigger`. Live cameras, VLM inference, physical manipulation and long-term retention have not been verified yet.

## Citation

If mem-ros is useful in your work, please cite it:

```bibtex
@software{rastogi2026memros,
  author = {Rastogi, Anant},
  title  = {mem-ros: A ROS 2 SDK for Building Robot Memory},
  year   = {2026},
  url    = {https://github.com/DevilReaper09/mem-ros}
}
```

## License

[MIT](LICENSE) © Anant Rastogi ([@DevilReaper09](https://github.com/DevilReaper09))
