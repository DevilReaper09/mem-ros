# mem-ros documentation

New here? Start with the [project README](../README.md), then run the [house simulation](examples/house-sim.md).

## Guides

| Document | Read it to… |
| --- | --- |
| [Usage guide](usage_guide.md) | Look up the Python API, plugin interfaces, configuration, CLI and ROS 2 node |
| [Architecture](architecture.md) | Understand the data path, the time model, and the evidence and consistency guarantees |
| [Related work](prior-art.md) | See how mem-ros compares with ReMEmbR, eMEM, RobotMem, Hydra, KnowRob and others |

## Examples

| Example | Read it to… | Code |
| --- | --- | --- |
| [House simulation](examples/house-sim.md) | See how much memory helps a robot find things, and compare memory algorithms on the same history | [`examples/house_sim/sim.py`](../examples/house_sim/sim.py) |
| [Kitchen robot](examples/kitchen-robot.md) | Walk through every kind of answer: evidence, `unknown`, `stale`, `timeout`, model proposals | [`examples/kitchen_robot/run.py`](../examples/kitchen_robot/run.py) |
| Custom retriever | Write a plugin and load it into the ROS 2 node ([usage guide section](usage_guide.md#plugins)) | [`examples/custom_retriever.py`](../examples/custom_retriever.py) |

## Usage guide sections

- [Core workflow](usage_guide.md#core-workflow): capture → flush → process → recall
- [Data types](usage_guide.md#data-types): `SensorSample`, `Query`, `Answer`, `Proposal`
- [Memory](usage_guide.md#memory): every method on the main object
- [Client (VLM-facing)](usage_guide.md#client-vlm-facing): the narrow handle for model code
- [Answer statuses](usage_guide.md#answer-statuses): what `ok`, `unknown`, `stale`, `conflict`, `timeout` and `unavailable` mean
- [Configuration](usage_guide.md#configuration): every `Config` option
- [Plugins](usage_guide.md#plugins): writing and registering your own algorithms
- [CLI](usage_guide.md#cli): `mem-ros demo`, `compare`, `replay`, `simulate`
- [ROS 2 integration](usage_guide.md#ros-2-integration): topics, services, node flags
- [On-disk layout](usage_guide.md#on-disk-layout): what's in a store directory

`assets/` holds the images used in these pages.
