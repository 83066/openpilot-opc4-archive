"""Tesla navigation map speed limit (UI_gpsVehicleSpeed 0x2F8, UI_mppSpeedLimit), relayed from the P4 chassis stream.

DAS_fusedSpeedLimit stayed at 50 km/h for a whole drive across 30/50/60 km/h roads, while UI_mppSpeedLimit
followed each road change. 0x2F8 only exists on the chassis bus the P4 taps, so p4_ch_logger publishes it here.
File format: "<limit_kph> <CLOCK_MONOTONIC ns>". A limit of 0 means the map has no valid limit now.
"""
import os
import time

PATH = "/dev/shm/p4_map_speed_limit"
MAX_AGE_NS = 3_000_000_000  # 0x2F8 arrives at ~1 Hz
MIN_KPH, MAX_KPH = 5.0, 150.0
MPH_TO_KPH = 1.609344


def limit_kph(values: dict) -> float:
  """Physical limit from decoded 0x2F8 values; 0 when missing, SNA or out of range."""
  if values.get("UI_gpsNmeaMIA"):
    return 0.0
  raw = values.get("UI_mppSpeedLimit", 0.0)
  kph = raw if values.get("UI_mapSpeedLimitUnits", 1) == 1 else raw * MPH_TO_KPH
  return round(kph, 1) if MIN_KPH <= kph <= MAX_KPH else 0.0


class Writer:
  def __init__(self, path: str = PATH, period_ns: int = 1_000_000_000):
    self.path, self.period_ns = path, period_ns
    self.last = None

  def update(self, kph: float, now_ns: int | None = None) -> None:
    now_ns = time.monotonic_ns() if now_ns is None else now_ns
    if self.last and self.last[0] == kph and now_ns - self.last[1] < self.period_ns:
      return
    tmp = self.path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
      f.write(f"{kph:g} {now_ns}\n")
    os.replace(tmp, self.path)
    self.last = (kph, now_ns)


class Reader:
  """Cheap to call at 100 Hz: the file is re-read at most every poll_ns."""
  def __init__(self, path: str = PATH, poll_ns: int = 250_000_000):
    self.path, self.poll_ns = path, poll_ns
    self.next_poll = 0
    self.kph, self.stamp = 0.0, 0

  def get(self, now_ns: int | None = None) -> float:
    """Fresh, valid map limit in km/h, or 0."""
    now_ns = time.monotonic_ns() if now_ns is None else now_ns
    if now_ns >= self.next_poll:
      self.next_poll = now_ns + self.poll_ns
      try:
        with open(self.path, encoding="utf-8") as f:
          kph, stamp = f.read().split()
        self.kph, self.stamp = float(kph), int(stamp)
      except (OSError, ValueError):
        self.kph, self.stamp = 0.0, 0
    if not MIN_KPH <= self.kph <= MAX_KPH or not 0 <= now_ns - self.stamp <= MAX_AGE_NS:
      return 0.0
    return self.kph
