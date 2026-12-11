import json
import os
import time

CONFIG_PATH = "/data/tesla_custom_config.json"
TLSSC_FLAG_PATH = "/data/tesla_tlssc"
COEXIST_FLAG_PATH = "/data/tesla_coexist"
LC_ABORT_FLAG_PATH = "/data/tesla_lc_abort"
AUTO_PERS_FLAG_PATH = "/data/tesla_auto_personality"
AUTO_LCS_FLAG_PATH = "/data/tesla_auto_lc_smooth"
CUTIN_FLAG_PATH = "/data/tesla_cutin_assist"
TLSSC_ALERT_FLAG_PATH = "/data/tesla_tlssc_alert"
COOP_STEER_FLAG_PATH = "/data/tesla_coop_steer"
SIDE_AVOID_FLAG_PATH = "/data/tesla_side_avoid"
BLINKER_PAUSE_FLAG_PATH = "/data/tesla_blinker_pause_lat"
CEM_FLAG_PATH = "/data/tesla_cem"

LEVEL_LABELS = ["柔和", "标准", "积极"]
LEAD_LAUNCH_LABELS = ["保守", "标准", "迅捷"]
SLA_MODE_LABELS = ["关闭", "原限速", "+5", "+10%"]
COOP_MODE_LABELS = ["关闭", "微调", "标准", "大角", "自由"]
PRESET_LABELS = ["城区丝滑", "高速巡航", "拥堵防塞", "自定义"]
CONTROL_MODE_LABELS = ["全控", "混控"]

# 0=柔和, 1=标准, 2=积极 (tuned from 00000094 manual city driving logs)
LAUNCH_PROFILES = {
  0: {"a_start": 0.35, "a_max": 1.00, "jerk": 1.2},
  1: {"a_start": 0.50, "a_max": 1.35, "jerk": 1.6},
  2: {"a_start": 0.65, "a_max": 1.85, "jerk": 2.1},
}

TLSSC_BRAKE_PROFILES = {
  0: {"max_dist": 155.0, "a_onset": -0.60, "a_min": -1.75, "j_comfort": 0.9, "j_urgent": 1.6},
  1: {"max_dist": 135.0, "a_onset": -0.75, "a_min": -2.40, "j_comfort": 1.2, "j_urgent": 2.2},
  2: {"max_dist": 110.0, "a_onset": -0.90, "a_min": -2.80, "j_comfort": 1.5, "j_urgent": 2.8},
}

LOW_SPEED_FOLLOW_PROFILES = {
  0: {"min_speed": 5.0, "full_speed": 8.0},   # 18 ~ 29 km/h (原厂保守)
  1: {"min_speed": 2.5, "full_speed": 5.5},   # 9 ~ 20 km/h (防加塞平衡)
  2: {"min_speed": 1.4, "full_speed": 4.5},   # 5 ~ 16 km/h (最紧凑跟车)
}

GAS_COAST_PROFILES = {
  0: {"a_min": -0.12, "j_decel": 0.18, "tau": 2.5},  # 超长滑行
  1: {"a_min": -0.20, "j_decel": 0.25, "tau": 2.0},  # 仿原厂 EAP
  2: {"a_min": -0.35, "j_decel": 0.45, "tau": 1.5},  # 回速较快
}

# 0=保守, 1=标准, 2=迅捷 (stop-and-go traffic jam lead pull-away launch assist)
LEAD_LAUNCH_PROFILES = {
  0: {"v_lead_min": 1.6, "v_rel_min": 0.60, "d_rel_min": 5.0, "confirm_s": 0.30,
      "a_start": 0.40, "a_max": 1.00, "jerk": 1.2, "v_end": 16.0 / 3.6},
  1: {"v_lead_min": 1.1, "v_rel_min": 0.40, "d_rel_min": 4.2, "confirm_s": 0.15,
      "a_start": 0.55, "a_max": 1.40, "jerk": 1.7, "v_end": 20.0 / 3.6},
  2: {"v_lead_min": 0.7, "v_rel_min": 0.25, "d_rel_min": 3.6, "confirm_s": 0.05,
      "a_start": 0.75, "a_max": 1.85, "jerk": 2.3, "v_end": 25.0 / 3.6},
}

