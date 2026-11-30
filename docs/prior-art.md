# Related work

mem-ros is an SDK for embodied AI development with memory algorithms: it provides the contracts, storage, evidence log and plugin interfaces, rather than one fixed memory algorithm. ROS recording, episodic retrieval, semantic search and memory consolidation all have working precedents. This page maps the landscape, shows where mem-ros fits, and lists what it builds on rather than rebuilds. Star counts and activity were read from the GitHub API on 2026-11-29.

## Landscape

### LLM/VLM memory for robots

| Project | ★ | What it does | Relation to mem-ros |
| --- | ---: | --- | --- |
| [NVIDIA ReMEmbR](https://github.com/NVIDIA-AI-IOT/remembr) | 364 | Captions robot video with a VLM, stores captions with time and pose in a vector DB (Milvus), and lets an LLM agent answer long-horizon spatial and temporal questions. ROS 2 via rclpy. | The best-known system in this space. It optimizes answer quality over hours of video. mem-ros instead asks whether an answer is causally valid, evidence-backed and on time, so ReMEmbR is a natural candidate retriever plugin. |
| [eMEM](https://github.com/automatika-robotics/emem) + [EmbodiedAgents](https://github.com/automatika-robotics/embodied-agents) | 15 / 81 | A hybrid spatio-temporal memory with episodes, summaries and consolidation, exposed as a ROS 2 component with tool calls. Ships its own benchmark and ablations. | The closest overlap with the full idea. It is a deployable stack, whereas mem-ros is an SDK: eMEM's algorithms could run as mem-ros plugins under the same contract. |
| [RobotMem](https://github.com/robotmem/robotmem) | 30 | A persistent experience store with hybrid text, vector and spatial search, an MCP server and a ROS recall service. | A candidate retriever or whole-system baseline. Its recall request has no as-of cutoff or deadline field, which is exactly what mem-ros adds. |
| [Embodied-RAG](https://github.com/quanting-xie/Embodied_RAG) | 58 | A hierarchical semantic memory built from navigation experience, used for retrieval-augmented answers. | Research code for the retrieval stage only, and a candidate retriever plugin. |
| [MemoryVLA](https://github.com/shihao1895/MemoryVLA) | 382 | Adds a perceptual-cognitive memory bank inside a vision-language-action policy for long-horizon manipulation. | Memory lives *inside* the policy. mem-ros keeps memory outside the policy, as an auditable service, so the two are complementary. |
| [Robot Experience Memory](https://github.com/aditya89bh/robot-experience-memory) | 0 | Stores state-action-outcome episodes and suggests recovery from similar past episodes. | A close baseline for "what happened on the last similar pick?". |

### Spatial and scene-graph memory

| Project | ★ | What it does | Relation to mem-ros |
| --- | ---: | --- | --- |
| [Hydra](https://github.com/MIT-SPARK/Hydra) | 1,210 | Builds 3D scene graphs (objects, places, rooms) in real time from sensor data. | Answers *where things are in space*. A scene-graph node could be a writer output, with its source frames as evidence. |
| [ConceptGraphs](https://github.com/concept-graphs/concept-graphs) | 999 | Open-vocabulary 3D scene graphs built from foundation-model features. | Same as Hydra: a strong upstream writer, with no notion of decision-time cutoffs. |
| [HOV-SG](https://github.com/hovsg/HOV-SG) | 572 | Hierarchical open-vocabulary scene graphs for language-grounded navigation (RSS 2024). | Same as Hydra. |

### Knowledge bases and cognitive architectures

| Project | ★ | What it does | Relation to mem-ros |
| --- | ---: | --- | --- |
| [KnowRob](https://github.com/knowrob/knowrob) | 166 | A Prolog knowledge base for cognition-enabled robots. Its episodic memories (NEEMs) pair low-level experience data with a symbolic narrative of the episode. ([KnowRob 2.0](https://ai.uni-bremen.de/papers/beetz18knowrob.pdf), [NEEM handbook](https://ease-crc.github.io/soma/owl/1.1.0/NEEM-Handbook.pdf)) | The closest academic precedent for "events grounded in raw experience". mem-ros's `mark_interval` episodes are a lightweight, schema-free version. |
| ArmarX memory system | — | A hierarchical working, long-term and episodic memory in KIT's ArmarX framework. ([paper, RAS 2023](https://arxiv.org/abs/2206.02241)) | Shows the same separation of raw and derived memory at full-robot scale. |

### Recording and storage infrastructure

| Project | ★ | What it does | Relation to mem-ros |
| --- | ---: | --- | --- |
| [rosbag2](https://github.com/ros2/rosbag2) | 449 | Standard ROS 2 recording and playback with file splitting. | Used as is. mem-ros adds sessions, sequence cutoffs and evidence references on top. |
| [MCAP](https://github.com/foxglove/mcap) | 1,159 | An indexed, serialization-agnostic log container. | An optional evidence format. |
| [mongodb_store](https://github.com/strands-project/mongodb_store) | 48 | Stores ROS messages in MongoDB for long-term autonomy (STRANDS project). | A precedent for logging-as-memory. It has no causal query contract. |

### General agent memory and benchmarks

| Project | ★ | What it does | Relation to mem-ros |
| --- | ---: | --- | --- |
| [mem0](https://github.com/mem0ai/mem0) | 69,632 | A memory layer for LLM chat agents: extract, store and retrieve user facts. | Popular, but chat-oriented. It has no sensor time, evidence provenance or deadlines. |
| [EmbodiedMemory-Bench](https://github.com/ZJU-OmniAI/EmbodiedMemoryBench) | — | 2,554 episodes across four memory challenges (passive observation, dynamic tracking, interaction failure and more). Apache-2.0. | A source of scenarios beyond the pick fixture. |
| [MeMoREval](https://arxiv.org/abs/2610.12561) | — | 53 simulated tasks testing *which modality* an embodied agent should remember. | The kind of question mem-ros's swappable writers make cheap to run. |

## Where mem-ros fits

Most projects above compete on **what** to remember and **how well** to retrieve it. mem-ros is about **whether an answer can be trusted at the moment a robot acts**:

| Property | mem-ros | Typical in the landscape |
| --- | --- | --- |
| Causal cutoff (`as_of_ns` + `through_seq`) so later input cannot leak into a past decision | ✔ | Rare. Queries usually see the whole store |
| Every answer cites raw evidence that is re-verified against checksums | ✔ | Usually a similarity score or caption, without a verified link to raw bytes |
| Hard caller deadline with explicit `timeout`, `unknown`, `stale` and `conflict` | ✔ | Usually best-effort latency, and a top-k result is always returned |
| A model may only propose; proposals never become facts | ✔ | LLM-written memories are usually authoritative |
| Plugin interfaces for each memory stage, with the same history replayable across algorithms | ✔ | Each system benchmarks itself end to end |
| Semantic or vector search, images, 3D/spatial memory | ✘ | ✔ in ReMEmbR, eMEM, Hydra and ConceptGraphs |
| Scale (months of data, multi-robot) | ✘, single host | Varies |

**Takeaway.** mem-ros is the SDK layer that systems like ReMEmbR or eMEM can plug into. It supplies the policy-facing contract, evidence and deadlines, while their algorithms supply the intelligence. The natural next step is a ReMEmbR- or eMEM-backed retriever plugin evaluated under the same cutoffs and deadlines, and a scene-graph writer (Hydra or ConceptGraphs) that turns detections into evidence-backed `last_location` events.

## Detailed baselines

| System | What its authors already provide | Where it fits here |
|---|---|---|
| **rosbag2 + MCAP** | Recording of selected ROS topics, file splitting and playback. MCAP separates log and publish time and supports indexed topic/time reads. [rosbag2 0.26.11](https://github.com/ros2/rosbag2/tree/0.26.11#recording-data) · [MCAP format](https://mcap.dev/spec#message-op0x05) | Use it for raw messages; don't build a bag format. Put a session, explicit sequence cutoff and evidence references above it. Opening a recorded file is not a live policy test. |
| **Robot Experience Memory** | Records state/action/outcome, replays episodes, retrieves similar experiences and suggests recovery. Its ROS helpers attach bag references but explicitly do not open or validate the bag. The retrieval interface is already replaceable. [Project](https://github.com/aditya89bh/robot-experience-memory) · [ROS integration](https://github.com/aditya89bh/robot-experience-memory/blob/98a7cdafa91e09367d8e6d20095a2badb3fa7ab2/docs/ros2.md) · [retrieval interface](https://github.com/aditya89bh/robot-experience-memory/blob/98a7cdafa91e09367d8e6d20095a2badb3fa7ab2/src/robot_experience_memory/retrieval/interface.py) | A close baseline for “what happened on the last similar pick?” Adapt its retrieval output to our evidence IDs. Compare under a fixed prefix and verify that the referenced raw window can actually be opened. |
| **RobotMem** | Persists experiences and perceptions, supports sessions, and retrieves using hybrid text/vector and spatial/context filters. Its ROS recall service exposes result count, confidence, session and filters; the inspected request has no dedicated as-of prefix or deadline fields. [Project and APIs](https://github.com/robotmem/robotmem#7-apis) · [ROS recall request](https://github.com/robotmem/robotmem/blob/c3e2ec216a7366972b567c2766aeca2227ba084a/ros/robotmem_msgs/srv/Recall.srv) | Candidate retriever or entire-system baseline. Supply the **same eligible data before ranking**, not just a filter on its final top results. Caller-side timeouts are possible; measure whether work continues after a timeout. |
| **EMOS EmbodiedAgents + eMEM** | Its ROS Memory component configures input layers, an embedding client and a consolidation client, constructs an eMEM backend, and exposes memory tools. eMEM already supports semantic/spatial/temporal queries, episodes, summaries and component ablations including no consolidation. [ROS component](https://github.com/automatika-robotics/embodied-agents/blob/main/agents/components/memory.py) · [eMEM architecture and benchmark](https://github.com/automatika-robotics/emem#academic-benchmarks) | Closest overlap with the full idea. Use the existing stack when deploying these capabilities matters more than isolating algorithms. For a comparison, first wrap one eMEM path under the same source IDs, decision prefixes and budgets; run its native configuration separately and label any differences. |

**What this review does not establish.** These are implementation references, not a systematic novelty search or head-to-head results. The local demo does not execute Robot Experience Memory, RobotMem or eMEM. It cannot establish a win over them. Optimize the integration only after comparing an external adapter against the fixture baseline; verify the pinned code, license and model/data terms before redistribution.

### Two implementation details that change the experiment

1. **Do not infer arrival order from a bag timestamp.** In the inspected rosbag2 release the MCAP writer sets the message sequence field to zero and assigns the receive/send timestamps to separate fields. The player's receive-time comparator supplies no second key for ties. Journal accepted ingress order when collecting a live stream. A deterministic import order chosen after the fact is useful, but it does not reconstruct a robot's historical decision boundary. [MCAP writer](https://github.com/ros2/rosbag2/blob/0.26.11/rosbag2_storage_mcap/src/mcap_storage.cpp#L805-L815) · [player comparator](https://github.com/ros2/rosbag2/blob/0.26.11/rosbag2_transport/src/rosbag2_transport/player.cpp#L345-L354)
2. **A SQLite snapshot is not free and is not a raw-file transaction.** WAL supports a stable reader view while a writer commits, but there is one writer at a time, and long-running readers can prevent a checkpoint from finishing. Copy the bounded metadata needed for a decision, close the database read, then rank or fetch media. A separate sealed-file manifest and an explicit coverage status are necessary for retained raw evidence. [SQLite WAL: concurrency and checkpointing](https://www.sqlite.org/wal.html#concurrency)
