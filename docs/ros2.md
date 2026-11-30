# ROS 2 integration

The mem-ros node connects the SDK to a ROS 2 robot. Sensor topics flow in, and recall services answer questions. The core library never imports ROS, so you can develop plugins on a laptop and load the same code into the node.

**On this page:** [Requirements](#requirements) · [Run the node](#run-the-node) · [Use your own plugins](#use-your-own-plugins) · [Node flags](#node-flags) · [Record raw sensor data](#record-raw-sensor-data) · [Current limits](#current-limits)

## Requirements

- ROS 2 Jazzy, sourced in your shell (`source /opt/ros/jazzy/setup.bash`)
- mem-ros installed, or `src/` on `PYTHONPATH`

## Run the node

[ros2/shadow_node.py](../ros2/shadow_node.py) subscribes to two topics and serves two read-only services:

| Direction | Name | Type | Content |
| --- | --- | --- | --- |
| In | `/object/location` | `std_msgs/String` | JSON such as `{"entity": "cup", "location": "shelf"}` |
| In | `/pick/outcome` | `std_msgs/String` | JSON such as `{"entity": "cup", "outcome": "slip"}` |
| Out | `/mem_ros/recall_last_location` | `std_srvs/Trigger` | The answer, status and evidence as JSON |
| Out | `/mem_ros/recall_last_outcome` | `std_srvs/Trigger` | The answer, status and evidence as JSON |

```sh
python ros2/shadow_node.py --root /tmp/mem-ros-shadow --entity cup

# in another terminal
ros2 topic pub --once /object/location std_msgs/String '{data: "{\"entity\": \"cup\", \"location\": \"shelf\"}"}'
ros2 service call /mem_ros/recall_last_location std_srvs/srv/Trigger
```

The node only observes and answers. It never publishes robot commands.

## Use your own plugins

Point the node at a config file and at a function that returns your plugin `Registry` (see [Building your own memory algorithm](building-plugins.md)):

```sh
export PYTHONPATH="$PWD/src:$PWD/examples"
python ros2/shadow_node.py --root /tmp/mem-ros-shadow \
    --config examples/custom_retriever.json --plugins custom_retriever:registry
ros2 service call /mem_ros/recall_last_outcome std_srvs/srv/Trigger
```

## Node flags

| Flag | Default | Description |
| --- | --- | --- |
| `--root DIR` | required | Store directory |
| `--config FILE` | built-in defaults | `robot-memory.config.v1` JSON. Its `topics` must include `/pick/outcome` and `/object/location` |
| `--plugins module:function` | none | Imported at startup. The function must return a `robot_memory.Registry` |
| `--entity NAME` | `cup` | Entity the recall services answer about |
| `--mode`, `--format` | from config | Override `mode` or `evidence_format` |
| `--session ID` | random | Unique per recording or clock epoch |
| `--queue-cap N` | `64` | Ingest queue bound |
| `--deadline-ms N` | `100` | Recall deadline for service calls |

## Record raw sensor data

[ros2/record_sensors.sh](../ros2/record_sensors.sh) runs `ros2 bag record` to MCAP, keeping full-fidelity camera and joint data next to mem-ros's own evidence log. Edit its topic list to match your robot.

```sh
sh ros2/record_sensors.sh /tmp/my-bag
```

## Current limits

- The node ingests JSON over `std_msgs/String` and answers through `std_srvs/Trigger`. Typed `.msg`/`.srv` interfaces are on the [roadmap](roadmap.md).
- It answers `last_location` and `last_outcome` for one configured entity.
- It runs as a Python script, not yet as a colcon package with a launch file.
