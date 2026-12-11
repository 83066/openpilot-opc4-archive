import unittest
from unittest.mock import patch

from openpilot.selfdrive.modeld.helpers import wait_for_chestnut
from openpilot.system.hardware.hardwared import AcceleratorAutoSwitch


class _FakeParams:
  def __init__(self, initial=None):
    self.store = dict(initial or {})

  def get(self, key):
    return self.store.get(key)

  def put(self, key, val):
    self.store[key] = str(val)


class TestGpuJetlinkAutoSwitch(unittest.TestCase):
  def test_chestnut_forces_usb_jetlink_off_but_preserves_ios_wifi(self):
    p = _FakeParams({"JetlinkLink": "1", "JetlinkSpec": '{"ready": true}'})
    sw = AcceleratorAutoSwitch(p)
    # Runtime Chestnut (UT4G 3801:0001)
    sw.update([{"vendorId": 0x3801, "productId": 0x0001}], cable=True, host=False)
    self.assertEqual(p.get("JetlinkLink"), "0")

    # Bootloader/ROM Chestnut (174C:2464) also yields USB Jetlink
    p.put("JetlinkLink", "1")
    sw.update([{"vendorId": 0x174C, "productId": 0x2464}], cable=True, host=False)
    self.assertEqual(p.get("JetlinkLink"), "0")

    # Manual Wi-Fi (3) or iOS (2) mode must NOT be overwritten
    for manual_mode in ("2", "3"):
      p.put("JetlinkLink", manual_mode)
      sw.update([{"vendorId": 0x3801, "productId": 0x0001}], cable=True, host=False)
      self.assertEqual(p.get("JetlinkLink"), manual_mode)

  def test_usb_host_auto_enables_jetlink_and_resets_on_unplug(self):
    p = _FakeParams({"JetlinkLink": "0", "JetlinkSpec": '{"ready": true}'})
    sw = AcceleratorAutoSwitch(p)

    # First host tick (0.5 s) -> debouncing, not yet flipped
    sw.update([], cable=True, host=True)
    self.assertEqual(p.get("JetlinkLink"), "0")

    # Second host tick (1.0 s) -> flips to Jetlink USB (1)
    sw.update([], cable=True, host=True)
    self.assertEqual(p.get("JetlinkLink"), "1")

    # Unplug for 4 ticks (2.0 s) -> resets back to 0 so next Chestnut boot is instant
    for _ in range(3):
      sw.update([], cable=False, host=False)
      self.assertEqual(p.get("JetlinkLink"), "1")
    sw.update([], cable=False, host=False)
    self.assertEqual(p.get("JetlinkLink"), "0")

  def test_wait_for_chestnut_aborts_immediately_on_usb_host(self):
    with patch("openpilot.selfdrive.modeld.helpers.chestnut_present", return_value=False), \
         patch("openpilot.selfdrive.modeld.helpers.usb_host_connected", return_value=True):
      with self.assertRaises(RuntimeError):
        wait_for_chestnut(timeout=10.0)


if __name__ == "__main__":
  unittest.main()
