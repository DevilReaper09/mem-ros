# Getting started

This guide takes you from a fresh clone to your first memory query in about five minutes. You don't need ROS, a GPU or a model.

**On this page:** [Install](#1-install) · [Run the examples](#2-run-the-examples) · [Your first memory query](#3-your-first-memory-query) · [Command-line tools](#4-command-line-tools) · [Where things are](#5-where-things-are) · [Next steps](#next-steps)

## 1. Install

You need Python 3.10 or newer on macOS or Linux.

```sh
git clone https://github.com/DevilReaper09/mem-ros.git && cd mem-ros
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

mem-ros has no runtime dependencies. To store evidence as [MCAP](https://mcap.dev) instead of JSONL, install with `pip install -e ".[mcap]"`.

## 2. Run the examples

```sh
python examples/house_sim/sim.py        # does memory help a robot find things? (~2 s)
python examples/kitchen_robot/run.py    # every kind of answer memory can give (~1 s)
```

The [house simulation](examples/house-sim.md) prints a table comparing memory algorithms. The [kitchen robot](examples/kitchen-robot.md) prints each question a robot asks, memory's answer, and the sensor messages behind it.

## 3. Your first memory query

```python
from robot_memory import Config, Memory, Query, SensorSample

with Memory(Config(root="run")) as memory:
    # 1. Record what the robot's sensors report.
    memory.capture(SensorSample("run-1", seq=1, t_ns=100, topic="/pick/outcome",
                                payload={"entity": "mug", "outcome": "slip"}))
    # 2. Seal the raw evidence so it can be read back.
    memory.flush()
    # 3. Let the memory algorithm turn evidence into memories.
    memory.process("run-1", through_seq=1, as_of_ns=101)
    # 4. Ask a question, as of a moment in time, with a deadline.
    answer = memory.recall(Query("run-1", "mug", "last_outcome",
                                 as_of_ns=101, through_seq=1, deadline_ms=50))

print(answer.status, answer.value, answer.evidence)   # ok slip ('run-1:1',)
```

What each step means:

| Step | What happens |
| --- | --- |
| `capture` | Appends a sensor message to the raw evidence log. `seq` counts messages within a session, and `t_ns` is the time it was observed |
| `flush` | Seals the open log segment with a checksum. Segments also seal on their own every few messages |
| `process` | Runs the *writer* plugin over new messages, turning them into memories |
| `recall` | Runs the *retriever* plugin. It only sees what had arrived by `through_seq` and `as_of_ns`, and must finish within `deadline_ms` |

The answer has a `status` (`ok`, `unknown`, `stale`, `conflict`, `timeout` or `unavailable`), a `value`, and the `evidence` IDs (`session:seq`) of the messages that support it. The [usage guide](usage_guide.md#answer-statuses) explains each status.

## 4. Command-line tools

Installing the package also installs a `mem-ros` command for quick experiments:

```sh
mem-ros demo     --root /tmp/mem-ros/pick      # replay a failed pick through memory
mem-ros compare  --root /tmp/mem-ros/compare   # same history, pre-indexed vs on-demand memory
mem-ros simulate --root /tmp/mem-ros/loop      # a two-step loop where the answer changes the action
```

Each command prints JSON and writes its results and evidence under `--root`. The [CLI reference](usage_guide.md#cli) lists every flag.

## 5. Where things are

```text
src/robot_memory/   the SDK: Memory, data types, plugins, SQLite store, evidence log, CLI
examples/           runnable code: house simulation, kitchen robot, custom retriever, configs
ros2/               ROS 2 node and rosbag2 recorder
docs/               these documents
```

## Next steps

- [Build your own memory algorithm](building-plugins.md)
- [Run mem-ros on ROS 2](ros2.md)
- [Look up the full API](usage_guide.md)
