"""Bounded recovery for the external receiver. A weak fix is not a serial failure,
but a sustained zero-satellite wedge with active serial traffic escalates to a
rate-limited cold reset."""


class Recovery:
  def __init__(self, now):
    self.last_data = self.last_fix = self.last_sat = now
    self.retry_at = self.aid_at = self.cold_at = now
    self.resets = self.aids = self.cold_resets = 0
    self.good_since = None

  def update(self, now, data, fix=None, sats=None):
    if data:
      self.last_data = now
      if self.good_since is None:
        self.good_since = now
      if now - self.good_since >= 60:
        self.resets = 0
    elif now - self.last_data >= 5:
      self.good_since = None
      if now >= self.retry_at:
        self.retry_at = now + (30, 120, 600)[min(self.resets, 2)]
        self.resets += 1
        return "reinit"

    if sats is not None and sats > 0:
      self.last_sat = now
      self.cold_resets = 0

    if fix is True:
      self.last_fix = self.last_sat = now
      self.aids = self.cold_resets = 0
    elif fix is False and now - self.last_data < 1:
      # Sustained zero-satellite wedge: escalate after 240s with bounded backoff (4m -> 10m -> 30m)
      if sats == 0 and now - self.last_sat >= 240 and now - self.last_fix >= 240 and now >= self.cold_at:
        self.cold_at = now + (240, 600, 1800)[min(self.cold_resets, 2)]
        self.cold_resets += 1
        self.aids = 0
        self.aid_at = now + 120
        return "cold_reinit"
      if now - self.last_fix >= 120 and now >= self.aid_at and self.aids < 2:
        self.aid_at = now + 600
        self.aids += 1
        return "assist"
    return None
