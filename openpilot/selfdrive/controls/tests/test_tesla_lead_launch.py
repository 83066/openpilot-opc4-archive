import os
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

# Allow running locally on Mac without compiled cereal/capnp or numpy bindings
try:
  import openpilot.cereal  # noqa: F401
except Exception:
  cereal_mod = types.ModuleType("openpilot.cereal")
  cereal_mod.log = types.SimpleNamespace(
    LongitudinalPersonality=types.SimpleNamespace(relaxed=0, standard=1, aggressive=2),
    LaneChangeState=types.SimpleNamespace(off=0),
  )
  sys.modules["openpilot.cereal"] = cereal_mod

try:
  import numpy  # noqa: F401
except ImportError:
  const_mod = types.ModuleType("openpilot.common.constants")
  const_mod.CV = types.SimpleNamespace(MS_TO_KPH=3.6, KPH_TO_MS=1.0 / 3.6)
  sys.modules["openpilot.common.constants"] = const_mod
  rt_mod = types.ModuleType("openpilot.common.realtime")
  rt_mod.DT_MDL = 0.05
  sys.modules["openpilot.common.realtime"] = rt_mod

from openpilot.selfdrive.controls.lib import tesla_custom_config as cfg_mod
from openpilot.selfdrive.controls.lib.tesla_drive_assist import LeadPullawayLaunchController


