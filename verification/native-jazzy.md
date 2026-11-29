# Native Jazzy recording-to-recall smoke test

Four consecutive runs passed on Debian 13 with isolated RoboStack Jazzy, Fast DDS, and rosbag2 MCAP 0.26.11. Each run used an unused local ROS domain.

1. Publish four numbered ROS `std_msgs/msg/String` markers on the object-location topic; the first two report shelf, the next two drawer.
2. Record ROS CDR using the native rosbag2 MCAP writer and force a time-based split between IDs 2 and 3.
3. While the recorder still has its second file open, decode the first file and check that IDs 1 and 2 match exactly. Recall shelf and cite ID 2.
4. After recording stops, check the complete ordered payload ledger and recall drawer with ID 4 in both memory modes.

All 16 published markers were recovered exactly once across the four runs. Native file splits, historical recall during recording, and final recall in both modes passed. Exact package builds and reports are in [the result record](results/jazzy-native-canary.json). This covers the canary's adapter for structured markers, not live camera ingestion, all-purpose bag indexing, ROS QoS or latency under load, the separate shadow node, a VLM, or robot control.

## Reproduce

With Jazzy, rclpy, rosbag2-py, rosbag2 CLI and rosbag2-storage-mcap available, from the repo root:

```sh
export PYTHONPATH="$PWD/src"
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_DOMAIN_ID=150
out="$(mktemp -d)"
python verification/ros_jazzy_canary.py --split --out "$out/canary"
```

Choose an unused ROS domain. The output includes the expected ledger, recorder log, native bag, SDK stores, and report. This host's isolated package environment came from [RoboStack's Jazzy channel](https://robostack.github.io/jazzy.html).
