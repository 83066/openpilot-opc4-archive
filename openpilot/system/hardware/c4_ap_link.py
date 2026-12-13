#!/usr/bin/env python3
"""Dedicated c4 <-> P4 hotspot on a second interface (wlan1), independent of wlan0 Wi-Fi.

The c4 Wi-Fi chip runs one radio but supports STA + AP concurrency (iw: managed <= 2, AP <= 2).
wlan0 stays the client used for internet (model downloads, updates). This daemon:
  * creates wlan1 as an AP interface (nl80211, no iw binary on AGNOS),
  * keeps the "Hotspot" profile (weedle-xxxx, 192.168.43.1) bound to wlan1 and always up,
  * keeps wlan0 off 5 GHz: the driver forces the AP onto the STA's channel, and the P4 is 2.4 GHz only.

Only the hotspot carries c4 <-> P4 traffic (tesla_drive_assist drops P4 packets from other subnets).
Run without arguments as the manager process; `--create-iface` is the root-only helper run through sudo.
"""
import os
import socket
import struct
import subprocess
import sys
import time

STA_IFACE = "wlan0"
AP_IFACE = "wlan1"
HOTSPOT_CONN = "Hotspot"
AP_CHANNEL = "11"
LOOP_S = 3.0

# Hotspot profile settings enforced on every loop (only written when they differ)
HOTSPOT_SETTINGS = {
  "connection.interface-name": AP_IFACE,
  "connection.autoconnect": "yes",
  "connection.autoconnect-priority": "100",
  "connection.autoconnect-retries": "0",
  "802-11-wireless.band": "bg",
  "802-11-wireless.channel": AP_CHANNEL,
}


# *** nl80211 interface creation (root) ***

_NETLINK_GENERIC = 16
_GENL_ID_CTRL = 0x10
_CTRL_CMD_GETFAMILY = 3
_CTRL_ATTR_FAMILY_ID = 1
_CTRL_ATTR_FAMILY_NAME = 2
_NLMSG_ERROR = 2
_NLM_F_REQUEST = 0x1
_NLM_F_ACK = 0x4
_NL80211_CMD_NEW_INTERFACE = 7
_NL80211_ATTR_IFINDEX = 3
_NL80211_ATTR_IFNAME = 4
_NL80211_ATTR_IFTYPE = 5
_NL80211_IFTYPE_AP = 3


def _nla(attr_type: int, payload: bytes) -> bytes:
  length = 4 + len(payload)
  return struct.pack("HH", length, attr_type) + payload + b"\0" * ((4 - length % 4) % 4)


def _parse_nlas(data: bytes) -> dict[int, bytes]:
  attrs, off = {}, 0
  while off + 4 <= len(data):
    length, attr_type = struct.unpack_from("HH", data, off)
    if length < 4:
      break
    attrs[attr_type & 0x3FFF] = data[off + 4:off + length]
    off += (length + 3) & ~3
  return attrs


def _genl_request(sock: socket.socket, family: int, cmd: int, attrs: bytes, seq: int) -> bytes:
  body = struct.pack("BBH", cmd, 1, 0) + attrs
  sock.send(struct.pack("IHHII", 16 + len(body), family, _NLM_F_REQUEST | _NLM_F_ACK, seq, 0) + body)
  reply = b""
  while True:
    data = sock.recv(65536)
    off = 0
    while off + 16 <= len(data):
      msg_len, msg_type, _, msg_seq, _ = struct.unpack_from("IHHII", data, off)
      if msg_len < 16:
        raise OSError("bad netlink message")
      if msg_seq == seq:
        if msg_type == _NLMSG_ERROR:
          err = struct.unpack_from("i", data, off + 16)[0]
          if err != 0:
            raise OSError(-err, os.strerror(-err))
          return reply
        reply = data[off + 16:off + msg_len]
      off += (msg_len + 3) & ~3


