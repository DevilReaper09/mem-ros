# Building your own memory algorithm

mem-ros handles recording, evidence, timing and the API the robot's policy calls. You supply the algorithm, as one or more small plugins. This guide walks through writing, testing, comparing and deploying one.

**On this page:** [Plugin types](#plugin-types) · [Write a retriever](#step-1-write-a-retriever) · [Write a writer](#step-2-write-a-writer) · [Register and configure](#step-3-register-and-configure) · [Compare algorithms](#step-4-compare-against-other-algorithms) · [Deploy on ROS 2](#step-5-run-it-on-ros-2) · [Rules](#rules-every-plugin-must-follow)

## Plugin types

A memory algorithm has up to four parts. Each is a plain Python class, and you only write the parts you want to change.

| Plugin | Job | Implement | Built-in options |
| --- | --- | --- | --- |
| **Writer** | Turn sensor messages into memories | `write(sample)` → proposals | `pick_events`, `off` |
| **Retriever** | Answer a question from memories | `retrieve(query, snapshot)` → `Answer` | `evidence`, `index_only`, `off` |
| **Consolidator** | Derive summaries from many memories | `consolidate(query, records)` → proposals | `slip_count`, `off` |
| **Store** | Persist memories | `version`, `cursor`, `snapshot`, `commit`, `close` | `sqlite`, `volatile` |

## Step 1: Write a retriever

A retriever receives the question and a `snapshot` of the memories it may use. This one answers with the most recent matching memory, and says "unknown" if there are none:

```python
from robot_memory import Answer

class LatestOnly:
    def retrieve(self, query, snapshot):
        events = [r for r in snapshot.records if r.kind == "event"]
        if snapshot.truncated or not events:
            return Answer("unknown", origin="latest")
        p = max(events, key=lambda r: r.proposal.observed_ns).proposal
        return Answer("ok", p.value, p.evidence, origin="latest")
```

An `ok` answer must cite evidence (`p.evidence`). mem-ros re-reads those sensor messages before returning the answer, so a plugin can't cite something the robot never saw. The [usage guide](usage_guide.md#plugins) lists everything in the snapshot.

## Step 2: Write a writer

A writer decides what is worth remembering. This one turns door sensor messages into `door_state` memories:

```python
from robot_memory import Proposal

class DoorWriter:
    def write(self, sample):
        if sample.topic != "/door/state":
            return ()
        return (Proposal(sample.session, sample.payload["door"], "door_state",
                         sample.payload["state"], sample.t_ns, "sensor:/door/state",
                         (sample.id,)),)
```

The last argument is the evidence: the ID of the message this memory came from.

## Step 3: Register and configure

Register each plugin under a name, select it in the config, and use memory as usual:

```python
from robot_memory import Config, Memory, Query, Registry, SensorSample

registry = Registry().register("writer", "doors", DoorWriter)
config = Config("run", writer="doors", topics=("/door/state",))

with Memory(config, registry) as memory:
    memory.capture(SensorSample("home", 1, 100, "/door/state", {"door": "front", "state": "open"}))
    memory.capture(SensorSample("home", 2, 200, "/door/state", {"door": "front", "state": "closed"}))
    memory.flush()
    memory.process("home", through_seq=2, as_of_ns=200)
    answer = memory.recall(Query("home", "front", "door_state", as_of_ns=200, through_seq=2))

print(answer.status, answer.value, answer.evidence)   # ok closed ('home:2',)
```

Configs can also live in JSON files. See [examples/custom_retriever.json](../examples/custom_retriever.json) and the [configuration reference](usage_guide.md#configuration).

## Step 4: Compare against other algorithms

The fastest way to tell whether an algorithm is good is to replay one sensor history through it and through the alternatives. The [house simulation](examples/house-sim.md) is set up for this:

1. Add your retriever class to [examples/house_sim/sim.py](../examples/house_sim/sim.py).
2. Register it in `evaluate()`.
3. Add it to `ALGORITHMS`.
4. Run `python examples/house_sim/sim.py`.

Your algorithm then appears in the results table next to "no memory", "last seen" and "most frequent".

## Step 5: Run it on ROS 2

Expose your plugins through a function that returns the registry:

```python
def registry():
    return Registry().register("retriever", "latest", LatestOnly)
```

Then point the mem-ros ROS 2 node at it:

```sh
python ros2/shadow_node.py --root run --config my_config.json --plugins my_module:registry
```

[ROS 2 integration](ros2.md) covers the node, its topics and services, and every flag.

## Rules every plugin must follow

- Cite evidence for every `ok`, `stale` or `conflict` answer. Uncited or out-of-scope evidence turns the answer into `unavailable`.
- Return `unknown` rather than guess when the snapshot is `truncated` or empty.
- Stay within the limits: at most 32 proposals per message, 256 evidence IDs per answer, and 16 KiB per value.
- Plugins run in-process. Registering one is a trusted action, not a sandbox.