DEFAULT_CONFIG = {
  "preset_mode": 0,   # 0=城区丝滑 (default tailored to 00000094), 1=高速巡航, 2=拥堵防塞, 3=自定义
  "control_mode": 0,  # 0=全控(默认), 1=混控(100%原厂物理单踏板 + MADS横向OP)
  "launch_level": 2,  # 积极 (0.65->1.85 m/s^2)
  "lead_launch_level": 1,  # 堵车跟车起步: 0=保守, 1=标准, 2=迅捷(防加塞)
  "brake_level": 0,   # 柔和 (-1.75 m/s^2, 155m)
  "follow_level": 1,  # 标准 (9~20 km/h)
  "coast_level": 1,   # 标准 (-0.20 m/s^2)
  "sla_mode": 0,      # 关闭 (manual opt-in)
  "coop_mode": 3,     # 大角 (2.8 m/s^2, ~31.8deg @ 30kph)
}

CONFIG_VALID_RANGES = {
  "preset_mode": (0, 1, 2, 3),
  "control_mode": (0, 1),
  "launch_level": (0, 1, 2),
  "lead_launch_level": (0, 1, 2),
  "brake_level": (0, 1, 2),
  "follow_level": (0, 1, 2),
  "coast_level": (0, 1, 2),
  "sla_mode": (0, 1, 2, 3),
  "coop_mode": (0, 1, 2, 3, 4),
}

PRESET_DEFINITIONS = {
  0: {  # 城区丝滑 (100% matched to 00000094 manual driving)
    "levels": {"launch_level": 2, "lead_launch_level": 1, "brake_level": 0, "follow_level": 1, "coast_level": 1, "coop_mode": 3},
    "flags": {"auto_pers": True, "cutin": True, "lc_abort": True, "auto_lcs": True, "side_avoid": True, "blinker_pause": True, "cem": True},
  },
  1: {  # 高速巡航
    "levels": {"launch_level": 1, "lead_launch_level": 0, "brake_level": 0, "follow_level": 0, "coast_level": 0, "coop_mode": 1},
    "flags": {"auto_pers": True, "cutin": True, "lc_abort": True, "auto_lcs": True, "side_avoid": True, "blinker_pause": True, "cem": True},
  },
  2: {  # 拥堵防塞
    "levels": {"launch_level": 2, "lead_launch_level": 2, "brake_level": 1, "follow_level": 2, "coast_level": 1, "coop_mode": 3},
    "flags": {"auto_pers": True, "cutin": True, "lc_abort": True, "auto_lcs": True, "side_avoid": True, "blinker_pause": True, "cem": True},
  },
}


def _clamp_level(val, default: int = 1, valid: tuple[int, ...] = (0, 1, 2)) -> int:
  try:
    iv = int(val)
    return iv if iv in valid else default
  except (TypeError, ValueError):
    return default


def load_config(path: str = CONFIG_PATH) -> dict[str, int]:
  cfg = dict(DEFAULT_CONFIG)
  try:
    with open(path, "r", encoding="utf-8") as f:
      raw = json.load(f)
    if isinstance(raw, dict):
      for k, default in DEFAULT_CONFIG.items():
        cfg[k] = _clamp_level(raw.get(k, default), default, CONFIG_VALID_RANGES[k])
  except (OSError, ValueError):
    pass
  return cfg


def save_config(cfg: dict[str, int], path: str = CONFIG_PATH) -> None:
  clean = {k: _clamp_level(cfg.get(k, default), default, CONFIG_VALID_RANGES[k]) for k, default in DEFAULT_CONFIG.items()}
  tmp = f"{path}.tmp"
  try:
    with open(tmp, "w", encoding="utf-8") as f:
      json.dump(clean, f, separators=(",", ":"))
    os.replace(tmp, path)
  except OSError:
    pass


def set_level(key: str, level: int, path: str = CONFIG_PATH) -> dict[str, int]:
  cfg = load_config(path)
  if key in DEFAULT_CONFIG:
    cfg[key] = _clamp_level(level, DEFAULT_CONFIG[key], CONFIG_VALID_RANGES[key])
    save_config(cfg, path)
  return cfg


def get_tlssc_enabled(path: str = TLSSC_FLAG_PATH) -> bool:
  try:
    with open(path, "r", encoding="utf-8") as f:
      return f.read().strip().lower() in ("1", "true", "on", "yes")
  except OSError:
    return False


def set_tlssc_enabled(enabled: bool, path: str = TLSSC_FLAG_PATH) -> None:
  tmp = f"{path}.tmp"
  try:
    with open(tmp, "w", encoding="utf-8") as f:
      f.write("1" if enabled else "0")
    os.replace(tmp, path)
  except OSError:
    pass


def get_coexist_enabled(path: str = COEXIST_FLAG_PATH) -> bool:
  return os.path.exists(path)


def set_coexist_enabled(enabled: bool, path: str = COEXIST_FLAG_PATH) -> None:
  try:
    if enabled:
      with open(path, "w", encoding="utf-8") as f:
        f.write("1")
    elif os.path.exists(path):
      os.unlink(path)
  except OSError:
    pass


