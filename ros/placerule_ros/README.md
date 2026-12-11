# placerule_ros

A ROS 2 node that reads a Placerule and gives Nav2 what it needs to obey it: a keep-out mask, a speed mask, a sensor
policy per zone, and answers to questions from other nodes. All translation lives in `placerule/ros_bridge.py`,
which is tested without ROS; `placerule_ros/node.py` only wires topics.

## Status, honestly

- **Tested** against stand-in modules for `rclpy`, `nav_msgs`, `nav2_msgs` and `std_msgs`: topics, messages,
  parameters, republish-on-change, the ask topic, the look-ahead.
- **Simulated without ROS**: `placerule simulate` (see the README of the repository) moves robots through a day on
  the same masks and audits every step against the decision engine. It found two mistakes of the adapter
  (a speed mask that rounded up, stale masks after a rule change); both are fixed and tested.
- **Not run on a real ROS 2 / Nav2 / Gazebo**: `colcon build`, the launch file and `config/nav2_filters.yaml`
  have never been executed. The machine they were written on has neither ROS 2 nor Docker.

## Topics

| Topic | Type | Direction |
|---|---|---|
| `keepout_filter_mask`, `keepout_costmap_filter_info` | `nav_msgs/OccupancyGrid`, `nav2_msgs/CostmapFilterInfo` (type 0) | publishes (latched) |
| `speed_filter_mask`, `speed_costmap_filter_info` | same (type 2, absolute m/s, `value * 0.05`) | publishes (latched) |
| `placerule/sensor_policy` | `std_msgs/String` (JSON per zone: `record_video`, `record_audio`) | publishes (latched) |
| `placerule/status` | `std_msgs/String` (JSON: valid, hash, read line) | publishes (latched) |
| `placerule/answer` | `std_msgs/String` (JSON decision, or `{"error": ...}`) | publishes |
| `placerule/context` | `std_msgs/String` (JSON `{"presence": [...], "mode": "..."}`) | subscribes |
| `placerule/ask` | `std_msgs/String` (JSON `{"zone": "...", "action": "..."}`, optional agent, at, presence, mode, task) | subscribes |

## Parameters

| Parameter | Default | Meaning |
|---|---|---|
| `source` | required | path, `file:` or `https:` URL of the document, or a QR/NFC payload with `#hr-hash=` (a door page works too) |
| `width`, `height`, `resolution`, `origin_x`, `origin_y` | required / 0.05 / 0 | the grid of your map (must match it) |
| `frame_id` | `map` | frame of the published masks |
| `agent_class` | `transport_robot` | the class of this robot (SPEC 3) |
| `manufacturer`, `model` | empty | for rules with an `agent_filter` |
| `level` | empty | the floor this costmap covers (zones with that `level`) |
| `expected_hash` | empty | answer as without Placerule unless the document has this hash |
| `reevaluate_sec`, `reload_sec` | 60 / 3600 | how often masks are rebuilt and the document is read again |
| `lookahead_sec` | -1 | masks are the most restrictive of now and the coming interval; -1 = `reevaluate_sec`, 0 = off |

Without a valid document the node publishes masks as for an unknown place (only `*` rules and defaults) and
logs `PLACERULE_FALLBACK`; recording is denied (SPEC 5).

## Use

```bash
colcon build --packages-select placerule_ros
ros2 launch placerule_ros placerule.launch.py params_file:=config/hotel_eg.yaml
```

Merge `config/nav2_filters.yaml` into your Nav2 parameters. Questions from a task planner:

```bash
ros2 topic pub --once placerule/ask std_msgs/msg/String '{data: "{\"zone\": \"H1-EG-KUECHE\", \"action\": \"enter\"}"}'
ros2 topic echo placerule/answer
```
