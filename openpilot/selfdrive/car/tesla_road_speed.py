"""Tesla full-control speed cap and feedback-gated stock cruise synchronization."""
import time
from types import SimpleNamespace

from opendbc.sunnypilot.car.tesla.values import TeslaFlagsSP, TeslaSafetyFlagsSP
from openpilot.system.hardware import road_speed_control as road


class RoadSpeed:
  def __init__(self, cp_sp, params):
    from openpilot.cereal import messaging
    from openpilot.common.gps import get_gps_location_service
    self.gps = get_gps_location_service(params)
    self.maps = messaging.SubMaster(["liveMapDataSP", self.gps])
    cfg = road.config()
    self.sync = bool(cfg["enabled"] and cfg["sync"] and cp_sp.flags & TeslaFlagsSP.SPEED_WHEEL)
    if self.sync:
      cp_sp.safetyParam |= TeslaSafetyFlagsSP.SPEED_WHEEL
    self.settings = cfg, {}, time.monotonic_ns()
    self.next_map = self.last_tx = self.next_p4_check = 0
    self.reset()

  def reset(self):
    self.can = road.TeslaCAN()
    self.policy = road.SpeedPolicy()
    self.row = {}
    self.pending = None
    self.sync_fault = False
    self.active = False
    self.cap = 0.

  def refresh(self):
    # Only the params thread touches files. Neither STATUS nor the P4 log is a control input.
    row = self.row
    cfg = road.config()
    if self.settings[0]["enabled"] and not cfg["enabled"] and road.read(road.CONFIG).get("enabled") is not False:
      return  # unreadable config: age out the snapshot without lifting the last cap
    self.settings = cfg, road.read(road.CONFIRM) if row.get("token") else {}, time.monotonic_ns()
    if row and cfg["enabled"]:
      try:
        # Optional status only. Avoid a failed file open every 100 ms on cars without a P4.
        now = time.monotonic_ns()
        p4 = None
        if now >= self.next_p4_check:
          p4 = road.p4_sample(now, row)
          self.next_p4_check = now if p4 else now + 1_000_000_000
        road.write(road.STATUS, dict(row, p4=p4))
      except (OSError, ValueError, TypeError):
        pass

  def update(self, packets, cs, sm, lateral_only):
    now = time.monotonic_ns()
    cfg, confirm, stamp = self.settings
    if not cfg["enabled"]:
      if self.row:
        self.reset()
      return 0.
    if now >= self.next_map:
      self.maps.update(0)
      self.next_map = now + 100_000_000
    cc = sm["carControl"]
    valid = sm.all_checks(["carControl"]) and road.recent(now, sm.logMonoTime["carControl"], .15)
    engaged = valid and cc.enabled and cc.longActive and not lateral_only and not cc.cruiseControl.cancel
    if valid and not engaged and self.policy.last_set is not None:
      self.reset()
    for ts, frames in packets:
      for addr, data, bus in frames:
        if (addr == 646 and bus == 0) or (addr == 923 and bus == 2) or (addr == 962 and bus == 1):
          frame = SimpleNamespace(address=addr, dat=data, src=bus)
          self.can.observe(SimpleNamespace(can=(frame,), logMonoTime=ts, valid=cs.canValid))
    return self.resolve(now, cs, cfg, confirm, engaged, valid and road.recent(now, stamp, .5))

  def resolve(self, now, cs, cfg, confirm, engaged, healthy):
    active = engaged and healthy and cs.canValid and not cs.gasPressed and not cs.brakePressed
    if self.pending:
      sent, before, direction = self.pending
      if self.can.tick_ns >= sent:
        # Physical input takes priority, even while waiting for a synthetic tick.
        self.policy.manual = True
        self.pending = None
      elif not active or not road.recent(now, sent, 1.2):
        self.sync_fault = True
        self.pending = None
      elif self.can.units_ns > sent and 0 < cs.vCruise <= 200 and round(cs.vCruise) != before:
        expected = before + direction
        if (round(cs.vCruise) == expected and self.can.stock_setting == expected
            and abs(cs.cruiseState.speed * 3.6 - expected) < .1):
          self.policy.last_set = expected
        else:
          self.sync_fault = True
        self.pending = None

    # A missing or inconsistent acknowledgement is not a driver override.
    # Keep lower caps and accept new reductions until the next engagement.
    effective = cfg
    if self.sync_fault and cfg["mode"] != 0:
      effective = dict(cfg, mode=1, sync=False)
      if active and 0 < cs.vCruise <= 200 and self.policy.current is not None:
        self.policy.last_set = round(cs.vCruise)
        self.policy.current = min(self.policy.current, self.policy.last_set)
    row = road.sample(self.maps, self.gps, now, self.can, self.policy, effective, live=(cs, healthy, active, confirm))
    self.active = active and row["set_kph"] is not None
    if self.active or cfg["mode"] == 0 or (not engaged and healthy):
      self.cap = float(row["target"] or 0.)
    self.row = dict(row, cfg=cfg, sync_ready=self.sync, sync_fault=self.sync_fault)
    return self.cap

  def ahead_distance(self):
    row = self.row
    if (self.active and row["source"] == "ahead" and row["state"] in ("ahead", "hold")
        and not row["conflict"] and self.cap == row["ahead"] and row["distance"]):
      return float(row["distance"])
    return 0.

  def append_tick(self, sends, cs, cc):
    now = time.monotonic_ns()
    row, can = self.row, self.can
    if not (self.active and self.sync and not self.sync_fault and row["cfg"]["sync"] and self.pending is None and
            row["state"] in ("up", "down", "ahead", "hold") and not row["conflict"] and
            road.recent(now, row["ns"], .05) and now - self.last_tx >= 500_000_000 and
            can.metric and can.template and road.recent(now, can.wheel_ns, .25) and road.recent(now, can.units_ns, .25) and
            cs.cruiseState.enabled and cs.vEgo > 1 and cc.enabled and cc.longActive and not cc.cruiseControl.cancel):
      return
    # Same cycle as an active DAS_control, never during standby, cancel or stock AP ownership.
    if not any(a == 0x2B9 and b == 0 and d[1] >> 4 == 4 for a, d, b in sends):
      return
    current, target = row["set_kph"], row["target"]
    if current == target or current < 30 or not 30 <= target <= 130 or can.stock_setting != current:
      return
    if not abs(cs.cruiseState.speed * 3.6 - current) < .1:
      return
    direction = 1 if target > current else -1
    if direction > 0 and (row["cfg"]["mode"] < 2 or target > row["cfg"]["maximum"] or
                          self.policy.before_raise is None or not cc.actuators.accel >= 0):
      return
    data = bytearray(can.template)
    data[3] |= direction & 63
    sends.append((0x3C2, bytes(data), 1))
    can.template = None
    self.last_tx = now
    self.pending = now, current, direction
