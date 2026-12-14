import os
import tempfile
import unittest

from opendbc.sunnypilot.car.tesla import map_speed_limit as msl
from openpilot.system.hardware.p4_ch import GPS_MOTION_ADDRESS, decode
from openpilot.system.hardware.p4_ch_logger import publish_map_limit

S = 1_000_000_000


class TestMapLimit(unittest.TestCase):
  def test_decode_drive_frames(self):
    # 0x2F8 frames from the 2026-12-14 drive, one per road segment
    for hexdata, kph in (("07a42a0000de0a1f", 50), ("0694026206de061f", 30), ("05e1368923de0c1f", 60)):
      values = decode(GPS_MOTION_ADDRESS, bytes.fromhex(hexdata)).values
      self.assertEqual(msl.limit_kph(values), kph)

  def test_invalid(self):
    for values in ({"UI_mppSpeedLimit": 0}, {"UI_mppSpeedLimit": 155}, {"UI_mppSpeedLimit": 50, "UI_gpsNmeaMIA": 1}, {}):
      self.assertEqual(msl.limit_kph(values), 0)
    self.assertAlmostEqual(msl.limit_kph({"UI_mppSpeedLimit": 45, "UI_mapSpeedLimitUnits": 0}), 72.4)

  def test_writer_reader(self):
    with tempfile.TemporaryDirectory() as d:
      path = os.path.join(d, "lim")
      w, r = msl.Writer(path), msl.Reader(path, poll_ns=0)
      self.assertEqual(r.get(10*S), 0)  # no file: fall back
      w.update(60, 10*S)
      self.assertEqual(r.get(11*S), 60)
      self.assertEqual(r.get(13*S + 1), 0)  # stale after 3 s
      w.update(0, 14*S)  # map says no limit: fall back at once
      self.assertEqual(r.get(14*S), 0)
      w.update(30, 15*S)
      self.assertEqual(r.get(15*S), 30)
      with open(path, "w") as f:
        f.write("garbage")
      self.assertEqual(r.get(15*S), 0)

  def test_reader_polls_lazily(self):
    with tempfile.TemporaryDirectory() as d:
      path = os.path.join(d, "lim")
      w, r = msl.Writer(path), msl.Reader(path, poll_ns=S)
      w.update(50, 0)
      self.assertEqual(r.get(0), 50)
      w.update(60, S//2)
      self.assertEqual(r.get(S//2), 50)  # cached until the next poll
      self.assertEqual(r.get(S), 60)

  def test_writer_throttles(self):
    with tempfile.TemporaryDirectory() as d:
      path = os.path.join(d, "lim")
      w = msl.Writer(path)
      w.update(50, 0)
      os.remove(path)
      w.update(50, S//2)  # same value within 1 s: no write
      self.assertFalse(os.path.exists(path))
      w.update(60, S//2)  # change: written at once
      self.assertTrue(os.path.exists(path))

  def test_logger_publishes(self):
    with tempfile.TemporaryDirectory() as d:
      path = os.path.join(d, "lim")
      w = msl.Writer(path)
      publish_map_limit(w, [{"id": "0x238", "values": {}}, {"id": "0x2f8", "error": "stale"},
                            {"id": "0x2f8", "values": {"UI_mppSpeedLimit": 60, "UI_mapSpeedLimitUnits": 1}}])
      self.assertEqual(msl.Reader(path).get(w.last[1]), 60)
