# How a policy uses memory

The memory layer answers **what was observed, when, and on what evidence?** The caller decides what to do. In the pick example, a record of a cup slipping changes the example policy's retry decision. The observation is supplied by the fixture, not inferred from camera pixels.

## One data path, two kinds of memory

```text
allowlisted sensors ──► raw recorder ──► sealed, addressable segments
                                                │
policy / VLM ──► SDK ──► Memory orchestrator    │
  ▲                      ├─ writer ◄────────────┘
  │                      ├─ consolidator (optional)
  │                      ├─ committed event/fact index (SQLite adapter)
  │                      └─ retriever ◄── eligible rows / evidence references
  └── typed answer, status and supporting observations
```

- **Raw capture** does not turn on and off with tasks. The default uses segmented JSONL; its optional MCAP mode stores the same JSON envelopes, **not ROS-serialized camera messages**. The optional [ROS shadow node](../ros2/shadow_node.py) handles structured pick/location markers. A [separate rosbag2 recorder](../ros2/record_sensors.sh) can record original camera/joint/marker topics as MCAP. The SDK does not yet join these two streams. An event can reference several fixture segments without copying their bytes.
- **The writer** records observations such as “the last pick slipped.” A durable semantic fact is separate: a trusted caller or explicitly registered fact writer can assert a belief; the VLM can only propose one. A slip is not proof of a permanent object property. **The consolidator** proposes a derived item supported by existing evidence; disabling it does not disable capture or recall.
- **The store** owns persistence and transaction boundaries, not the algorithm. **The retriever** ranks or resolves eligible observations/derived items and returns bounded evidence, not a path to an unrestricted database. The public query can remain the same when an algorithm changes.

### Invoke it in a policy

