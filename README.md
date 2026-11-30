# mem-ros

**A Python SDK for building embodied AI with memory.** mem-ros gives ROS 2 robots and embodied agents a memory layer you can program against. Plug in your own memory algorithms to write, consolidate and retrieve memories. mem-ros records a robot's sensor history and answers questions such as *"where did I last see the mug?"* or *"did my last grasp slip?"*. Each answer cites the exact observations behind it, respects a deadline, and is limited to what the robot knew at decision time. When memory can't answer reliably, it says `unknown`, `stale`, `conflict` or `timeout` instead of guessing. The policy still decides what to do.

Memory algorithms are plugins. Writers, retrievers, consolidators and stores sit behind small Python interfaces, so you can develop a new algorithm, drop it into a robot's policy loop without changing the policy, and compare it against other algorithms on the same recorded history.

![mem-ros architecture: capture observations, write and consolidate memory, store events and facts, then retrieve evidence for the policy.](docs/assets/memory-flow.svg)

## Install and run

You need Python 3.10+ on macOS or Linux. There are no runtime dependencies, and you don't need ROS, a GPU or a model.

```sh
git clone https://github.com/DevilReaper09/mem-ros.git && cd mem-ros
python3 -m venv .venv && source .venv/bin/activate
pip install -e .                       # optional MCAP support: pip install -e ".[mcap]"

python examples/kitchen_robot/run.py   # guided walkthrough, about 1 second
```

The [kitchen robot example](examples/kitchen_robot/) simulates a home robot that loses track of a mug, has a grasp slip twice, and gets a wrong guess from a vision-language model. It prints every question the policy asks, the answer memory gives, and the raw sensor messages cited as evidence:

```text
== 4. A person moves the mug while the robot is busy
   Q: Where is the mug now?
   A: ok -> 'sink'  (origin=index)
        kitchen-1:9  t=  900 ms  /object/location  {'entity': 'mug', 'location': 'sink'}
```

Then try the benchmark CLI:

```sh
mem-ros demo    --root /tmp/mem-ros/pick    --seed 7   # one replay of a failed pick
mem-ros compare --root /tmp/mem-ros/compare --seed 7   # on-demand vs pre-indexed memory
```

`demo` reports the slip with evidence `pick-7:5` and the cup's last location, **rack**, with evidence `pick-7:8`. Answers are written to `result.json`, and the raw observations are under `evidence/`.

**Next:** the [usage guide](docs/usage_guide.md) has the full Python API, CLI, configuration and plugin reference.

## Using it in a policy

```python
from robot_memory import Config, Memory, Query, SensorSample, select_action

with Memory(Config(root="run")) as memory:
    memory.capture(SensorSample("run-1", 1, 100, "/pick/outcome",
                                {"entity": "mug", "outcome": "slip"}))
    memory.flush()                    # seal raw evidence
    memory.process("run-1", 1, 101)   # index it
    answer = memory.recall(Query("run-1", "mug", "last_outcome",
                                 as_of_ns=101, through_seq=1, deadline_ms=50))
    print(answer.status, answer.value, answer.evidence)  # ok slip ('run-1:1',)
    print(select_action(answer))                         # retry_carefully
```

## Design

- **Raw capture is separate from memory.** Sensor messages go to sealed, checksummed segments (JSONL or MCAP). Writers turn them into episodic events, and consolidators derive summaries. Turning an algorithm off never loses raw data.
- **Answers are causal and cite evidence.** A query fixes a time and an input sequence number, so later messages can never leak into an earlier decision. Every answer cites `session:seq` evidence IDs that resolve back to checksummed raw bytes.
- **Recall is deadline-bounded.** The caller always gets an answer back within its deadline, and a late result comes back as `timeout`, never a delayed guess.
- **Model output stays in its lane.** A VLM-facing `Client` can only `recall` and `propose_memory`. Proposals are stored for review but never returned as facts, and only trusted code can call `assert_fact`.
- **Every component can be swapped.** Writers, retrievers, consolidators and stores are small Python protocols registered by name. See the [custom retriever example](examples/custom_retriever.py).

More detail: [architecture and timing contracts](docs/architecture.md) · [related work and comparison](docs/prior-art.md)

## Results

### Native ROS 2 Jazzy → rosbag2 MCAP → recall

A ROS 2 publisher reported a cup on the shelf and then in the drawer, and rosbag2 split the stream across two MCAP files.

| When we asked | What mem-ros returned |
| --- | --- |
| While the second bag file was still open | **Shelf**, citing observation `2` in the first file |
| After both files were finalized | **Drawer**, citing observation `4`, in both memory modes |
| Full recording readback | **1, 2, 3, 4**, each recovered exactly once |

These were real ROS 2 messages with scripted content, not a camera or robot. Artifacts: [report](verification/results/readme-demo/report.json) · [recorder log](verification/results/readme-demo/recorder.log) · [replayable MCAP](verification/results/readme-demo/native-mcap.zip) · [how to reproduce](verification/native-jazzy.md#reproduce)

### On-demand vs pre-indexed memory

The history, question, evidence cutoff and deadline were held fixed. Only *when* memory processing ran changed.

| Synthetic replay, 128 observations | On demand | Pre-indexed |
| --- | ---: | ---: |
| Median recall latency, 5 ms deadline, idle CPU | 2.43 ms | 0.65 ms |
| Correct and on time, CPU shared with a competing process, 5 ms deadline | 11 / 128 | 104 / 128 |
| Same test with a 20 ms deadline | 128 / 128 | 128 / 128 |

Pre-indexing moves work ahead of the query (in the first row it spent a median 3.99 ms of CPU before the query) rather than removing it. Under contention, every miss was a timeout, not a wrong answer. These are local measurements on synthetic fixtures, not real-time guarantees. See the [methods and raw data](verification/README.md) and the [CPU stress test](verification/cpu-pressure.md).

## Repository layout

```text
src/robot_memory/   SDK: Memory, Query/Answer contracts, plugins, SQLite store, evidence log, CLI
examples/           kitchen_robot walkthrough, custom retriever, sample config
ros2/               optional ROS 2 Jazzy shadow node and rosbag2 sensor recorder
verification/       benchmark scripts, acceptance protocol, recorded results
docs/               usage guide, architecture, related work
```

## Scope and limitations

The [ROS 2 shadow node](ros2/shadow_node.py) handles structured pick and location messages. It doesn't yet turn arbitrary bag topics such as images into evidence. Live cameras, VLM inference, physical manipulation and multi-month retention have not been verified. The next steps are a disk-backed range index for long runs, ROS topic and QoS allowlists, and process isolation for model plugins.

## Author

Built by Anant Rastogi ([@DevilReaper09](https://github.com/DevilReaper09)). Released under the [MIT License](LICENSE).
