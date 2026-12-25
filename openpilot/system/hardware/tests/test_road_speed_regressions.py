"""Independent actuator, manual override, preview and configuration regressions."""
from unittest.mock import patch

import pytest

from openpilot.system.hardware import road_speed_control as road
from openpilot.system.hardware.tests import test_road_speed_control as harness


def control():
  t = harness.TestRoadControl()
  t.setUp()
  t.cfg.update(maximum=120, offset=10)
  return t


def test_manual_never_bypasses_reductions():
  t = control()
  t.tick(80, 80)
  for i in range(40):
    cap, _ = t.tick(80, 94, int(i == 0))
    assert cap <= 90
  for i in range(25):
    cap, _ = t.tick(60, 94)
  assert cap == 70
  for limit in (0, 60, 40):
    for i in range(15):
      cap, ticks = t.tick(limit, 95, int(i == 0))
      assert cap <= 70 and 1 not in ticks
  assert cap == 50


def test_lower_manual_setting_survives_new_sign_and_lost_data():
  t = control()
  t.tick(80, 80)
  t.tick(80, 65, 63)
  for limit in (80, 40, 0, 100):
    for _ in range(20):
      cap, ticks = t.tick(limit, 65)
      assert cap <= 65 and 1 not in ticks
    if limit == 40:
      assert cap == 50
  assert t.ctrl.policy.manual


def test_matched_scroll_back_to_ceiling_resumes_only_after_confirmation():
  t = control()
  t.tick(80, 80)
  for i in range(16):
    cap, ticks = t.tick(80, 90, int(i == 0))
    assert not ticks
  assert not t.ctrl.policy.manual
  assert t.tick(100, 90)[1] == []
  for _ in range(10):
    cap, ticks = t.tick(100, 90)
  assert ticks == [1]


@pytest.mark.parametrize("offset", (0, 5, 10))
def test_offset_preview_reaches_planner_and_warning(offset):
  t = control()
  t.cfg.update(offset=offset)
  for i in range(10):
    row = t.ctrl.policy.step(t.now + i*100_000_000, t.cfg, 120, 120, 120/3.6, 120, 60, 150-i*3)
  t.ctrl.active, t.ctrl.row, t.ctrl.cap = True, row, row["target"]
  assert row["target"] == 60 + offset
  assert t.ctrl.ahead_distance() == 123
  assert road.short_notice(row, True, t.cfg, .9)


@pytest.mark.parametrize("accel", [-1., -.3, -.1, float("nan"), float("inf"), -float("inf")])
def test_no_up_on_braking_or_bad_command(accel):
  t = control()
  t.cc.actuators.accel = accel
  for _ in range(20):
    assert not t.tick(80, 50)[1]


def test_display_only_and_old_settings(tmp_path):
  with patch.object(road, "CONFIG", tmp_path/"cfg.json"):
    road.write(road.CONFIG, {"enabled": True, "mode": 0})
    assert not road.config()["sync"]
    road.write(road.CONFIG, {"enabled": True, "mode": 2, "source": 0, "sync": False, "maximum": 80})
    assert road.config() == dict(road.DEFAULTS, enabled=True, mode=2, source=0, sync=False, maximum=80, offset=0)


@pytest.mark.parametrize("next_sign,expected", [(80, 70), (100, 60), (0, 60)])
def test_early_manual_scroll_needs_same_confirmed_sign(next_sign, expected):
  t = control()
  t.tick(80, 60)
  assert t.tick(80, 70, 1)[0] == 60
  for _ in range(15):
    cap, ticks = t.tick(next_sign, 70)
    assert not ticks
  assert cap == expected and t.ctrl.policy.manual


@pytest.mark.parametrize("a", [-.01, float("nan"), float("inf")])
def test_invalid_or_braking_plan_blocks_upward_ticks(a):
  t = control()
  t.sm["longitudinalPlanSP"].aTarget = a
  for _ in range(20):
    assert not t.tick(80, 50)[1]


def test_shortfall_is_diagnostic_only_and_uses_effective_target():
  row = dict(source="ahead", conflict=False, preview_ready=True, ahead=60, target=70,
             effective_limit=70, speed_kph=120., distance=200.)
  assert road.preview_shortfall_m(row) == pytest.approx(29.07, abs=.01)
  for change in (dict(preview_ready=False), dict(conflict=True), dict(target=60), dict(distance=300.), dict(speed_kph=70.)):
    assert road.preview_shortfall_m(row | change) == 0.
