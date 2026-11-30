<div align="center">

# mem-ros

**A ROS 2 SDK for building your own robot memory.**

Write the memory algorithm. mem-ros handles recording, evidence, deadlines and the policy-facing API.

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![ROS 2 Jazzy](https://img.shields.io/badge/ROS%202-Jazzy-22314E?logo=ros&logoColor=white)](https://docs.ros.org/en/jazzy/)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[**Quick start**](#quick-start) · [**Build your own**](#build-your-own-memory) · [**Simulation**](#simulation) · [**Examples**](#examples) · [**Docs**](docs/usage_guide.md) · [**Related work**](docs/prior-art.md)

<img src="docs/assets/house-sim.svg" width="820" alt="House simulation: a robot patrols rooms while a person moves objects; three memory algorithms answer fetch requests with cited evidence.">

<sub>A robot patrols a house while a person moves things around. When asked to fetch an object, it asks memory where to look. Three memory algorithms answer from the same history, and each answer cites the sensor reading behind it.</sub>

</div>

## Why it's useful

Robots and embodied AI agents forget. Ask one to fetch the keys, and without memory it searches room by room. Bolting a memory onto a robot is risky: memory that guesses, uses information the robot didn't have yet, or stalls the control loop makes decisions worse.

mem-ros is the layer between a robot's sensors and its decision-making. It turns sensor history into answers the robot can safely act on, and lets you plug in and compare your own memory algorithms.

> **Result:** in the [house simulation](#simulation), a robot using mem-ros finds a moved object on the first try **3× as often** as one without memory (**68% vs 22%**), and searches **31% fewer rooms**. Reproduce it in 2 seconds with `python examples/house_sim/sim.py`.

**What you can build with it**

| You want to… | mem-ros gives you |
| --- | --- |
| Give a robot or VLM agent memory of what it saw and did | Ask *"where did I last see the mug?"* (`last_location` of `mug`) and get `sink`, plus the sensor message that proves it |
| Develop a new memory algorithm | One-method plugin interfaces for writing, consolidating, retrieving and storing memories |
| Compare algorithms fairly | Replay the identical sensor history through each one and score the answers |
| Debug why a robot made a decision | Every answer is pinned to what the robot knew at that moment and can be replayed exactly |
| Move from laptop to robot | The same plugin runs in pure Python or inside the ROS 2 node, with zero dependencies |

**What makes it trustworthy**

- 🔎 **Evidence for every answer.** Answers cite observation IDs that are re-verified against checksummed recordings.
- 🕰️ **No peeking into the future.** A query only sees what the robot had received at decision time.
- ⏱️ **Never blocks the robot.** Recall always returns within its deadline. A late result is reported as `timeout`, never returned late.
- 🤷 **Says "I don't know".** It returns `unknown`, `stale` or `conflict` instead of guessing, and a VLM can only *propose* memories, never assert facts.

<p align="center">
  <img src="docs/assets/memory-flow.svg" width="820" alt="mem-ros architecture: capture observations, write and consolidate memory, store events and facts, then retrieve evidence for the policy.">
</p>

## Contents

| | Section | What you'll find |
| --- | --- | --- |
| 1 | [Quick start](#quick-start) | Install and run your first memory query in about a minute |
| 2 | [Build your own memory](#build-your-own-memory) | Write a memory algorithm as a plugin and run it on ROS 2 |
| 3 | [Simulation](#simulation) | How much memory helps a robot, measured on the same history |
| 4 | [Examples](#examples) | Runnable examples and what each one demonstrates |
| 5 | [Documentation](#documentation) | API reference, architecture and related work, all in [`docs/`](docs/) |
| 6 | [Roadmap](#roadmap) | What's done, what's next and current limits |
| 7 | [Citation](#citation) · [License](#license) | How to cite mem-ros; MIT license |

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

## Simulation

The [house simulation](docs/examples/house-sim.md) shows what memory buys a robot. A robot patrols five rooms and sees only the room it's in. A person moves objects while it isn't looking, and every few seconds someone asks it to fetch something. The identical sensor history is replayed through each memory algorithm:

| Memory algorithm (seed 0, 200 fetch requests) | Avg rooms searched | Found on first try |
| --- | ---: | ---: |
| No memory | 2.89 | 22% |
| **Last seen**, built-in retriever | **2.00** | **68%** |
| Most frequent, custom plugin | 2.75 | 29% |

```sh
python examples/house_sim/sim.py    # about 2 seconds, prints this table
```

Add your own retriever to the simulation and it shows up in the table. That's the development loop mem-ros is built for.

## Examples

| Example | What it shows | Run |
| --- | --- | --- |
| [House simulation](docs/examples/house-sim.md) | A robot finding objects that people move; compares three memory algorithms on the same history and renders the animation above | `python examples/house_sim/sim.py` |
| [Kitchen robot](docs/examples/kitchen-robot.md) | Eight scenarios: grasp slips, an object moved by a person, a wrong VLM guess, expiring facts, unknowns and timeouts | `python examples/kitchen_robot/run.py` |
| [Custom retriever](examples/custom_retriever.py) | Registering your own algorithm and loading it into the ROS 2 node | `python examples/custom_retriever.py` |
| Pick replay | A seeded failed-pick trace replayed through memory | `mem-ros demo --root /tmp/pick` |
| Mode comparison | The same trace with on-demand vs pre-indexed memory | `mem-ros compare --root /tmp/cmp` |

## Documentation

All documentation lives in [`docs/`](docs/), and the [documentation index](docs/README.md) lists every page.

| Document | Contents |
| --- | --- |
| [Usage guide](docs/usage_guide.md) | Python API, plugin interfaces, configuration, CLI, ROS 2 node |
| [Architecture](docs/architecture.md) | Data path, time model, evidence and consistency contracts |
| [Related work](docs/prior-art.md) | Comparison with ReMEmbR, eMEM, RobotMem, Hydra, KnowRob and others |
| [House simulation guide](docs/examples/house-sim.md) | The simulated world, full results, adding your own algorithm |
| [Kitchen robot guide](docs/examples/kitchen-robot.md) | The eight scenarios and how to inspect a saved run |

<details>
<summary><b>Repository layout</b></summary>

```text
src/robot_memory/   SDK: Memory, Query/Answer contracts, plugins, SQLite store, evidence log, CLI
examples/           runnable code: house simulation, kitchen robot, custom retriever, sample configs
ros2/               ROS 2 Jazzy node (topics in, recall services out) and rosbag2 sensor recorder
docs/               all documentation: usage guide, architecture, related work, example guides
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
