# Roadmap

## Done

- [x] Pluggable writer, retriever, consolidator and store interfaces
- [x] Checksummed JSONL and MCAP evidence log
- [x] Recall pinned to decision time, with deadlines and explicit non-answers
- [x] ROS 2 Jazzy node with custom plugin loading
- [x] House simulation for comparing memory algorithms

## Next

- [ ] colcon/ament package with typed `.msg`/`.srv` interfaces, a launch file and ROS parameters
- [ ] Generic topic ingestion (images, point clouds) with QoS allowlists
- [ ] Gazebo simulation world feeding the ROS 2 node
- [ ] Reference plugins backed by vector search and scene graphs (in the style of ReMEmbR or Hydra; see [related work](prior-art.md))
- [ ] Disk-backed range index for multi-month recordings
- [ ] Process isolation for model-backed plugins

## Current limits

- The ROS 2 node handles JSON pick and location messages only. See [ROS 2 integration](ros2.md#current-limits).
- Live cameras, VLM inference, physical manipulation and long-term retention have not been tested yet.
- Designed for a single host: one process owns a store at a time.
