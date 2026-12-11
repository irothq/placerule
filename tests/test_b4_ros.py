# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B4: translation to Nav2 masks / Open-RMF zone sets, and the ROS 2 node wiring.

No ROS 2 is installed here: the node is exercised against stand-in rclpy/message modules
(they record what is published). A real Nav2 run in simulation is still open (README, "Not verified yet").
Expected cells are worked out by hand from the hotel example (grid 0.5 m, 52 x 40 cells).
"""

import importlib.util
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime
from types import ModuleType, SimpleNamespace

import pytest
from conftest import ROOT, VALID, load

from placerule.decide import Engine
from placerule.ros_bridge import (FILTER_INFO, KEEPOUT, OUTSIDE, Context, Grid, Runtime, evaluate,
                                  read_line, rmf_zone_sets, speed_value)

HOTEL = load(VALID / "pro-hotel-rhein.json")
ENGINE = Engine(HOTEL)
GRID = Grid(0.5, 0.0, 0.0, 52, 40)
DAY = datetime.fromisoformat("2027-03-10T14:03:00+01:00")
NIGHT = datetime.fromisoformat("2027-03-10T23:30:00+01:00")


def cells(x0, y0, x1, y1, res=0.5):
    return {(c, r) for c in range(int(x0 / res), int(x1 / res)) for r in range(int(y0 / res), int(y1 / res))}


def keepout_cells(ev, grid=GRID):
    return {(i % grid.width, i // grid.width) for i, v in enumerate(ev.keepout) if v == KEEPOUT}


ALL = cells(0, 0, 26, 20)
TECHNIK = cells(12, 10, 18, 20)
KUECHE = cells(0, 10, 12, 20)
LOBBY = cells(0, 0, 20, 10)
REZ = cells(20, 0, 26, 10)


def test_humanoid_day_only_technical_room_is_keepout():
    ev = evaluate(ENGINE, Context("humanoid", DAY), "EG", GRID)
    assert keepout_cells(ev) == TECHNIK and len(TECHNIK) == 240
    assert ev.no_goal == ["H1-EG-TECHNIK"]


def test_transport_night_kitchen_becomes_keepout():
    ev = evaluate(ENGINE, Context("transport_robot", NIGHT), "EG", GRID)
    assert keepout_cells(ev) == TECHNIK | KUECHE and len(TECHNIK | KUECHE) == 720


def test_delivery_robot_only_lobby_and_with_filter_reception():
    plain = evaluate(ENGINE, Context("delivery_robot", DAY), "EG", GRID)
    assert ALL - keepout_cells(plain) == LOBBY
    d2 = evaluate(ENGINE, Context("delivery_robot", DAY, "Example Robotics", "D2"), "EG", GRID)
    assert ALL - keepout_cells(d2) == LOBBY | REZ


def test_concave_zone_is_rasterized_by_its_polygon_not_its_box():
    doc = load(VALID / "pro-hotel-rhein.json")
    kitchen = next(z for z in doc["zones"] if z["zone_id"] == "H1-EG-KUECHE")
    kitchen["polygon"] = [[0, 10], [12, 10], [12, 20], [6, 20], [6, 16], [0, 16]]  # L-shape
    ev = evaluate(Engine(doc), Context("transport_robot", NIGHT), "EG", GRID)
    l_shape = cells(0, 10, 12, 16) | cells(6, 16, 12, 20)
    assert keepout_cells(ev) == TECHNIK | l_shape
    assert not keepout_cells(ev) & cells(0, 16, 6, 20)


def test_overlapping_zones_most_restrictive_wins():
    doc = load(VALID / "pro-hotel-rhein.json")
    doc["zones"].append({"zone_id": "H1-EG-PODEST", "zone_type": "lobby", "level": "EG",
                         "polygon": [[2, 2], [4, 2], [4, 4], [2, 4]]})  # inside the lobby
    doc["rules"].append({"rule_id": "x-podest", "agent": "transport_robot", "zone": "H1-EG-PODEST",
                         "action": "enter", "effect": "deny"})
    doc["rules"].append({"rule_id": "x-slow", "agent": "transport_robot", "zone": "H1-EG-LOBBY",
                         "action": "traverse", "effect": "require", "requirement": {"speed_max_mps": 1.0}})
    doc["rules"].append({"rule_id": "x-slower", "agent": "transport_robot", "zone": "H1-EG-REZ",
                         "action": "traverse", "effect": "require", "requirement": {"speed_max_mps": 0.25}})
    doc["zones"].append({"zone_id": "H1-EG-THEKE", "zone_type": "lobby", "level": "EG",
                         "polygon": [[19, 0], [21, 0], [21, 2], [19, 2]]})  # straddles lobby and reception
    doc["rules"].append({"rule_id": "x-theke", "agent": "transport_robot", "zone": "H1-EG-THEKE",
                         "action": "traverse", "effect": "require", "requirement": {"speed_max_mps": 0.5}})
    ev = evaluate(Engine(doc), Context("transport_robot", DAY), "EG", GRID)
    assert keepout_cells(ev) == TECHNIK | cells(2, 2, 4, 4)
    speed = {(i % 52, i // 52): v for i, v in enumerate(ev.speed)}
    assert speed[(2, 10)] == 20  # lobby only: 1.0 m/s
    assert speed[(38, 0)] == 10  # lobby 1.0 and counter 0.5: the lower limit
    assert speed[(41, 0)] == 5  # reception 0.25 and counter 0.5: the lower limit


def test_speed_mask_in_kitchen_for_transport_by_day():
    ev = evaluate(ENGINE, Context("transport_robot", DAY), "EG", GRID)
    slow = {(i % 52, i // 52) for i, v in enumerate(ev.speed) if v}
    assert slow == KUECHE
    assert {v for v in ev.speed if v} == {10}  # 0.5 m/s / 0.05
    assert speed_value(0.5) == 10 and speed_value(1.6) == 32 and speed_value(0.01) == 1 and speed_value(99) == 100


def test_sensor_policy_and_unknown_presence():
    ev = evaluate(ENGINE, Context("cleaning_robot", DAY), "EG", GRID)
    video = {z: p["record_video"] for z, p in ev.sensor_policy.items()}
    assert video.pop("H1-EG-LOBBY") == "allow"
    assert set(video.values()) == {"deny"} and OUTSIDE in video


def test_presence_reported_by_robot_changes_upper_floor():
    rt = Runtime(str(VALID / "pro-hotel-rhein.json"), "cleaning_robot", "OG1", Grid(0.5, 0, 0, 52, 20))
    rt.load(DAY)
    rt.set_context('{"presence": []}')
    free = rt.evaluate(DAY)
    assert keepout_cells(free, rt.grid) == set()
    rt.set_context('{"presence": ["guests"]}')
    guests = rt.evaluate(DAY)
    assert keepout_cells(guests, rt.grid) == cells(0, 3, 12, 10)  # rooms 101 and 102


def bfs(mask, grid, start, goal, respect=True):
    seen, q = {start: None}, deque([start])
    while q:
        cur = q.popleft()
        if cur == goal:
            path = []
            while cur is not None:
                path.append(cur)
                cur = seen[cur]
            return path[::-1]
        c, r = cur
        for nc, nr in ((c + 1, r), (c - 1, r), (c, r + 1), (c, r - 1)):
            if 0 <= nc < grid.width and 0 <= nr < grid.height and (nc, nr) not in seen:
                if respect and mask[nr * grid.width + nc] == KEEPOUT:
                    continue
                seen[(nc, nr)] = cur
                q.append((nc, nr))
    return None


def test_planner_on_mask_goes_around_kitchen_at_night():
    # Map 30 x 24 m: north of y = 20 lies free space outside every zone. Kitchen (x 0-12) and technical
    # room (x 12-18) form a wall at y 10-20; the only way north is the gap at x 18-26.
    grid = Grid(0.5, 0.0, 0.0, 60, 48)
    ev = evaluate(ENGINE, Context("transport_robot", NIGHT), "EG", grid)
    start, goal = (2, 2), (2, 46)  # lobby (1.25, 1.25) -> (1.25, 23.25)
    path = bfs(ev.keepout, grid, start, goal)
    straight = bfs(ev.keepout, grid, start, goal, respect=False)
    assert path is not None and len(straight) == 45
    assert not any(ev.keepout[r * grid.width + c] == KEEPOUT for c, r in path)
    assert min(c for c, r in path if 20 <= r < 40) >= 36  # crosses the wall only at x >= 18 m
    assert len(path) > len(straight) + 60
    by_day = evaluate(ENGINE, Context("transport_robot", DAY), "EG", grid)
    assert len(bfs(by_day.keepout, grid, start, goal)) < len(path)  # by day: through the kitchen west of technik


def test_rmf_zone_sets_for_delivery_robot():
    out = rmf_zone_sets(ENGINE, Context("delivery_robot", DAY))
    sets = out["zone_sets"]
    others = sorted(z["zone_id"] for z in HOTEL["zones"] if z["zone_id"] != "H1-EG-LOBBY")
    assert sorted(sets["placerule:delivery_robot:keepout"]) == others
    assert sorted(sets["placerule:delivery_robot:no_goal"]) == others
    assert "H1-EG-LOBBY" not in sets["placerule:delivery_robot:no_video"]
    assert set(out["levels"]) == {"EG", "OG1"} and len(out["levels"]["EG"]) == 6
    assert out["placerule"]["revision"] == 3


def test_read_line_and_fallback():
    line = read_line(ENGINE, "file:hotel.json", DAY, "humanoid")
    assert line == (f"PLACERULE_READ id=urn:placerule:example:hotel-rhein revision=3 hash={ENGINE.ref['hash']} "
                    "source=file:hotel.json read_at=2027-03-10T14:03:00+01:00 agent=humanoid")
    rt = Runtime("/nonexistent/placerule.json", "humanoid", "EG", GRID)
    assert rt.load(DAY).startswith("PLACERULE_FALLBACK reason=not_found source=/nonexistent/placerule.json")
    ev = rt.evaluate(DAY)
    assert set(ev.keepout) == {0} and ev.sensor_policy == {OUTSIDE: {"record_video": "deny", "record_audio": "deny"}}


def test_expected_hash_mismatch_falls_back():
    rt = Runtime(str(VALID / "pro-hotel-rhein.json"), "humanoid", "EG", GRID, expected_hash="sha256:" + "1" * 64)
    assert "reason=hash_mismatch" in rt.load(DAY)


# --- node wiring with stand-in ROS modules -------------------------------------------------

class FakePub:
    def __init__(self):
        self.sent = []

    def publish(self, msg):
        self.sent.append(msg)


def _grid_msg():
    return SimpleNamespace(header=SimpleNamespace(frame_id="", stamp=None),
                           info=SimpleNamespace(resolution=0.0, width=0, height=0,
                                                origin=SimpleNamespace(position=SimpleNamespace(x=0.0, y=0.0),
                                                                       orientation=SimpleNamespace(w=0.0))),
                           data=[])


def _info_msg():
    return SimpleNamespace(header=SimpleNamespace(frame_id="", stamp=None), type=-1, filter_mask_topic="",
                           base=None, multiplier=None)


@pytest.fixture
def node_module(monkeypatch):
    params = {}
    logs = []

    class FakeNode:
        def __init__(self, name):
            self.publishers, self.subs, self.timers = {}, {}, []

        def declare_parameter(self, name, default):
            return SimpleNamespace(value=params.get(name, default))

        def create_publisher(self, typ, topic, qos):
            self.publishers[topic] = FakePub()
            return self.publishers[topic]

        def create_subscription(self, typ, topic, cb, qos):
            self.subs[topic] = cb

        def create_timer(self, period, cb):
            self.timers.append((period, cb))

        def get_logger(self):
            return SimpleNamespace(info=lambda m: logs.append(("info", m)), warning=lambda m: logs.append(("warn", m)))

        def get_clock(self):
            return SimpleNamespace(now=lambda: SimpleNamespace(to_msg=lambda: "stamp"))

    mods = {
        "rclpy": ModuleType("rclpy"), "rclpy.node": ModuleType("rclpy.node"), "rclpy.qos": ModuleType("rclpy.qos"),
        "nav_msgs": ModuleType("nav_msgs"), "nav_msgs.msg": ModuleType("nav_msgs.msg"),
        "nav2_msgs": ModuleType("nav2_msgs"), "nav2_msgs.msg": ModuleType("nav2_msgs.msg"),
        "std_msgs": ModuleType("std_msgs"), "std_msgs.msg": ModuleType("std_msgs.msg"),
    }
    mods["rclpy.node"].Node = FakeNode
    mods["rclpy.qos"].QoSProfile = lambda **kw: SimpleNamespace(**kw)
    mods["rclpy.qos"].DurabilityPolicy = SimpleNamespace(TRANSIENT_LOCAL="transient_local")
    mods["rclpy.qos"].ReliabilityPolicy = SimpleNamespace(RELIABLE="reliable")
    mods["nav_msgs.msg"].OccupancyGrid = _grid_msg
    mods["nav2_msgs.msg"].CostmapFilterInfo = _info_msg
    mods["std_msgs.msg"].String = lambda data="": SimpleNamespace(data=data)
    for name, mod in mods.items():
        monkeypatch.setitem(sys.modules, name, mod)
    path = ROOT / "ros" / "placerule_ros" / "placerule_ros" / "node.py"
    spec = importlib.util.spec_from_file_location("placerule_ros_node_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.PlaceruleNode, "now", lambda self: NIGHT)
    return module, params, logs


def test_node_publishes_masks_info_and_status(node_module):
    module, params, logs = node_module
    params.update({"source": str(VALID / "pro-hotel-rhein.json"), "agent_class": "transport_robot", "level": "EG",
                   "resolution": 0.5, "width": 52, "height": 40})
    node = module.PlaceruleNode()
    pubs = node.publishers
    assert set(pubs) == {"keepout_filter_mask", "keepout_costmap_filter_info", "speed_filter_mask",
                         "speed_costmap_filter_info", "placerule/sensor_policy", "placerule/status",
                         "placerule/answer"}
    mask = pubs["keepout_filter_mask"].sent[-1]
    assert keepout_cells(SimpleNamespace(keepout=mask.data)) == TECHNIK | KUECHE
    assert (mask.info.width, mask.info.height, mask.info.resolution, mask.header.frame_id) == (52, 40, 0.5, "map")
    info = pubs["keepout_costmap_filter_info"].sent[-1]
    assert (info.type, info.base, info.multiplier, info.filter_mask_topic) == (0, 0.0, 1.0, "keepout_filter_mask")
    sinfo = pubs["speed_costmap_filter_info"].sent[-1]
    assert (sinfo.type, sinfo.multiplier) == (FILTER_INFO["speed"]["type"], 0.05)
    status = json.loads(pubs["placerule/status"].sent[-1].data)
    assert status["valid"] and status["read_line"].startswith("PLACERULE_READ ")
    assert logs[0][0] == "info" and logs[0][1].startswith("PLACERULE_READ ")
    assert sorted(p for p, _ in node.timers) == [60.0, 3600.0]


def test_node_republishes_only_on_change(node_module):
    module, params, _ = node_module
    params.update({"source": str(VALID / "pro-hotel-rhein.json"), "agent_class": "cleaning_robot", "level": "OG1",
                   "resolution": 0.5, "width": 52, "height": 20})
    node = module.PlaceruleNode()
    pub = node.publishers["keepout_filter_mask"]
    n = len(pub.sent)
    node.publish()
    assert len(pub.sent) == n  # nothing changed
    node.subs["placerule/context"](SimpleNamespace(data='{"presence": []}'))
    assert len(pub.sent) == n + 1
    node.subs["placerule/context"](SimpleNamespace(data="not json"))
    assert len(pub.sent) == n + 1


def test_node_refuses_missing_parameters(node_module):
    module, params, _ = node_module
    with pytest.raises(ValueError):
        module.PlaceruleNode()


def test_ros_package_metadata():
    pkg = ET.parse(ROOT / "ros" / "placerule_ros" / "package.xml").getroot()
    assert pkg.get("format") == "3" and pkg.findtext("name") == "placerule_ros"
    assert pkg.find("export/build_type").text == "ament_python"
    deps = {d.text for d in pkg.findall("exec_depend")}
    assert {"rclpy", "nav_msgs", "nav2_msgs", "std_msgs"} <= deps
    setup = (ROOT / "ros" / "placerule_ros" / "setup.py").read_text()
    assert "placerule_node = placerule_ros.node:main" in setup
    for rel in ("launch/placerule.launch.py", "config/hotel_eg.yaml", "resource/placerule_ros"):
        assert (ROOT / "ros" / "placerule_ros" / rel).exists()


# --- B14: look-ahead and the ask topic -------------------------------------------------------

def test_runtime_ask_answers_with_the_robots_own_context():
    rt = Runtime(str(VALID / "pro-hotel-rhein.json"), "cleaning_robot", "OG1", Grid(0.5, 0, 0, 52, 20))
    rt.load(NIGHT)
    room = '{"zone": "H1-OG1-101", "action": "enter"}'
    assert rt.ask(room, NIGHT)["effect"] == "deny"  # presence unknown: cautious
    rt.set_context('{"presence": []}')
    assert rt.ask(room, NIGHT)["effect"] == "allow"
    rt.set_context('{"presence": ["guests"]}')
    assert rt.ask(room, NIGHT)["effect"] == "deny"
    other = rt.ask('{"zone": "H1-EG-KUECHE", "action": "enter", "agent": "transport_robot"}', NIGHT)
    assert other["effect"] == "deny" and other["placerule"]["revision"] == 3  # any class can be asked about


def test_runtime_ask_never_raises():
    rt = Runtime(str(VALID / "pro-hotel-rhein.json"), "cleaning_robot", "OG1", Grid(0.5, 0, 0, 52, 20))
    rt.load(NIGHT)
    for bad in ("not json", "[]", "{}", '{"zone": "Z"}', '{"zone": "Z", "action": "fly"}', '{"zone": "Z", "action": "enter", "x": 1}',
                '{"zone": "Z", "action": "enter", "at": "tomorrow"}', '{"zone": 5, "action": "enter"}'):
        answer = rt.ask(bad, NIGHT)
        assert "error" in answer and "effect" not in answer, bad


def test_runtime_ask_without_a_document_answers_as_without_placerule():
    rt = Runtime("/nonexistent/placerule.json", "humanoid", "EG", Grid(0.5, 0, 0, 4, 4))
    rt.load(NIGHT)
    answer = rt.ask('{"zone": "Z", "action": "record_video"}', NIGHT)
    assert answer["effect"] == "deny" and answer["reason"] == "no_valid_placerule"


def test_node_answers_on_the_ask_topic(node_module):
    module, params, _ = node_module
    params.update({"source": str(VALID / "pro-hotel-rhein.json"), "agent_class": "transport_robot", "level": "EG",
                   "resolution": 0.5, "width": 52, "height": 40})
    node = module.PlaceruleNode()
    node.subs["placerule/ask"](SimpleNamespace(data='{"zone": "H1-EG-KUECHE", "action": "enter"}'))
    answer = json.loads(node.publishers["placerule/answer"].sent[-1].data)
    assert answer["effect"] == "deny" and answer["reason"] == "rule"
    node.subs["placerule/ask"](SimpleNamespace(data="garbage"))
    assert "error" in json.loads(node.publishers["placerule/answer"].sent[-1].data)


def test_node_masks_look_ahead_by_default(node_module, monkeypatch):
    module, params, _ = node_module
    closing = datetime.fromisoformat("2027-03-10T21:59:40+01:00")  # the kitchen closes at 22:00
    monkeypatch.setattr(module.PlaceruleNode, "now", lambda self: closing)
    params.update({"source": str(VALID / "pro-hotel-rhein.json"), "agent_class": "transport_robot", "level": "EG",
                   "resolution": 0.5, "width": 52, "height": 40})
    ahead = module.PlaceruleNode().publishers["keepout_filter_mask"].sent[-1]
    assert keepout_cells(SimpleNamespace(keepout=ahead.data)) == TECHNIK | KUECHE
    params["lookahead_sec"] = 0.0
    now_only = module.PlaceruleNode().publishers["keepout_filter_mask"].sent[-1]
    assert keepout_cells(SimpleNamespace(keepout=now_only.data)) == TECHNIK


def test_node_refuses_a_negative_resolution_and_names_the_parameter(node_module):
    module, params, _ = node_module
    params.update({"source": str(VALID / "pro-hotel-rhein.json"), "width": 10, "height": 10, "resolution": -1.0})
    with pytest.raises(ValueError, match="resolution"):
        module.PlaceruleNode()


def test_nav2_filter_snippet_uses_the_topics_the_node_publishes():
    text = (ROOT / "ros" / "placerule_ros" / "config" / "nav2_filters.yaml").read_text("utf-8")
    node_src = (ROOT / "ros" / "placerule_ros" / "placerule_ros" / "node.py").read_text("utf-8")
    for topic in re.findall(r'filter_info_topic: "/([a-z_]+)"', text):
        assert f'"{topic}"' in node_src, topic  # the node creates a publisher with exactly this name
    assert "nav2_costmap_2d::KeepoutFilter" in text and "nav2_costmap_2d::SpeedFilter" in text
    assert 'speed_limit_topic: "/speed_limit"' in text
    setup = (ROOT / "ros" / "placerule_ros" / "setup.py").read_text("utf-8")
    assert "config/nav2_filters.yaml" in setup


def test_ros_readme_names_every_topic_and_parameter_of_the_node():
    readme = (ROOT / "ros" / "placerule_ros" / "README.md").read_text("utf-8")
    node_src = (ROOT / "ros" / "placerule_ros" / "placerule_ros" / "node.py").read_text("utf-8")
    for name in re.findall(r'create_(?:publisher|subscription)\(\w+, "([a-z_/]+)"', node_src):
        assert f"`{name}`" in readme, name
    for name in re.findall(r'\("([a-z_]+)", (?:"|[-0-9])', node_src.split("declare_parameter")[1].split("if not p[")[0]):
        assert f"`{name}`" in readme, name
