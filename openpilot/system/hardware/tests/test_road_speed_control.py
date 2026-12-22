import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from openpilot.selfdrive.car.tesla_road_speed import RoadSpeed
from openpilot.system.hardware import road_speed_control as road


class Inputs(dict):
  def all_checks(self, services):
    return all(self.valid[s] for s in services)

  def update(self, timeout):
    pass


class TestRoadControl(unittest.TestCase):
  def setUp(self):
    self.now = 10**10
    self.cfg = dict(road.DEFAULTS, enabled=True, sync=True, mode=2)
    self.cs = NS(vEgo=14., canValid=True, brakePressed=False, gasPressed=False, cruiseState=NS(enabled=True))
    self.cc = NS(enabled=True, longActive=True, cruiseControl=NS(cancel=False), actuators=NS(accel=0.))
    self.sm = Inputs(carControl=self.cc, gpsLocation=NS(hasFix=False, horizontalAccuracy=0.), liveMapDataSP=NS())
    self.sm.valid = dict.fromkeys(self.sm, True)
    self.ctrl = RoadSpeed.__new__(RoadSpeed)
    self.ctrl.maps, self.ctrl.gps, self.ctrl.sync = self.sm, "gpsLocation", True
    self.ctrl.next_map = self.ctrl.last_tx = self.ctrl.next_p4_check = 0
    self.ctrl.reset()

  def tick(self, limit=80, speed=50, tick=0, lateral=False, control=True, confirm=None):
    self.now += 100_000_000
    self.sm.logMonoTime = dict.fromkeys(self.sm, self.now)
    self.cs.vCruise = self.cs.vCruiseCluster = speed
    self.cs.cruiseState.speed = speed / 3.6
    self.ctrl.settings = self.cfg, {"ns": self.now, "token": confirm}, self.now
    frames = [(646, bytes([0, 32, speed, 1, 0, 0, 0, 0]), 0), (923, bytes([0, limit//5, 0, 0, 0, 0, 0, 0]), 2),
              (962, bytes([1, 0, 0, tick, 0, 0, 0, 0]), 1)]
    sends = [(0x2B9, bytes([0, 64, 0, 0, 0, 0, 0, 0]), 0)] if control else []
    with patch("time.monotonic_ns", return_value=self.now):
      cap = self.ctrl.update([(self.now, frames)], self.cs, self.sm, lateral)
      self.ctrl.append_tick(sends, self.cs, self.cc)
    return cap, [d[3] for a, d, b in sends if a == 962 and b == 1]

  def test_optional_display_backoff(self):
    self.tick()
    with (patch.object(road, "config", return_value=self.cfg),
          patch.object(road, "p4_sample", side_effect=[None, {"comparison": "agree"}, None]) as read,
          patch.object(road, "write") as write):
      for i in range(12):
        with patch("time.monotonic_ns", return_value=self.now + i * 100_000_000):
          self.ctrl.refresh()
      self.assertEqual(read.call_count, 3)
      self.assertEqual(write.call_count, 12)
      self.assertEqual(write.call_args_list[10].args[1]["p4"], {"comparison": "agree"})
      self.assertIsNone(write.call_args_list[11].args[1]["p4"])

  def test_feedback_and_timeout(self):
    for _ in range(10):
      self.assertEqual(self.tick(100), (50, []))
    self.assertEqual(self.tick(100), (80, [1]))
    for _ in range(4):
      self.assertEqual(self.tick(100, 51), (80, []))
    self.assertEqual(self.tick(100, 51), (80, [1]))
    for _ in range(18):
      self.assertEqual(self.tick(100, 51)[1], [])
    self.assertTrue(self.ctrl.row["sync_fault"])
    self.assertEqual(self.ctrl.row["state"], "blocked")
    self.assertEqual(self.ctrl.cap, 50.)

  def test_timeout_and_late_feedback_preserve_lower_caps(self):
    for i in range(20):
      cap, ticks = self.tick(40, 80)
      self.assertEqual(ticks, [63] if i == 5 else [])
    self.assertTrue(self.ctrl.sync_fault)
    self.assertEqual(self.tick(40, 79), (40., []))
    for _ in range(8):
      cap, ticks = self.tick(30, 79)
      self.assertFalse(ticks)
    self.assertEqual(cap, 30.)
    for _ in range(15):
      self.assertEqual(self.tick(70, 79), (30., []))
    self.assertEqual(self.tick(70, 78, 63), (78., []))
    self.assertEqual(self.ctrl.row["state"], "manual")
    self.cc.enabled = False
    self.tick()
    self.assertFalse(self.ctrl.sync_fault)

  def test_wrong_direction_feedback_cannot_lift_limit(self):
    for _ in range(6):
      self.tick(40, 80)
    self.assertEqual(self.tick(40, 81), (40., []))
    self.assertTrue(self.ctrl.sync_fault)

  def test_down_and_manual(self):
    self.cfg["mode"] = 1
    for _ in range(5):
      self.tick(40)
    self.assertEqual(self.tick(40), (40, [63]))
    self.assertEqual(self.tick(40, 51, 1), (51, []))
    self.assertEqual(self.ctrl.row["state"], "manual")

  def test_confirm(self):
    self.cfg["mode"] = 3
    for _ in range(15):
      self.assertEqual(self.tick(confirm="old"), (50, []))
    self.assertEqual(self.tick(confirm=self.ctrl.row["token"]), (80, [1]))

  def test_guards(self):
    for guard in ("lateral", "gas", "brake", "cancel", "sync", "inactive", "stock", "stale", "decel"):
      with self.subTest(guard=guard):
        self.ctrl.reset()
        self.cs.gasPressed, self.cs.brakePressed = guard == "gas", guard == "brake"
        self.cc.cruiseControl.cancel = guard == "cancel"
        self.cc.longActive = guard != "inactive"
        self.cc.actuators.accel = -1 if guard == "decel" else 0
        self.sm.valid["carControl"] = guard != "stale"
        self.cfg["sync"] = guard != "sync"
        for _ in range(20):
          self.assertFalse(self.tick(lateral=guard == "lateral", control=guard != "stock")[1])
