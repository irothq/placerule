# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""ROS 2 node: reads a Placerule and publishes Nav2 costmap filter masks and a sensor policy.

Topics (names as in the Nav2 keepout and speed filter tutorials):
  keepout_filter_mask, keepout_costmap_filter_info   nav_msgs/OccupancyGrid, nav2_msgs/CostmapFilterInfo
  speed_filter_mask, speed_costmap_filter_info       (type 2: absolute m/s)
  placerule/sensor_policy                            std_msgs/String (JSON per zone)
  placerule/status                                   std_msgs/String (JSON: valid, hash, read line)
  placerule/answer                                   std_msgs/String (JSON decision, or {"error": ...})
Subscribes:
  placerule/context                                  std_msgs/String (JSON {"presence": [...], "mode": "..."})
  placerule/ask                                      std_msgs/String (JSON {"zone": ..., "action": ...}, answered on placerule/answer)

All translation lives in placerule.ros_bridge (tested without ROS); this file only wires topics.
"""

import json
from datetime import datetime

import rclpy
from nav2_msgs.msg import CostmapFilterInfo
from nav_msgs.msg import OccupancyGrid
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

from placerule.ros_bridge import FILTER_INFO, Grid, Runtime, sensor_policy_json

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)


class PlaceruleNode(Node):
    def __init__(self):
        super().__init__("placerule")
        p = {name: self.declare_parameter(name, default).value for name, default in (
            ("source", ""), ("expected_hash", ""), ("agent_class", "transport_robot"), ("manufacturer", ""),
            ("model", ""), ("level", ""), ("frame_id", "map"), ("resolution", 0.05), ("origin_x", 0.0),
            ("origin_y", 0.0), ("width", 0), ("height", 0), ("reevaluate_sec", 60.0), ("reload_sec", 3600.0),
            ("lookahead_sec", -1.0))}
        if not p["source"] or p["width"] <= 0 or p["height"] <= 0:
            raise ValueError("parameters 'source', 'width' and 'height' are required")
        self.frame_id = p["frame_id"]
        # Masks are safe until the next refresh: the most restrictive of now and the coming interval
        # (negative = the refresh interval itself, 0 = off). See placerule.ros_bridge.evaluate_ahead.
        self.lookahead = float(p["reevaluate_sec"]) if p["lookahead_sec"] < 0 else float(p["lookahead_sec"])
        self.grid = Grid(p["resolution"], p["origin_x"], p["origin_y"], p["width"], p["height"])
        self.runtime = Runtime(p["source"], p["agent_class"], p["level"] or None, self.grid,
                               expected_hash=p["expected_hash"] or None,
                               manufacturer=p["manufacturer"] or None, model=p["model"] or None)
        self.pub = {
            "keepout_mask": self.create_publisher(OccupancyGrid, "keepout_filter_mask", LATCHED),
            "keepout_info": self.create_publisher(CostmapFilterInfo, "keepout_costmap_filter_info", LATCHED),
            "speed_mask": self.create_publisher(OccupancyGrid, "speed_filter_mask", LATCHED),
            "speed_info": self.create_publisher(CostmapFilterInfo, "speed_costmap_filter_info", LATCHED),
            "sensor": self.create_publisher(String, "placerule/sensor_policy", LATCHED),
            "status": self.create_publisher(String, "placerule/status", LATCHED),
            "answer": self.create_publisher(String, "placerule/answer", 10),
        }
        self.create_subscription(String, "placerule/context", self.on_context, 10)
        self.create_subscription(String, "placerule/ask", self.on_ask, 10)
        self._last = None
        self.reload()
        self.create_timer(float(p["reevaluate_sec"]), self.publish)
        self.create_timer(float(p["reload_sec"]), self.reload)

    def now(self) -> datetime:
        return datetime.now().astimezone()

    def reload(self):
        line = self.runtime.load(self.now())
        (self.get_logger().info if self.runtime.engine.valid else self.get_logger().warning)(line)
        self.pub["status"].publish(String(data=self.runtime.status_json()))
        self._last = None
        self.publish()

    def on_context(self, msg):
        try:
            self.runtime.set_context(msg.data)
        except (ValueError, TypeError) as e:
            self.get_logger().warning(f"placerule/context ignored: {e}")
            return
        self.publish()

    def _grid_msg(self, data):
        msg = OccupancyGrid()
        msg.header.frame_id = self.frame_id
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.info.resolution = float(self.grid.resolution)
        msg.info.width, msg.info.height = self.grid.width, self.grid.height
        msg.info.origin.position.x, msg.info.origin.position.y = float(self.grid.origin_x), float(self.grid.origin_y)
        msg.info.origin.orientation.w = 1.0
        msg.data = data
        return msg

    def _info_msg(self, kind, topic):
        msg = CostmapFilterInfo()
        msg.header.frame_id = self.frame_id
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.type = FILTER_INFO[kind]["type"]
        msg.filter_mask_topic = topic
        msg.base = float(FILTER_INFO[kind]["base"])
        msg.multiplier = float(FILTER_INFO[kind]["multiplier"])
        return msg

    def on_ask(self, msg):
        """A question on placerule/ask, e.g. {"zone": "H1-EG-KUECHE", "action": "enter"}; the answer goes to
        placerule/answer (the decision, or {"error": ...}). Nothing here raises into the executor."""
        answer = self.runtime.ask(msg.data, self.now())
        self.pub["answer"].publish(String(data=json.dumps(answer, sort_keys=True, separators=(",", ":"))))

    def publish(self):
        ev = self.runtime.evaluate(self.now(), self.lookahead)
        sensor = sensor_policy_json(ev, self.runtime.engine)
        state = (tuple(ev.keepout), tuple(ev.speed), sensor)
        if state == self._last:
            return
        self._last = state
        self.pub["keepout_mask"].publish(self._grid_msg(ev.keepout))
        self.pub["keepout_info"].publish(self._info_msg("keepout", "keepout_filter_mask"))
        self.pub["speed_mask"].publish(self._grid_msg(ev.speed))
        self.pub["speed_info"].publish(self._info_msg("speed", "speed_filter_mask"))
        self.pub["sensor"].publish(String(data=sensor))


def main(args=None):
    rclpy.init(args=args)
    node = PlaceruleNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
