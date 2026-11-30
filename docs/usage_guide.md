# mem-ros usage guide

mem-ros is a ROS 2 SDK for building your own robot memory. This is the reference for its Python API (`robot_memory`), plugin interfaces, configuration, the `mem-ros` CLI and the ROS 2 node. For the design rationale, see [architecture.md](architecture.md).

- [Core workflow](#core-workflow)
- [Data types](#data-types)
- [Memory](#memory)
- [Client (VLM-facing)](#client-vlm-facing)
- [Answer statuses](#answer-statuses)
- [Configuration](#configuration)
- [Plugins](#plugins)
- [CLI](#cli)
- [ROS 2 integration](#ros-2-integration)
- [On-disk layout](#on-disk-layout)

## Core workflow

```python
from robot_memory import Config, Memory, Query, SensorSample

with Memory(Config(root="run")) as m:                        # 1. open a store
    m.capture(SensorSample("s1", 1, 100, "/object/location",  # 2. record sensors
                           {"entity": "mug", "location": "sink"}))
    m.flush()                                                 # 3. seal raw segments
    m.process("s1", through_seq=1, as_of_ns=100)              # 4. run the writer
    a = m.recall(Query("s1", "mug", "last_location",          # 5. ask
                       as_of_ns=100, through_seq=1, deadline_ms=50))
    a.status, a.value, a.evidence   # ('ok', 'sink', ('s1:1',))
```

1. **Capture** appends a sample to the raw evidence log. It never runs the memory algorithm.
2. **Flush** seals the open segment so recall can read it. Segments also seal automatically every `segment_size` samples.
3. **Process** is an explicit, bounded work tick. It feeds unprocessed samples to the writer and commits the resulting records. In `task_only` mode it does nothing unless called with `during_task=True`, and recall decodes raw evidence on demand.
4. **Recall** returns an `Answer` within the deadline.

**Time model.** All times are integer nanoseconds on one session clock. `seq` is a per-session ingress counter that starts at 1 and must strictly increase. A query sees only samples with `t_ns <= as_of_ns` **and** `seq <= through_seq`, so later input can never leak into an earlier decision. Start a new session ID whenever the clock resets.

**Evidence IDs** have the form `session:seq`, for example `kitchen-1:9`. They resolve to a checksummed raw sample.

## Data types

All types are frozen dataclasses and are validated on construction. Invalid input raises `ValueError`.

### `SensorSample(session, seq, t_ns, topic, payload, header_ns=None)`

| Field | Type | Notes |
| --- | --- | --- |
| `session` | `str` | Safe identifier `[A-Za-z0-9][A-Za-z0-9_.-]{0,79}` |
| `seq` | `int` | Per-session ingress sequence, strictly increasing |
| `t_ns` | `int` | Observation or log time on the session clock |
| `topic` | `str` | Fully qualified ROS-style topic, which must be in `Config.topics` |
| `payload` | `dict` | JSON object, at most 256 KiB |
| `header_ns` | `int \| None` | Optional original message header stamp |

Property: `id` returns `"session:seq"`.

The built-in writer understands two topics:

| Topic | Payload | Predicate produced |
| --- | --- | --- |
| `/object/location` | `{"entity": str, "location": str}` | `last_location` |
| `/pick/outcome` | `{"entity": str, "outcome": str}` | `last_outcome` |

Other topics, such as `/camera` and `/joint_states`, are still recorded and can be cited as evidence.

### `Query(session, entity, predicate, as_of_ns, through_seq, deadline_ms=100, task=None, as_of_version=None, as_of_seal=None)`

| Field | Notes |
| --- | --- |
| `entity`, `predicate` | What to ask about, for example `("mug", "last_location")` |
| `as_of_ns`, `through_seq` | Causal cutoff: the decision time and the last sample the policy had received |
| `deadline_ms` | Caller wait budget, from 0 to 60000. `0` returns `timeout` immediately |
| `task` | Optional label |
| `as_of_version` | Pins the metadata version, for exact replay of a past decision |
| `as_of_seal` | Pins the number of sealed raw segments, for exact replay |

### `Answer`

| Field | Notes |
| --- | --- |
| `status` | See [Answer statuses](#answer-statuses) |
| `value` | Set only when `status == "ok"` |
| `evidence` | Tuple of evidence IDs, always non-empty for `ok`, `stale` and `conflict` |
| `origin` | Which path answered: `index` (pre-indexed), `raw` (decoded on demand), or a plugin name |
| `detail` | Reason for non-answers |
| `version`, `seal_version` | Snapshot coordinates. Save them to replay the decision |

### `Proposal(session, entity, predicate, value, observed_ns, source, evidence)`

A candidate memory record. `value` must be JSON-serializable and at most 16 KiB. `evidence` is a tuple of 1 to 256 IDs from the same session.

### `WriteRequest(kind, proposal, valid_until_ns=None)`

Returned by trusted writers to choose the record kind: `"event"`, `"fact"` or `"proposal"`. Only a `fact` may have an expiry. A writer that returns a bare `Proposal` produces an `event`.

### `Record`, `Window`, `Snapshot`

- **`Record`**: a committed item with fields `id`, `kind` (`event`, `fact`, `proposal` or `summary`), `proposal`, `committed_ns`, `committed_seq`, `version` and `valid_until_ns`.
- **`Window`**: raw samples returned by `read_window`. Its `status` is `complete`, `partial`, `pending` or `unavailable`. It also has `samples`, `detail` and `bytes_read`.
- **`Snapshot`**: what a retriever receives; see [Plugins](#plugins).

## Memory

`Memory(config, registry=None)` opens or creates the store at `config.root`. Only one `Memory` may own a root at a time, enforced by a POSIX file lock. Use it as a context manager or call `close()`.

| Method | Returns | Description |
| --- | --- | --- |
| `capture(sample)` | — | Append a raw sample. Duplicate or out-of-order `seq` raises `ValueError` |
| `flush()` | — | Seal all open segments |
| `process(session, through_seq, as_of_ns, *, during_task=False)` | `int` | Run the writer over unprocessed samples up to the cutoff. Returns the number of samples handled |
| `recall(query)` | `Answer` | Deadline-bounded retrieval. Never raises for a timeout |
| `read_window(session, start_ns, end_ns, through_seq, topics=None, limit=None, *, as_of_ns=MAX, as_of_seal=None)` | `Window` | Raw samples in `[start_ns, end_ns)` |
| `consolidate(session, entity, as_of_ns, through_seq, *, predicate="last_outcome")` | `tuple[str]` | Run the configured consolidator and commit its summaries |
| `assert_fact(proposal, *, committed_ns, through_seq=None, valid_until_ns=None, expected_version=None)` | `str` | Trusted only. Commit a semantic fact, optionally with an expiry |
| `emit_event(proposal, *, committed_ns, through_seq=None, expected_version=None)` | `str` | Commit an episodic event |
| `mark_interval(session, entity, event, start_ns, end_ns, through_seq, *, committed_ns, topics=None, outcome=None, source="policy")` | `str` | Label a time window as an episode (predicate `episode:<event>`), citing every sample inside it |
| `propose_memory(proposal, *, committed_ns, through_seq=None, expected_version=None)` | `str` | Store an untrusted suggestion. It is never returned as a fact |
| `client()` | `Client` | Narrow handle for model-facing code |
| `version` (property) | `int` | Current metadata version |
| `seal_version(session)` | `int` | Number of sealed segments for the session |

`expected_version` gives optimistic concurrency: if the store has moved on, the commit raises `RevisionConflict`.

### Facts, expiry and conflicts

```python
home = Proposal("s1", "mug", "home", "shelf", observed_ns=100, source="operator",
                evidence=("s1:1",))
m.assert_fact(home, committed_ns=100, valid_until_ns=1_000_100)
```

- A newer fact from the same `source` supersedes the older one.
- Live facts from different sources that disagree return `conflict`, with all of their evidence.
- After `valid_until_ns`, the fact returns `stale` rather than its old value.
- `last_location` and `last_outcome` are reserved for sensor-derived events, so they cannot be asserted as facts.

### `select_action(answer)`

A toy policy used by the demos. It returns `"retry_carefully"` for an evidence-backed `slip`; every other case falls back to `"observe"`. It never commands hardware.

## Client (VLM-facing)

`memory.client()` returns an object with two methods only:

- `recall(query)`: the same as `Memory.recall`.
- `propose_memory(proposal, *, committed_ns, through_seq=None, deadline_ms=100)`: stores a proposal within a deadline. It raises `ProposalDeadline` if the commit didn't finish in time. `err.may_have_committed` tells you whether an idempotent retry is needed.

Give model wrappers this handle rather than the `Memory` object. This separation is an API boundary, not a security sandbox.

## Answer statuses

| Status | Meaning | Suggested policy reaction |
| --- | --- | --- |
| `ok` | Evidence-backed value | Act on it |
| `unknown` | No eligible evidence. This does **not** mean the thing is absent | Go and observe |
| `stale` | The only matching fact has expired. The evidence is returned, the value is not | Re-observe |
| `conflict` | Live sources disagree. All of their evidence is returned | Disambiguate |
| `timeout` | The deadline expired before a verified answer | Fall back |
| `unavailable` | Evidence is not sealed or not readable, a limit was hit, or a plugin failed. See `detail` | Fall back and inspect `detail` |

Before an `ok`, `stale` or `conflict` answer is returned, every cited evidence ID is re-read from checksummed raw segments and checked against the query's entity and cutoff. A plugin that cites missing or out-of-scope evidence gets `unavailable`.

## Configuration

`Config(root, **options)`, or `Config.from_file(path, root=...)` from JSON with `"schema": "robot-memory.config.v1"` (see [examples/config.json](../examples/config.json)).

| Option | Default | Description |
| --- | --- | --- |
| `writer` | `"pick_events"` | `pick_events`, `off`, or a registered name |
| `retriever` | `"evidence"` | `evidence` (index, falling back to raw decode), `index_only`, `off`, or a registered name |
| `consolidator` | `"off"` | `off`, `slip_count`, or a registered name |
| `store` | `"sqlite"` | `sqlite` (on disk) or `volatile` (in-memory SQLite) |
| `mode` | `"always_on"` | `always_on`: `process` indexes between tasks. `task_only`: indexing only during tasks, otherwise recall decodes raw evidence on demand |
| `segment_size` | `4` | Samples per raw segment before it auto-seals (1–4096) |
| `read_limit` | `4096` | Maximum metadata or raw candidates per request |
| `write_limit` | `128` | Maximum samples per `process` tick |
| `read_slots` | `2` | Concurrent recalls. Extra calls get `unavailable: read slots busy` |
| `max_read_bytes` | `16 MiB` | Raw bytes one recall may read |
| `evidence_format` | `"jsonl"` | `jsonl` or `mcap` (needs `pip install ".[mcap]"`) |
| `topics` | `/pick/outcome`, `/object/location`, `/camera`, `/joint_states` | Allowlist. Samples on other topics are rejected |

## Plugins

Plugins are plain Python classes registered by name. Registering one is a trusted-developer action.

```python
from robot_memory import Answer, Config, Memory, Registry

class LatestOnly:
    def retrieve(self, query, snapshot):
        events = [r for r in snapshot.records if r.kind == "event"]
        if snapshot.truncated or not events:
            return Answer("unknown", origin="latest")
        p = max(events, key=lambda r: r.proposal.observed_ns).proposal
        return Answer("ok", p.value, p.evidence, "latest")

registry = Registry().register("retriever", "latest", LatestOnly)
memory = Memory(Config("run", retriever="latest"), registry)
```

| Kind | Protocol | Built-ins |
| --- | --- | --- |
| `writer` | `write(sample) -> Iterable[Proposal \| WriteRequest]` | `pick_events`, `off` |
| `retriever` | `retrieve(query, snapshot) -> Answer` | `evidence`, `index_only`, `off` |
| `consolidator` | `consolidate(query, records) -> Iterable[Proposal]` | `slip_count` (predicate `known_slip_count`), `off` |
| `store` | factory `(root) -> Store` with `version`, `cursor`, `snapshot`, `commit`, `close` | `sqlite`, `volatile` |

Factories are called with no arguments, except stores, which receive `root`. `register` returns the registry, so calls can be chained. A duplicate name raises `ValueError`.

**What a retriever receives (`Snapshot`):**

| Field | Description |
| --- | --- |
| `records` | Committed records for this entity and predicate within the cutoff |
| `version`, `seal_version` | Snapshot coordinates |
| `indexed` | `True` if the writer has processed the whole eligible prefix |
| `truncated` | `True` if `read_limit` was hit. Abstain rather than guess |
| `raw()` | Returns a `Window` of the eligible raw prefix (bounded, deadline-aware) |
| `resolve(ids)` | Returns a `Window` for specific evidence IDs |

Limits enforced on plugin output: at most 32 proposals per sample or consolidation, at most 256 evidence IDs, and values of at most 16 KiB.

A complete runnable example is in [examples/custom_retriever.py](../examples/custom_retriever.py).

## CLI

After `pip install -e .`, run `mem-ros <command>`, or use `python -m robot_memory <command>` with `PYTHONPATH=src`. Every command prints one JSON object to stdout and writes its outputs into `--root`, which must be new or empty. Invalid input exits with code 2.

| Command | Purpose |
| --- | --- |
| `demo` | Replay the seeded failed-pick fixture and answer two checkpoint questions |
| `compare` | Run `demo` twice on identical input, as `always_on` and `task_only`, and write `comparison.json` |
| `replay --trace trace.json` | Re-run a `trace.json` saved by an earlier run; it must be unmodified |
| `simulate` | Run a two-state closed loop in which the policy's action changes the next observation |

| Flag | Applies to | Default |
| --- | --- | --- |
| `--root DIR` | all | required |
| `--config FILE` | all | built-in defaults |
| `--deadline-ms N` | all | `100` |
| `--format jsonl\|mcap` | all | from config |
| `--mode always_on\|task_only` | all except `compare` | from config |
| `--seed N` | `demo`, `compare`, `simulate` | `7` |
| `--condition moved\|no_change` | `demo`, `compare` | `moved` |

Benchmark harnesses (paired replay, CPU-pressure runs, repeatability soak) live in [verification/](../verification/README.md).

## ROS 2 integration

These steps need a sourced ROS 2 Jazzy environment. The core library does not import ROS, so you can develop and test plugins without it.

**Shadow node.** [ros2/shadow_node.py](../ros2/shadow_node.py) subscribes to `/pick/outcome` and `/object/location` (`std_msgs/String` carrying the JSON payloads above) and serves read-only `std_srvs/Trigger` services:

```sh
python ros2/shadow_node.py --root /tmp/mem-ros-shadow --entity cup
ros2 topic pub --once /object/location std_msgs/String '{data: "{\"entity\": \"cup\", \"location\": \"shelf\"}"}'
ros2 service call /mem_ros/recall_last_location std_srvs/srv/Trigger
```

**Your own plugins in ROS 2.** Point the node at a config file and at a function that returns your `Registry`:

```sh
export PYTHONPATH="$PWD/src:$PWD/examples"
python ros2/shadow_node.py --root /tmp/mem-ros-shadow \
    --config examples/custom_retriever.json --plugins custom_retriever:registry
```

| Flag | Default | Description |
| --- | --- | --- |
| `--root DIR` | required | Store directory |
| `--config FILE` | built-in defaults | `robot-memory.config.v1` JSON. Its `topics` must include `/pick/outcome` and `/object/location` |
| `--plugins module:function` | none | Imported at startup. The function must return a `robot_memory.Registry` |
| `--entity NAME` | `cup` | Entity answered by the recall services |
| `--mode`, `--format` | from config | Override `mode` or `evidence_format` |
| `--session ID` | random | Unique per recording or clock epoch |
| `--queue-cap N` | `64` | Ingest queue bound |
| `--deadline-ms N` | `100` | Recall deadline for service calls |

The node never publishes robot commands.

**Raw sensor recording.** [ros2/record_sensors.sh](../ros2/record_sensors.sh) runs `ros2 bag record` to MCAP for full-fidelity camera and joint data alongside the SDK's JSON evidence. Adjust the topic list for your robot.

The end-to-end native test is described in [verification/native-jazzy.md](../verification/native-jazzy.md).

## On-disk layout

```text
<root>/
  .owner.lock                 single-orchestrator lock
  metadata.sqlite3            committed records, versions, writer cursors
  evidence/<session>/         sealed raw segments (.jsonl or .mcap) + manifests with SHA-256
```

Raw segments are written and sealed before metadata is committed. A torn or tampered segment fails closed and returns `unavailable`; it never gives a wrong answer.