def get_lc_abort_enabled(path: str = LC_ABORT_FLAG_PATH) -> bool:
  """Mid-lane-change blindspot/side-collision/blinker-off abort (enabled by default)."""
  try:
    with open(path, "r", encoding="utf-8") as f:
      return f.read().strip().lower() in ("1", "true", "on", "yes")
  except OSError:
    return True


def set_lc_abort_enabled(enabled: bool, path: str = LC_ABORT_FLAG_PATH) -> None:
  tmp = f"{path}.tmp"
  try:
    with open(tmp, "w", encoding="utf-8") as f:
      f.write("1" if enabled else "0")
    os.replace(tmp, path)
  except OSError:
    pass


def _get_flag_default_true(path: str) -> bool:
  try:
    with open(path, "r", encoding="utf-8") as f:
      return f.read().strip().lower() in ("1", "true", "on", "yes")
  except OSError:
    return True


def _set_flag(path: str, enabled: bool) -> None:
  tmp = f"{path}.tmp"
  try:
    with open(tmp, "w", encoding="utf-8") as f:
      f.write("1" if enabled else "0")
    os.replace(tmp, path)
  except OSError:
    pass


def get_auto_personality_enabled(path: str = AUTO_PERS_FLAG_PATH) -> bool:
  return _get_flag_default_true(path)


def set_auto_personality_enabled(enabled: bool, path: str = AUTO_PERS_FLAG_PATH) -> None:
  _set_flag(path, enabled)


def get_auto_lc_smooth_enabled(path: str = AUTO_LCS_FLAG_PATH) -> bool:
  return _get_flag_default_true(path)


def set_auto_lc_smooth_enabled(enabled: bool, path: str = AUTO_LCS_FLAG_PATH) -> None:
  _set_flag(path, enabled)


def get_cutin_assist_enabled(path: str = CUTIN_FLAG_PATH) -> bool:
  return _get_flag_default_true(path)


def set_cutin_assist_enabled(enabled: bool, path: str = CUTIN_FLAG_PATH) -> None:
  _set_flag(path, enabled)


def get_tlssc_alert_enabled(path: str = TLSSC_ALERT_FLAG_PATH) -> bool:
  return _get_flag_default_true(path)


def set_tlssc_alert_enabled(enabled: bool, path: str = TLSSC_ALERT_FLAG_PATH) -> None:
  _set_flag(path, enabled)


def get_coop_steer_enabled(path: str = COOP_STEER_FLAG_PATH) -> bool:
  return _get_flag_default_true(path)


def set_coop_steer_enabled(enabled: bool, path: str = COOP_STEER_FLAG_PATH) -> None:
  _set_flag(path, enabled)


def get_side_avoid_enabled(path: str = SIDE_AVOID_FLAG_PATH) -> bool:
  return _get_flag_default_true(path)


def set_side_avoid_enabled(enabled: bool, path: str = SIDE_AVOID_FLAG_PATH) -> None:
  _set_flag(path, enabled)


def get_blinker_pause_lat_enabled(path: str = BLINKER_PAUSE_FLAG_PATH) -> bool:
  return _get_flag_default_true(path)


def set_blinker_pause_lat_enabled(enabled: bool, path: str = BLINKER_PAUSE_FLAG_PATH) -> None:
  _set_flag(path, enabled)


def get_cem_enabled(path: str = CEM_FLAG_PATH) -> bool:
  return _get_flag_default_true(path)


def set_cem_enabled(enabled: bool, path: str = CEM_FLAG_PATH) -> None:
  _set_flag(path, enabled)


def set_control_mode(mode: int, path: str = CONFIG_PATH) -> dict[str, int]:
  """Switch between 0=全控 and 1=混控 (100% native Tesla one-pedal + OP lateral).
  Keep Mads=True in both modes so 全控 <-> 混控 hot-switches in 1s without offroad/reboot."""
  cfg = set_level("control_mode", mode, path)
  try:
    from openpilot.common.params import Params
    p = Params()
    p.put_bool("Mads", True)
    p.put("MadsSteeringMode", 2)  # DISENGAGE lateral on mechanical brake (Scheme A)
    p.put_bool("MadsUnifiedEngagementMode", True)
    p.put("TeslaMadsScreenButton", 2)  # 4-finger screen tap toggles MADS directly
  except Exception:
    pass
  return cfg


