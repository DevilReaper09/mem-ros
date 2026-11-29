#!/bin/sh
# Optional native recorder. Writes original CDR samples to a new directory, no playback.
set -eu
if [ "$#" != 1 ] || [ -e "$1" ]; then
    echo "Usage: sh ros2/record_sensors.sh NEW_BAG_DIRECTORY" >&2
    exit 2
fi
if ! command -v ros2 >/dev/null 2>&1; then
    echo "Source ROS 2 Jazzy and install its MCAP storage plugin before recording." >&2
    exit 2
fi
# Substitute the actual camera topic/type and match the publisher's QoS on your host.
exec ros2 bag record --storage mcap --max-bag-size 67108864 --output "$1" --topics /camera/image_raw /joint_states /pick/outcome /object/location
