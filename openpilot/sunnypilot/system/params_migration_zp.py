"""
Copyright (c) 2026-, Zeph Leggett.

This file is part of zoompilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

zoompilot's boot hook beside sunnypilot's run_migration: one-time param migrations and the
offroad car-default seeds. Each migration keys on a marker param without a default:
manager_init writes every declared default to disk, so a changed default never reaches a device
that has booted before.
"""
from pathlib import Path

from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.car.mazda_torque_seed import seed_car_defaults_offroad
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.common import Policy
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.source_auto import AUTO

E2E_ASSISTS_MIGRATED = "ExperimentalAssistsDefaultOn"
E2E_ASSISTS = ("ExperimentalModeSetSpeed",)
OLD_LANE_CENTER_READOUT = "BlendfulReadout"
ROAD_SPEED_UNIFIED_MARKER = Path("/data/opc4_speed_limit_unified_v1")


def _migrate_e2e_assists_on(params: Params) -> None:
  # Set Speed Assist became default on 2026-10-26; turn it on once for every install, after which
  # the driver's choice stands. (Lead Follow Assist was folded into it 2026-10-27.)
  if params.get_bool(E2E_ASSISTS_MIGRATED):
    return
  try:
    for key in E2E_ASSISTS:
      params.put_bool(key, True, block=True)
    params.put_bool(E2E_ASSISTS_MIGRATED, True, block=True)
    cloudlog.info(f"params_migration_zp: turned on {', '.join(E2E_ASSISTS)}")
  except Exception:
    cloudlog.exception("params_migration_zp: e2e assists migration failed, retrying next boot")


def _migrate_lane_center_ui(params: Params) -> None:
  # LaneCenterUI was an off/gauge/debug int 2026-11-08 and became the 3X gauge's bool 2026-11-11, when
  # the debug overlay went: a stored debug (2), which a bool read takes as off, becomes on. The comma
  # 4's older BlendfulReadout, no longer a declared key and now read by nothing, is only removed. No
  # marker: a restored backup can still carry either.
  try:
    Path(params.get_param_path(OLD_LANE_CENTER_READOUT)).unlink(missing_ok=True)
    path = Path(params.get_param_path("LaneCenterUI"))
    if path.is_file() and path.read_bytes().strip() == b"2":
      params.put_bool("LaneCenterUI", True, block=True)
      cloudlog.info("params_migration_zp: LaneCenterUI debug folded into the gauge")
  except Exception:
    cloudlog.exception("params_migration_zp: LaneCenterUI migration failed, retrying next boot")


def _fold_speed_limit_sources(params: Params) -> None:
  # Car-first, map-first and combined became one Auto source 2026-11-05. No marker: the settings
  # can no longer write 3 or 4, but a restored backup can.
  try:
    if params.get("SpeedLimitPolicy", return_default=True) in (Policy.map_data_priority, Policy.combined):
      params.put("SpeedLimitPolicy", int(AUTO), block=True)
      cloudlog.info("params_migration_zp: SpeedLimitPolicy folded into Auto")
  except Exception:
    cloudlog.exception("params_migration_zp: SpeedLimitPolicy fold failed, retrying next boot")


def _migrate_tesla_road_speed_once(params: Params, marker_path: Path = ROAD_SPEED_UNIFIED_MARKER) -> bool:
  """One-time migration to unified Tesla CAN road-speed auto-sync (Scheme A + Mode 1).
  Turns off duplicate legacy limiters and enables Tesla road-speed auto-raise once;
  writes a marker so subsequent boots and future updates never overwrite user choices."""
  if marker_path.exists():
    return False
  try:
    from openpilot.selfdrive.controls.lib import tesla_custom_config as tcfg
    from openpilot.system.hardware import road_speed_control as road

    if params is not None and params.get("SpeedLimitMode", return_default=True) == 2:
      params.put("SpeedLimitMode", 1, block=True)
    if tcfg.load_config().get("sla_mode", 0) != 0:
      tcfg.set_level("sla_mode", 0)

    existing = road.config()
    unified = {
      **existing,
      "enabled": True,
      "sync": True,
      "mode": 2,
      "source": 3,
      "offset": existing.get("offset", 0),
      "maximum": max(120, existing.get("maximum", 120)) if existing.get("maximum", 120) in range(30, 131, 5) else 120,
      "manual": True,
      "protect": True,
    }
    road.write(road.CONFIG, unified)
    tmp = marker_path.with_suffix(".tmp")
    tmp.write_text("1\n", encoding="utf-8")
    tmp.replace(marker_path)
    cloudlog.info("params_migration_zp: migrated to unified Tesla road-speed auto-sync")
    return True
  except Exception:
    cloudlog.exception("params_migration_zp: tesla road-speed migration skipped/failed, retrying next boot")
    return False


def run_migration_zp(params: Params) -> None:
  _migrate_e2e_assists_on(params)
  _migrate_lane_center_ui(params)
  _fold_speed_limit_sources(params)
  _migrate_tesla_road_speed_once(params)
  seed_car_defaults_offroad(params)
