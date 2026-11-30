<div align="center">

# mem-ros

**A ROS 2 SDK for building your own robot memory.**

Write the memory algorithm. mem-ros handles recording, evidence, deadlines and the policy-facing API.

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![ROS 2 Jazzy](https://img.shields.io/badge/ROS%202-Jazzy-22314E?logo=ros&logoColor=white)](https://docs.ros.org/en/jazzy/)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[**Quick start**](#quick-start) · [**Getting started**](docs/getting-started.md) · [**Build your own**](docs/building-plugins.md) · [**ROS 2**](docs/ros2.md) · [**API reference**](docs/usage_guide.md) · [**All docs**](docs/README.md)

<img src="docs/assets/house-sim.svg" width="820" alt="House simulation: a robot patrols rooms while a person moves objects; three memory algorithms answer fetch requests with cited evidence.">

<sub>A robot patrols a house while a person moves things around. When asked to fetch an object, it asks memory where to look. Three memory algorithms answer from the same history, and each answer cites the sensor reading behind it.</sub>

</div>

## Why it's useful

Robots and embodied AI agents forget. Ask one to fetch the keys, and without memory it searches room by room. Bolting a memory onto a robot is risky: memory that guesses, uses information the robot didn't have yet, or stalls the control loop makes decisions worse.

mem-ros is the layer between a robot's sensors and its decision-making. It turns sensor history into answers the robot can safely act on, and lets you plug in and compare your own memory algorithms.

> **Result:** in the [house simulation](docs/examples/house-sim.md), a robot using mem-ros finds a moved object on the first try **3× as often** as one without memory (**68% vs 22%**), and searches **31% fewer rooms**. Reproduce it in 2 seconds with `python examples/house_sim/sim.py`.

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

## Quick start

```sh
git clone https://github.com/DevilReaper09/mem-ros.git && cd mem-ros
python3 -m venv .venv && source .venv/bin/activate && pip install -e .
python examples/house_sim/sim.py        # compare memory algorithms (~2 s)
python examples/kitchen_robot/run.py    # see every kind of answer (~1 s)
```

You need Python 3.10+ on macOS or Linux. It has no dependencies and doesn't need ROS, a GPU or a model.

## Documentation

Read in this order, or jump to what you need. Everything is in [`docs/`](docs/).

| | Guide | Read it to… |
| --- | --- | --- |
| 1 | [Getting started](docs/getting-started.md) | Install, run the examples and make your first memory query |
| 2 | [House simulation](docs/examples/house-sim.md) | See how much memory helps a robot, and how to compare algorithms |
| 3 | [Kitchen robot](docs/examples/kitchen-robot.md) | Walk through every kind of answer: evidence, `unknown`, `stale`, `timeout` |
| 4 | [Building your own memory algorithm](docs/building-plugins.md) | Write, register, compare and deploy your own plugins |
| 5 | [ROS 2 integration](docs/ros2.md) | Run mem-ros on a ROS 2 robot with your plugins |
| 6 | [Usage guide (API reference)](docs/usage_guide.md) | Look up any class, method, status, config option or CLI flag |
| 7 | [Architecture](docs/architecture.md) | Understand the design: data path, time model and guarantees |
| 8 | [Related work](docs/prior-art.md) | See how mem-ros compares with ReMEmbR, eMEM, Hydra, KnowRob and others |
| 9 | [Roadmap](docs/roadmap.md) | See what's done, what's next and the current limits |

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
