import json
import os

CONFIG_PATH = "/data/tesla_custom_config.json"
TLSSC_FLAG_PATH = "/data/tesla_tlssc"
COEXIST_FLAG_PATH = "/data/tesla_coexist"

LEVEL_LABELS = ["柔和", "标准", "积极"]

# 0=柔和, 1=标准 (default), 2=积极
LAUNCH_PROFILES = {
  0: {"a_start": 0.35, "a_max": 1.00, "jerk": 1.2},
  1: {"a_start": 0.50, "a_max": 1.35, "jerk": 1.6},
  2: {"a_start": 0.65, "a_max": 1.65, "jerk": 2.0},
}

TLSSC_BRAKE_PROFILES = {
  0: {"max_dist": 150.0, "a_onset": -0.65, "a_min": -2.0, "j_comfort": 1.0, "j_urgent": 1.8},
  1: {"max_dist": 135.0, "a_onset": -0.75, "a_min": -2.4, "j_comfort": 1.2, "j_urgent": 2.2},
  2: {"max_dist": 110.0, "a_onset": -0.90, "a_min": -2.8, "j_comfort": 1.5, "j_urgent": 2.8},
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

DEFAULT_CONFIG = {
  "launch_level": 1,
  "brake_level": 1,
  "follow_level": 1,
  "coast_level": 1,
}


def _clamp_level(val, default: int = 1) -> int:
  try:
    iv = int(val)
    return iv if iv in (0, 1, 2) else default
  except (TypeError, ValueError):
    return default


def load_config(path: str = CONFIG_PATH) -> dict[str, int]:
  cfg = dict(DEFAULT_CONFIG)
  try:
    with open(path, "r", encoding="utf-8") as f:
      raw = json.load(f)
    if isinstance(raw, dict):
      for k, default in DEFAULT_CONFIG.items():
        cfg[k] = _clamp_level(raw.get(k, default), default)
  except (OSError, ValueError):
    pass
  return cfg


def save_config(cfg: dict[str, int], path: str = CONFIG_PATH) -> None:
  clean = {k: _clamp_level(cfg.get(k, default), default) for k, default in DEFAULT_CONFIG.items()}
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
    cfg[key] = _clamp_level(level, DEFAULT_CONFIG[key])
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