class TestLeadPullawayLaunch(unittest.TestCase):
  def _make_ctrl(self, level: int) -> LeadPullawayLaunchController:
    ctrl = LeadPullawayLaunchController()
    ctrl._profile = cfg_mod.LEAD_LAUNCH_PROFILES[level]
    ctrl._refresh_config = lambda: None
    return ctrl

  def test_three_levels_confirm_speed_and_ramp_ordering(self):
    # 迅捷(2): triggers on frame 1 (0.05s) even when lead just started creeping (0.8 m/s, d=3.8m)
    swift = self._make_ctrl(2)
    active, a_swift = swift.update(
      v_ego=0.0, engaged=True, sensors_valid=True, red_light_blocking=False,
      lead_present=True, d_rel=3.8, v_lead=0.8, v_rel=0.3,
      mpc_a=0.8, mpc_should_stop=False, e2e_a=0.05, dt=0.05,
    )
    self.assertTrue(active)
    self.assertAlmostEqual(a_swift, 0.75, places=3)

    # 标准(1): does not trigger at 3.8m/0.8 m/s; needs 4.2m/1.1 m/s for 3 frames (0.15s)
    std = self._make_ctrl(1)
    for tick in range(1, 4):
      active, a_std = std.update(
        v_ego=0.0, engaged=True, sensors_valid=True, red_light_blocking=False,
        lead_present=True, d_rel=4.5, v_lead=1.3, v_rel=0.5,
        mpc_a=0.8, mpc_should_stop=False, e2e_a=0.05, dt=0.05,
      )
      self.assertEqual(active, tick >= 3)
    self.assertAlmostEqual(a_std, 0.55, places=3)

    # 保守(0): needs 5.0m/1.6 m/s for 6 frames (0.30s)
    cons = self._make_ctrl(0)
    for tick in range(1, 7):
      active, a_cons = cons.update(
        v_ego=0.0, engaged=True, sensors_valid=True, red_light_blocking=False,
        lead_present=True, d_rel=5.5, v_lead=1.8, v_rel=0.8,
        mpc_a=0.8, mpc_should_stop=False, e2e_a=0.05, dt=0.05,
      )
      self.assertEqual(active, tick >= 6)
    self.assertAlmostEqual(a_cons, 0.40, places=3)

    self.assertGreater(a_swift, a_std)
    self.assertGreater(a_std, a_cons)

  def test_red_light_hard_blocks_until_cleared_by_gas_override(self):
    ctrl = self._make_ctrl(2)
    # Lead runs red light (moving fast away), but red_light_blocking=True -> MUST stay blocked
    for _ in range(10):
      active, accel = ctrl.update(
        v_ego=0.0, engaged=True, sensors_valid=True, red_light_blocking=True,
        lead_present=True, d_rel=8.0, v_lead=6.0, v_rel=6.0,
        mpc_a=1.5, mpc_should_stop=False, e2e_a=0.1, dt=0.05,
      )
      self.assertFalse(active)
      self.assertEqual(accel, 0.0)

    # Once driver taps gas (clearing TLSSC red_light_blocking), assist can engage normally
    active, accel = ctrl.update(
      v_ego=0.0, engaged=True, sensors_valid=True, red_light_blocking=False,
      lead_present=True, d_rel=8.0, v_lead=6.0, v_rel=6.0,
      mpc_a=1.5, mpc_should_stop=False, e2e_a=0.1, dt=0.05,
    )
    self.assertTrue(active)
    self.assertGreaterEqual(accel, 0.75)

  def test_e2e_emergency_brake_and_mpc_stop_abort_immediately(self):
    ctrl = self._make_ctrl(2)
    active, _ = ctrl.update(
      v_ego=0.5, engaged=True, sensors_valid=True, red_light_blocking=False,
      lead_present=True, d_rel=5.0, v_lead=2.0, v_rel=1.5,
      mpc_a=1.0, mpc_should_stop=False, e2e_a=0.1, dt=0.05,
    )
    self.assertTrue(active)

    # Crossing pedestrian triggers E2E hard brake (-0.65 m/s^2) -> instant abort
    active, accel = ctrl.update(
      v_ego=1.0, engaged=True, sensors_valid=True, red_light_blocking=False,
      lead_present=True, d_rel=5.5, v_lead=2.5, v_rel=1.5,
      mpc_a=1.0, mpc_should_stop=False, e2e_a=-0.65, dt=0.05,
    )
    self.assertFalse(active)
    self.assertEqual(accel, 0.0)

    # Re-engage then MPC asks to stop (lead slams brakes) -> instant abort
    active, _ = ctrl.update(
      v_ego=1.0, engaged=True, sensors_valid=True, red_light_blocking=False,
      lead_present=True, d_rel=5.5, v_lead=2.5, v_rel=1.5,
      mpc_a=1.0, mpc_should_stop=False, e2e_a=0.1, dt=0.05,
    )
    self.assertTrue(active)
    active, accel = ctrl.update(
      v_ego=1.5, engaged=True, sensors_valid=True, red_light_blocking=False,
      lead_present=True, d_rel=5.0, v_lead=1.0, v_rel=-0.5,
      mpc_a=-0.8, mpc_should_stop=True, e2e_a=0.1, dt=0.05,
    )
    self.assertFalse(active)
    self.assertEqual(accel, 0.0)

  def test_invalid_sensors_and_speed_exit_and_presets(self):
    ctrl = self._make_ctrl(2)
    active, _ = ctrl.update(
      v_ego=0.5, engaged=True, sensors_valid=False, red_light_blocking=False,
      lead_present=True, d_rel=6.0, v_lead=3.0, v_rel=2.5,
      mpc_a=1.2, mpc_should_stop=False, e2e_a=0.1, dt=0.05,
    )
    self.assertFalse(active)

    # Above v_end (25 kph for level 2) -> exits cleanly
    active, _ = ctrl.update(
      v_ego=26.0 / 3.6, engaged=True, sensors_valid=True, red_light_blocking=False,
      lead_present=True, d_rel=10.0, v_lead=10.0, v_rel=2.8,
      mpc_a=1.2, mpc_should_stop=False, e2e_a=0.1, dt=0.05,
    )
    self.assertFalse(active)

    # Config persistence & presets
    with tempfile.TemporaryDirectory() as td:
      p = os.path.join(td, "cfg.json")
      with (patch.object(cfg_mod, "set_auto_personality_enabled"),
            patch.object(cfg_mod, "set_cutin_assist_enabled"),
            patch.object(cfg_mod, "set_lc_abort_enabled"),
            patch.object(cfg_mod, "set_auto_lc_smooth_enabled"),
            patch.object(cfg_mod, "set_side_avoid_enabled"),
            patch.object(cfg_mod, "set_blinker_pause_lat_enabled"),
            patch.object(cfg_mod, "set_cem_enabled")):
        self.assertEqual(cfg_mod.apply_preset(0, p)["lead_launch_level"], 1)  # 城区丝滑 -> 标准
        self.assertEqual(cfg_mod.apply_preset(1, p)["lead_launch_level"], 0)  # 高速巡航 -> 保守
        self.assertEqual(cfg_mod.apply_preset(2, p)["lead_launch_level"], 2)  # 拥堵防塞 -> 迅捷
        self.assertEqual(cfg_mod.set_level("lead_launch_level", 2, p)["lead_launch_level"], 2)


if __name__ == "__main__":
  unittest.main()