def apply_preset(preset_idx: int, path: str = CONFIG_PATH) -> dict[str, int]:
  """Apply a 1-tap driving preset (0=城区丝滑, 1=高速巡航, 2=拥堵防塞, 3=自定义)."""
  cfg = load_config(path)
  preset_idx = _clamp_level(preset_idx, 0, CONFIG_VALID_RANGES["preset_mode"])
  cfg["preset_mode"] = preset_idx
  pdef = PRESET_DEFINITIONS.get(preset_idx)
  if pdef:
    cfg.update(pdef["levels"])
    fl = pdef["flags"]
    set_auto_personality_enabled(fl["auto_pers"])
    set_cutin_assist_enabled(fl["cutin"])
    set_lc_abort_enabled(fl["lc_abort"])
    set_auto_lc_smooth_enabled(fl["auto_lcs"])
    set_side_avoid_enabled(fl["side_avoid"])
    set_blinker_pause_lat_enabled(fl["blinker_pause"])
    set_cem_enabled(fl["cem"])
  save_config(cfg, path)
  return cfg


def tlssc_can_time() -> float:
  # pandad timestamps CAN with nanos_since_boot(), including time spent suspended on Linux.
  return time.clock_gettime(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC))


P4_PEER_SHM_PATH = "/dev/shm/p4_peer.json"
P4_PREHEAT_STATE_PATH = "/dev/shm/p4_preheat_state"


def get_p4_peer(max_age_s: float = 8.0) -> dict | None:
  try:
    with open(P4_PEER_SHM_PATH, "r", encoding="utf-8") as f:
      d = json.load(f)
    if isinstance(d, dict) and d.get("p4_ip") and (time.monotonic() - float(d.get("ts", 0.0))) <= max_age_s:
      return d
  except (OSError, ValueError, TypeError):
    pass
  return None


def get_p4_preheat_enabled() -> bool:
  if get_p4_peer(max_age_s=8.0) is None:
    return False
  try:
    with open(P4_PREHEAT_STATE_PATH, "r", encoding="utf-8") as f:
      return f.read().strip() == "1"
  except OSError:
    return False


def _write_p4_preheat_state(enabled: bool) -> None:
  try:
    with open(P4_PREHEAT_STATE_PATH, "w", encoding="utf-8") as f:
      f.write("1" if enabled else "0")
  except OSError:
    pass


def set_p4_preheat_enabled(enabled: bool) -> None:
  """Toggle P4-CAN battery preheat (0x082) asynchronously over LAN HTTP so C4 UI never blocks.
  If P4 is offline or HTTP fails, resets cached state to False so UI never lies."""
  peer = get_p4_peer(max_age_s=8.0)
  if not peer:
    _write_p4_preheat_state(False)
    return
  p4_ip = str(peer.get("p4_ip", "")).strip()
  if not p4_ip:
    _write_p4_preheat_state(False)
    return
  _write_p4_preheat_state(enabled)

  def _send():
    try:
      import urllib.parse
      import urllib.request
      body = urllib.parse.urlencode({"enabled": "1" if enabled else "0"}).encode("utf-8")
      req = urllib.request.Request(f"http://{p4_ip}/api/preheat/set", data=body, method="POST")
      with urllib.request.urlopen(req, timeout=2.0) as resp:
        if resp.status != 200:
          _write_p4_preheat_state(False)
    except Exception:
      _write_p4_preheat_state(False)

  import threading
  threading.Thread(target=_send, daemon=True).start()


def get_tesla_health_text() -> str:
  """Lightweight core_alive health check for Tesla custom modules + P4-CAN peer."""
  parts = []
  # 1. Config integrity
  try:
    load_config()
    parts.append("配置正常")
  except Exception:
    parts.append("配置异常")
  # 2. TLSSC CAN shm freshness
  if get_tlssc_enabled():
    try:
      with open("/dev/shm/tesla_tlssc.json", "r", encoding="utf-8") as f:
        d = json.load(f)
      source_ts = float(d.get("ts", 0.0))
      age = tlssc_can_time() - source_ts
      parts.append("红绿灯CAN在线" if source_ts > 0.0 and 0.0 <= age < 3.0 else "红绿灯CAN待机")
    except (OSError, ValueError):
      parts.append("红绿灯CAN待机")
  else:
    parts.append("红绿灯已关")
  # 3. P4-CAN UDP peer status
  peer = get_p4_peer()
  if peer:
    fmin = int(peer.get("front_min_cm", -1))
    mode = "单播" if peer.get("udp_mode") == "unicast" else "广播"
    f_txt = f"前{fmin}cm" if 1 <= fmin < 500 else "前无障"
    parts.append(f"P4在线({mode}/{f_txt})")
  else:
    parts.append("P4待机")
  return " · ".join(parts)