def create_ap_iface(sta: str = STA_IFACE, ap: str = AP_IFACE) -> None:
  if os.path.exists(f"/sys/class/net/{ap}"):
    return
  ifindex = socket.if_nametoindex(sta)
  with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, _NETLINK_GENERIC) as sock:
    sock.bind((0, 0))
    sock.settimeout(3.0)
    reply = _genl_request(sock, _GENL_ID_CTRL, _CTRL_CMD_GETFAMILY,
                          _nla(_CTRL_ATTR_FAMILY_NAME, b"nl80211\0"), 1)
    family = struct.unpack("H", _parse_nlas(reply[4:])[_CTRL_ATTR_FAMILY_ID][:2])[0]
    attrs = (_nla(_NL80211_ATTR_IFINDEX, struct.pack("I", ifindex)) +
             _nla(_NL80211_ATTR_IFNAME, ap.encode() + b"\0") +
             _nla(_NL80211_ATTR_IFTYPE, struct.pack("I", _NL80211_IFTYPE_AP)))
    _genl_request(sock, family, _NL80211_CMD_NEW_INTERFACE, attrs, 2)


# *** manager process ***

def _run(args: list[str], timeout: float = 20.0) -> tuple[int, str]:
  try:
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")
  except (OSError, subprocess.TimeoutExpired) as e:
    return -1, str(e)


def _nmcli(*args: str) -> tuple[int, str]:
  return _run(["sudo", "-n", "nmcli", *args])


def _active_on(iface: str) -> str:
  rc, out = _run(["nmcli", "-t", "-f", "GENERAL.CONNECTION", "dev", "show", iface], timeout=10.0)
  if rc != 0:
    return ""
  return out.strip().split(":", 1)[-1].strip() if out.strip() else ""


def sta_freq_mhz() -> int:
  rc, out = _run(["nmcli", "-t", "-f", "IN-USE,FREQ", "dev", "wifi", "list", "ifname", STA_IFACE, "--rescan", "no"], timeout=10.0)
  if rc != 0:
    return 0
  for line in out.splitlines():
    if line.startswith("*:"):
      try:
        return int(line.split(":", 1)[1].split()[0])
      except (ValueError, IndexError):
        return 0
  return 0


def ensure_hotspot_profile(log) -> bool:
  fields = ",".join(HOTSPOT_SETTINGS)
  rc, out = _run(["nmcli", "-g", fields, "con", "show", HOTSPOT_CONN], timeout=10.0)
  if rc != 0:
    return False  # wifi_manager creates the profile on first boot
  current = out.splitlines()
  changes: list[str] = []
  for i, (key, want) in enumerate(HOTSPOT_SETTINGS.items()):
    if i >= len(current) or current[i].strip() != want:
      changes += [key, want]
  if changes:
    rc, out = _nmcli("con", "modify", HOTSPOT_CONN, *changes)
    log(f"c4_ap_link: hotspot profile -> {AP_IFACE} ch{AP_CHANNEL} rc={rc} {out.strip()}")
  return True


def keep_sta_off_5ghz(log) -> None:
  freq = sta_freq_mhz()
  if freq < 4900:
    return
  conn = _active_on(STA_IFACE)
  if not conn:
    return
  # 5 GHz STA would drag the hotspot to 5 GHz (single radio, same channel) and drop the 2.4 GHz-only P4
  _nmcli("con", "modify", conn, "connection.autoconnect", "no")
  rc, out = _nmcli("con", "down", conn)
  log(f"c4_ap_link: {STA_IFACE} on {freq} MHz ({conn}) blocked to keep the P4 hotspot on 2.4 GHz rc={rc} {out.strip()}")


def step(log) -> None:
  if not os.path.exists(f"/sys/class/net/{AP_IFACE}"):
    rc, out = _run(["sudo", "-n", sys.executable, os.path.abspath(__file__), "--create-iface"])
    log(f"c4_ap_link: create {AP_IFACE} rc={rc} {out.strip()}")
    if rc != 0:
      return
    time.sleep(1.0)
  if not ensure_hotspot_profile(log):
    return
  keep_sta_off_5ghz(log)
  if _active_on(AP_IFACE) != HOTSPOT_CONN:
    rc, out = _nmcli("con", "up", HOTSPOT_CONN, "ifname", AP_IFACE)
    log(f"c4_ap_link: hotspot up on {AP_IFACE} rc={rc} {out.strip()}")


def main() -> None:
  if len(sys.argv) > 1 and sys.argv[1] == "--create-iface":
    create_ap_iface()
    return

  from openpilot.common.swaglog import cloudlog
  log = cloudlog.warning
  while True:
    try:
      step(log)
    except Exception:
      cloudlog.exception("c4_ap_link: step failed")
    time.sleep(LOOP_S)


if __name__ == "__main__":
  main()