From the repository root, use the [README demo](../README.md#try-the-pick-demo) first. This minimal example creates its own temporary store and does not require ROS:

```python
from tempfile import TemporaryDirectory
from robot_memory import Config, Memory, Query, SensorSample, select_action

with TemporaryDirectory() as folder, Memory(Config(root=folder)) as memory:
    memory.capture(SensorSample("run-1", 1, 100, "/pick/outcome",
                                {"entity": "mug", "outcome": "slip"}))
    memory.flush()                       # seal the fixture segment
    memory.process("run-1", 1, 101)      # run the writer up to this prefix
    result = memory.recall(Query("run-1", "mug", "last_outcome",
                                 101, 1, deadline_ms=100))
    decision = select_action(result)     # returns a label; no actuator call
```

`Config` and `Registry` select a writer (`pick_events`), retriever (`evidence`), consolidator (`off`) and store (`sqlite`) separately. The defaults are reference implementations, not pretrained VLMs. A model-based plugin must obey the same observation, evidence and timeout contract; registering Python code is a trusted-developer action, not a sandbox for model output. The SDK has no actuator topic, motor command, or authority over a robot.

| Plugin slot | Implement | Included alternatives |
|---|---|---|
| Writer | `write(sample) → proposals or WriteRequest` | `pick_events` reads labeled outcomes/locations; `off`. A bare proposal is recorded as an event; a trusted writer can choose event/fact/proposal explicitly. |
| Retriever | `retrieve(query, snapshot) → Answer` | `evidence` can decode the two built-in fixture predicates from raw data if the index is behind; `index_only`, `off` |
| Consolidator | `consolidate(query, records) → proposals` | `slip_count` counts distinct grounded slip reports, not slip probability; `off` |
| Store | Version, processing cursor, bounded snapshot, conditional commit, close | `sqlite` (disk); `volatile` (in-memory SQLite, not a different database engine) |

Register a trusted factory with `registry.register(kind, name, factory)`, select its name in the config, and pass the registry to `Memory`. A retriever gets matching metadata plus bounded read access to the session's raw prefix, not a DB connection. A policy/VLM wrapper can be given only `memory.client()`, which exposes `recall` and `propose_memory`, not `assert_fact`. See the [plugin protocols](../src/robot_memory/plugins.py) and [store protocol](../src/robot_memory/storage.py).

## What “known at the time” means

| Coordinate | Use | Do not use it for |
|---|---|---|
| Observation/log time, within one session/clock epoch (`t_ns`, `as_of_ns`) | Admit observations at or before the query and determine their age. An optional `header_ns` is separate. | Arrival order or wall-time budgets. |
| Per-session ingress sequence (`through_seq`, inclusive) | Freeze which messages the policy had received; break ties consistently. A late sample with an earlier stamp still has a later sequence. | Synchronizing different robots or reconstructing causality from unrelated timestamps. |
| Derived-item availability (`committed_ns`, `committed_seq`, `version`) | A writer/consolidator result cannot be attributed to a decision before it was produced. Pin `as_of_version` to the decision's metadata version to distinguish commits at the same time and sequence. | Treating a backdated observation as an already committed fact. |
| Raw-file availability (`as_of_seal`) | Pin the per-session number of published segments at the decision. An already-received message may still belong to an open segment. | Guaranteeing that old bytes remain physically readable after deletion or corruption. |
| Process monotonic clock | Measure elapsed retrieval time against the request's duration budget. | Comparing times across sessions, publishers, machines or process restarts. |

If the policy asked after message 15, message 16 is ineligible for prefix 15 even if they share a timestamp. For replay save **session, as-of time, input sequence, metadata version and seal version**, plus plugin configuration. The versions pin logical availability, not machine load or latency; an early timeout may return no versions. Import ordering is not live arrival ordering. Reset the session/epoch on clock jumps; do not assume MCAP log time equals camera exposure time. [Why this matters](prior-art.md#two-implementation-details-that-change-the-experiment)

**Concrete trace, verified via the SDK:** With two samples per segment, the approach marker is `run-1:2` at time 2 and the slip report is `run-1:3` at time 3. Before sealing the second segment, task-only recall returns `unavailable: unsealed capture`; after sealing it returns `slip`. Replaying with seal version 1 stays unavailable. `mark_interval` on `[2, 4)` stores a Pick event; recalling it yields those two IDs across the file boundary.

## Durable evidence, usable answers

| Boundary | Contract |
|---|---|
| Provenance and identity | An evidence ID is `session:sequence`. Each sealed segment has a size, SHA-256 and catalog of sequences, log times and topics. Resolving an ID checks the whole segment against its manifest before exposing selected rows. Raw windows are half-open `[start_ns, end_ns)`. “Complete” refers to the accepted local stream, not transport loss. Entity IDs are supplied by the application. |
| Unknown, stale, conflicting | No eligible evidence is not proof of absence. A source can revise a fact; facts can expire or disagree. The built-in `last_location` and `last_outcome` predicates are reserved for episodes: an expired semantic assertion cannot hide a fresher sensor report. A valid evidence ID proves where input came from, **not** that a model interpreted it correctly. |
| Atomic metadata | One POSIX lock admits one orchestrator per recording root. In SQLite, a successful writer tick commits its derived changes and progress together; a revision mismatch aborts the batch. A capture retry with the same sequence is rejected, not silently replayed. SQLite and raw files do not form a single transaction: seal raw files first, fail closed on incomplete artifacts. |
| Short snapshots | Read only eligible metadata into a bounded snapshot. Release the DB read before plugin compute, ranking or media I/O. Keep evidence selection and verification under the same query prefix. One local SQLite writer and short reads are the design target, not a hard real-time guarantee. |

### What remains a deployment requirement

The [acceptance checks](../verification/acceptance.md) define the tests. `capture` never calls the writer: `process` is an explicit, bounded work tick; `always_on` permits ticks between tasks without starting an autonomous daemon. The fixed replay (`compare`) changes **when** work happens, not who gets the recording. Inspect on-time correct answers **and** CPU, latency, bytes and unknowns. The separate `simulate` command does feed the action back: in its authored two-state world a careful retry leads to `held` and an observation fallback to `awaiting_observation`. That verifies wiring, not real manipulation success. See the [milestone ledger](milestones.md).

Three gates separate the fixture from long-running robot use:

1. **Capture and retention.** Define ROS topic/type/QoS allowlists, clock mapping, free-space reserve, purge policy and missing-evidence records. Validate real bag rotation, power loss and dropped messages; a process-restart test covers none of these by itself.
2. **Lifetime scale.** The fixture keeps per-sample catalog metadata in RAM and checks whole sealed segments. Limits on returned rows/bytes do not bound startup cost or total RAM across months. Benchmark a disk-backed range index, retention and policy-tail latency on the target host.
3. **Policy isolation.** Hand the VLM recall/proposal capabilities only; in-process method separation is not authentication. Isolate slow workers and account for work continuing after timeouts. Cross-session identity, spatial transforms and imitation learning are later work.
