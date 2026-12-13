#!/usr/bin/env python3
"""c4 SIM SMS receiver & Bark forwarder for Quectel EG916Q-GL (AGNOS 20.6 / opc4).

- Safely shares /dev/modem_at0 with /usr/comma/modem.py via /dev/shm/modem.lock (fcntl.flock).
- Never touches /dev/modem_at1 (pppd 4G data link).
- Full 3GPP TS 23.040 PDU decoder: GSM-7 (incl. ext), 8-bit, UCS2/UTF-16BE (Chinese),
  alphanumeric sender IDs, SCTS timestamp, and multi-part concatenated (UDH 0x00 / 0x08) SMS.
- Deletes SIM slots only after Bark HTTP 2xx confirms delivery; persists dedup hashes.
- Keeps private Bark endpoint strictly outside Git repos (/data/c4_sms_forwarder.py).
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import select
import sys
import termios
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

AT_PORT = "/dev/modem_at0"
AT_LOCK = "/dev/shm/modem.lock"
CONFIG_PATH = "/data/c4_sms_config.json"
STATE_PATH = "/data/c4_sms_state.json"
RECENT_PATH = "/dev/shm/c4_sms_recent.json"

DEFAULT_BARK_URL = ""  # Configure in /data/c4_sms_config.json: {"bark_url": "http(s)://<host>/<key>/", "group": "UFI-TOOLS_SMS"}
DEFAULT_GROUP = "UFI-TOOLS_SMS"
DEFAULT_POLL_S = 20.0
MULTIPART_TIMEOUT_S = 15.0
MAX_DEDUP_HASHES = 200

logging.basicConfig(
  level=logging.INFO,
  format="%(asctime)s %(levelname)s sms: %(message)s",
  datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("c4_sms")

# 3GPP TS 23.038 GSM 7-bit default alphabet
GSM7_BASIC = (
  "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
  "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM7_EXT = {
  0x0A: "\f", 0x14: "^", 0x28: "{", 0x29: "}", 0x2F: "\\",
  0x3C: "[", 0x3D: "~", 0x3E: "]", 0x40: "|", 0x65: "€",
}


@dataclass
class DecodedSms:
  index: int
  sender: str
  timestamp: str
  text: str
  concat_ref: int | None = None
  concat_total: int = 1
  concat_seq: int = 1


def _swap_semi_octets(data: bytes) -> str:
  out = []
  for b in data:
    lo = b & 0x0F
    hi = (b >> 4) & 0x0F
    out.append(f"{lo:X}")
    if hi != 0x0F:
      out.append(f"{hi:X}")
  return "".join(out)


def _decode_gsm7(data: bytes, septet_count: int, bit_offset: int = 0) -> str:
  # Unpack 7-bit septets starting at bit_offset
  total_bits = len(data) * 8
  septets: list[int] = []
  bit_pos = bit_offset
  while len(septets) < septet_count and (bit_pos + 7) <= total_bits:
    byte_idx = bit_pos // 8
    inner_bit = bit_pos % 8
    val = data[byte_idx] >> inner_bit
    if inner_bit > 1 and (byte_idx + 1) < len(data):
      val |= data[byte_idx + 1] << (8 - inner_bit)
    septets.append(val & 0x7F)
    bit_pos += 7

  out: list[str] = []
  i = 0
  while i < len(septets):
    c = septets[i]
    if c == 0x1B and (i + 1) < len(septets):
      out.append(GSM7_EXT.get(septets[i + 1], ""))
      i += 2
    else:
      out.append(GSM7_BASIC[c] if c < len(GSM7_BASIC) else "?")
      i += 1
  return "".join(out)


def _decode_scts(raw7: bytes) -> str:
  if len(raw7) < 7:
    return time.strftime("%Y-%m-%d %H:%M:%S")
  pairs = []
  for b in raw7[:6]:
    lo = b & 0x0F
    hi = (b >> 4) & 0x0F
    pairs.append(lo * 10 + hi)
  yy, mm, dd, hh, mi, ss = pairs
  year = 2000 + yy if yy < 80 else 1900 + yy
  return f"{year:04d}-{mm:02d}-{dd:02d} {hh:02d}:{mi:02d}:{ss:02d}"


def decode_pdu(pdu_hex: str, index: int = 0) -> DecodedSms:
  raw = bytes.fromhex(pdu_hex.strip())
  pos = 0
  if pos >= len(raw):
    raise ValueError("Empty PDU")

  # 1. SMSC info length (skip)
  smsc_len = raw[pos]
  pos += 1 + smsc_len
  if pos >= len(raw):
    raise ValueError("Truncated PDU after SMSC")

  # 2. First octet of SMS-DELIVER
  pdu_type = raw[pos]
  pos += 1
  mti = pdu_type & 0x03
  if mti != 0x00:
    raise ValueError(f"Not SMS-DELIVER (MTI={mti})")
  udhi = bool(pdu_type & 0x40)

  # 3. Originating Address (OA)
  oa_len = raw[pos]  # number of semi-octets (digits/nibbles)
  pos += 1
  oa_toa = raw[pos]
  pos += 1
  oa_bytes_len = (oa_len + 1) // 2
  oa_raw = raw[pos:pos + oa_bytes_len]
  pos += oa_bytes_len

  ton = (oa_toa >> 4) & 0x07
  if ton == 0x05:  # Alphanumeric sender ID (GSM-7 packed)
    septets = (oa_len * 4) // 7
    sender = _decode_gsm7(oa_raw, septets).rstrip("\x00")
  else:
    digits = _swap_semi_octets(oa_raw)[:oa_len]
    sender = ("+" + digits) if ton == 0x01 else digits

  # 4. PID & DCS & SCTS
  if pos + 9 > len(raw):
    raise ValueError("Truncated PDU before UDL")
  _pid = raw[pos]
  dcs = raw[pos + 1]
  scts = _decode_scts(raw[pos + 2:pos + 9])
  pos += 9

  # 5. User Data Length (UDL) + User Data (UD)
  udl = raw[pos]
  pos += 1
  ud = raw[pos:]

  # Determine alphabet from DCS (3GPP TS 23.038)
  if (dcs & 0xC0) == 0x00:
    alphabet = (dcs >> 2) & 0x03  # 0=GSM7, 1=8-bit, 2=UCS2
  elif (dcs & 0xF0) == 0xF0:
    alphabet = 1 if (dcs & 0x04) else 0
  elif (dcs & 0xF0) == 0xE0:
    alphabet = 2  # UCS2 message waiting
  else:
    alphabet = 0

  concat_ref: int | None = None
  concat_total = 1
  concat_seq = 1
  udh_total_bytes = 0

  if udhi and len(ud) > 0:
    udhl = ud[0]
    udh_total_bytes = 1 + udhl
    u = 1
    while u + 2 <= min(udh_total_bytes, len(ud)):
      iei = ud[u]
      ielen = ud[u + 1]
      ied = ud[u + 2:u + 2 + ielen]
      if iei == 0x00 and len(ied) == 3:
        concat_ref, concat_total, concat_seq = ied[0], max(1, ied[1]), max(1, ied[2])
      elif iei == 0x08 and len(ied) == 4:
        concat_ref = (ied[0] << 8) | ied[1]
        concat_total, concat_seq = max(1, ied[2]), max(1, ied[3])
      u += 2 + ielen

  if alphabet == 2:  # UCS2 (UTF-16BE)
    payload = ud[udh_total_bytes:udl] if udl <= len(ud) else ud[udh_total_bytes:]
    if len(payload) % 2 == 1:
      payload = payload[:-1]
    text = payload.decode("utf-16-be", errors="replace")
  elif alphabet == 1:  # 8-bit
    payload = ud[udh_total_bytes:udl] if udl <= len(ud) else ud[udh_total_bytes:]
    text = payload.decode("utf-8", errors="replace")
  else:  # GSM 7-bit
    if udhi and udh_total_bytes > 0:
      udh_bits = udh_total_bytes * 8
      fill_bits = (7 - (udh_bits % 7)) % 7
      udh_septets = (udh_bits + fill_bits) // 7
      msg_septets = max(0, udl - udh_septets)
      text = _decode_gsm7(ud, msg_septets, bit_offset=udh_bits + fill_bits)
    else:
      text = _decode_gsm7(ud, udl, bit_offset=0)

  return DecodedSms(
    index=index,
    sender=sender or "未知号码",
    timestamp=scts,
    text=text,
    concat_ref=concat_ref,
    concat_total=concat_total,
    concat_seq=concat_seq,
  )


def load_config() -> dict[str, Any]:
  cfg: dict[str, Any] = {
    "bark_url": DEFAULT_BARK_URL,
    "group": DEFAULT_GROUP,
    "poll_s": DEFAULT_POLL_S,
  }
  try:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
      user_cfg = json.load(f)
    if isinstance(user_cfg, dict):
      cfg.update({k: v for k, v in user_cfg.items() if v is not None})
  except (OSError, ValueError):
    pass
  return cfg


def build_bark_payload(sender: str, body: str, recv_time: str, group: str = DEFAULT_GROUP) -> dict[str, Any]:
  return {
    "body": f"【发送号码】{sender}\n【短信内容】{body}\n【接收时间】{recv_time}",
    "title": f"📩 收到短信：{sender}",
    "group": group,
    "copy": body,
    "isArchive": 1,
  }


def push_to_bark(url: str, sender: str, body: str, recv_time: str, group: str = DEFAULT_GROUP, timeout_s: float = 10.0) -> bool:
  if not url:
    log.warning("Bark URL not configured in %s", CONFIG_PATH)
    return False
  payload = build_bark_payload(sender, body, recv_time, group=group)
  raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
  req = urllib.request.Request(
    url,
    data=raw,
    headers={"Content-Type": "application/json; charset=utf-8"},
    method="POST",
  )
  try:
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
      code = getattr(resp, "status", 200)
      resp_text = resp.read(256).decode("utf-8", errors="ignore")
      if 200 <= code < 300:
        log.info("Bark push OK (%s): from=%s len=%d resp=%s", code, sender, len(body), resp_text.strip())
        return True
      log.warning("Bark push HTTP %s: %s", code, resp_text.strip())
      return False
  except (urllib.error.URLError, OSError, TimeoutError) as e:
    log.warning("Bark push failed: %s", e)
    return False


@contextlib.contextmanager
def _modem_at_session(port: str = AT_PORT, lock_path: str = AT_LOCK):
  lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o666)
  try:
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
      attrs = termios.tcgetattr(fd)
      attrs[0] = 0
      attrs[1] = 0
      attrs[2] = termios.CLOCAL | termios.CREAD | termios.CS8
      attrs[3] = 0
      attrs[4] = attrs[5] = termios.B115200
      attrs[6][termios.VMIN] = 0
      attrs[6][termios.VTIME] = 0
      termios.tcsetattr(fd, termios.TCSANOW, attrs)
      termios.tcflush(fd, termios.TCIOFLUSH)
      yield fd
    finally:
      os.close(fd)
  finally:
    fcntl.flock(lock_fd, fcntl.LOCK_UN)
    os.close(lock_fd)


def _at_cmd(fd: int, cmd: str, timeout_s: float = 2.0) -> list[str]:
  os.write(fd, (cmd + "\r").encode("ascii"))
  buf = bytearray()
  lines: list[str] = []
  deadline = time.monotonic() + timeout_s
  while time.monotonic() < deadline:
    remaining = max(0.02, deadline - time.monotonic())
    r, _, _ = select.select([fd], [], [], remaining)
    if not r:
      continue
    chunk = os.read(fd, 4096)
    if not chunk:
      continue
    buf.extend(chunk)
    while b"\n" in buf:
      raw_line, _, rest = buf.partition(b"\n")
      buf = bytearray(rest)
      line = raw_line.decode("ascii", errors="ignore").strip()
      if not line or line == cmd:
        continue
      lines.append(line)
      if line == "OK" or line == "ERROR" or line.startswith("+CMS ERROR") or line.startswith("+CME ERROR"):
        return lines
  return lines


def read_all_pdu_from_modem() -> list[DecodedSms]:
  with _modem_at_session() as fd:
    _at_cmd(fd, "AT", 1.0)
    _at_cmd(fd, "AT+CMGF=0", 1.5)
    lines = _at_cmd(fd, "AT+CMGL=4", 4.0)

  results: list[DecodedSms] = []
  i = 0
  while i < len(lines):
    m = re.match(r"^\+CMGL:\s*(\d+)\s*,\s*(\d+)\s*,", lines[i])
    if m and (i + 1) < len(lines):
      idx = int(m.group(1))
      pdu_hex = lines[i + 1].strip()
      i += 2
      if re.fullmatch(r"[0-9A-Fa-f]+", pdu_hex):
        try:
          results.append(decode_pdu(pdu_hex, index=idx))
        except Exception as e:
          log.warning("Failed to decode PDU idx=%d: %s", idx, e)
      continue
    i += 1
  return results


def delete_sms_indices(indices: list[int]) -> None:
  if not indices:
    return
  with _modem_at_session() as fd:
    _at_cmd(fd, "AT+CMGF=0", 1.5)
    for idx in sorted(set(indices)):
      _at_cmd(fd, f"AT+CMGD={idx}", 2.0)


class SmsForwarder:
  def __init__(self, cfg: dict[str, Any]):
    self.cfg = cfg
    self.seen_hashes: list[str] = self._load_seen()
    self.multipart_first_seen: dict[tuple[str, int, int], float] = {}

  def _load_seen(self) -> list[str]:
    try:
      with open(STATE_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
      if isinstance(data, list):
        return [str(x) for x in data[-MAX_DEDUP_HASHES:]]
    except (OSError, ValueError):
      pass
    return []

  def _save_seen(self) -> None:
    try:
      tmp = STATE_PATH + ".tmp"
      with open(tmp, "w", encoding="utf-8") as f:
        json.dump(self.seen_hashes[-MAX_DEDUP_HASHES:], f)
      os.replace(tmp, STATE_PATH)
    except OSError:
      pass

  def _record_recent(self, sender: str, body: str, recv_time: str) -> None:
    recent: list[dict[str, str]] = []
    try:
      with open(RECENT_PATH, "r", encoding="utf-8") as f:
        old = json.load(f)
      if isinstance(old, list):
        recent = old
    except (OSError, ValueError):
      pass
    recent.insert(0, {"from": sender, "body": body, "time": recv_time})
    try:
      tmp = RECENT_PATH + ".tmp"
      with open(tmp, "w", encoding="utf-8") as f:
        json.dump(recent[:10], f, ensure_ascii=False)
      os.replace(tmp, RECENT_PATH)
    except OSError:
      pass

  @staticmethod
  def _msg_hash(sender: str, recv_time: str, body: str) -> str:
    return hashlib.sha1(f"{sender}|{recv_time}|{body}".encode("utf-8")).hexdigest()[:16]

  def assemble_ready_messages(self, items: list[DecodedSms], now: float | None = None) -> list[tuple[list[int], str, str, str]]:
    """Group multi-part SMS; return list of (sim_indices, sender, body, timestamp) ready to push."""
    now = time.monotonic() if now is None else now
    ready: list[tuple[list[int], str, str, str]] = []
    groups: dict[tuple[str, int, int], list[DecodedSms]] = {}

    for sms in items:
      if sms.concat_ref is not None and sms.concat_total > 1:
        key = (sms.sender, sms.concat_ref, sms.concat_total)
        groups.setdefault(key, []).append(sms)
      else:
        ready.append(([sms.index], sms.sender, sms.text, sms.timestamp))

    active_keys = set(groups.keys())
    for k in list(self.multipart_first_seen.keys()):
      if k not in active_keys:
        self.multipart_first_seen.pop(k, None)

    for key, parts in groups.items():
      first_ts = self.multipart_first_seen.setdefault(key, now)
      by_seq: dict[int, DecodedSms] = {}
      all_indices: list[int] = []
      for p in parts:
        all_indices.append(p.index)
        by_seq[p.concat_seq] = p
      total = key[2]
      complete = len(by_seq) >= total
      timed_out = (now - first_ts) >= MULTIPART_TIMEOUT_S
      if complete or timed_out:
        ordered = [by_seq[s] for s in sorted(by_seq.keys())]
        merged_body = "".join(p.text for p in ordered)
        ready.append((all_indices, ordered[0].sender, merged_body, ordered[0].timestamp))
        self.multipart_first_seen.pop(key, None)

    return ready

  def poll_once(self) -> int:
    if not os.path.exists(AT_PORT):
      return 0
    try:
      items = read_all_pdu_from_modem()
    except Exception as e:
      log.warning("Modem SMS read failed: %s", e)
      return 0

    if not items:
      return 0

    ready = self.assemble_ready_messages(items)
    forwarded = 0
    to_delete: list[int] = []
    for indices, sender, body, recv_time in ready:
      h = self._msg_hash(sender, recv_time, body)
      if h in self.seen_hashes:
        to_delete.extend(indices)
        continue
      ok = push_to_bark(self.cfg["bark_url"], sender, body, recv_time, group=self.cfg["group"])
      if ok:
        self.seen_hashes.append(h)
        self._save_seen()
        self._record_recent(sender, body, recv_time)
        to_delete.extend(indices)
        forwarded += 1

    if to_delete:
      try:
        delete_sms_indices(to_delete)
      except Exception as e:
        log.warning("Delete SIM slots %s failed: %s", to_delete, e)
    return forwarded


def run_self_test() -> None:
  # 1. UCS2 Chinese SMS test ("验证码：123456" from +8610010)
  smsc = "00"
  pdu_type = "04"  # SMS-DELIVER, no UDHI
  oa = "0791680110F0"  # 7 digits, international (0x91) -> +8610010
  pid = "00"
  dcs = "08"  # UCS2
  scts = "62214100233323"  # 2026-12-14 00:32:33
  text_bytes = "验证码：123456".encode("utf-16-be")
  udl = f"{len(text_bytes):02X}"
  pdu_ucs2 = smsc + pdu_type + oa + pid + dcs + scts + udl + text_bytes.hex().upper()
  sms1 = decode_pdu(pdu_ucs2, index=3)
  assert sms1.sender == "+8610010", sms1.sender
  assert sms1.text == "验证码：123456", sms1.text
  assert sms1.timestamp == "2026-12-14 00:32:33", sms1.timestamp

  # 2. Multi-part UCS2 UDH concatenation test (2 parts)
  udh1 = bytes([0x05, 0x00, 0x03, 0x2A, 0x02, 0x01])
  udh2 = bytes([0x05, 0x00, 0x03, 0x2A, 0x02, 0x02])
  p1 = udh1 + "【中国联通】尊敬的用户，".encode("utf-16-be")
  p2 = udh2 + "本月流量剩余 28.5GB。".encode("utf-16-be")
  pdu_p1 = smsc + "44" + oa + pid + dcs + scts + f"{len(p1):02X}" + p1.hex().upper()
  pdu_p2 = smsc + "44" + oa + pid + dcs + scts + f"{len(p2):02X}" + p2.hex().upper()
  d1 = decode_pdu(pdu_p1, index=4)
  d2 = decode_pdu(pdu_p2, index=5)
  fwd = SmsForwarder({"bark_url": DEFAULT_BARK_URL, "group": DEFAULT_GROUP, "poll_s": 20.0})
  assert fwd.assemble_ready_messages([d1], now=100.0) == []
  merged = fwd.assemble_ready_messages([d1, d2], now=102.0)
  assert len(merged) == 1
  assert merged[0][0] == [4, 5]
  assert merged[0][2] == "【中国联通】尊敬的用户，本月流量剩余 28.5GB。"

  # 3. Verify exact Bark payload format
  bp = build_bark_payload(merged[0][1], merged[0][2], merged[0][3])
  assert bp["title"] == "📩 收到短信：+8610010"
  assert bp["group"] == "UFI-TOOLS_SMS"
  assert bp["copy"] == "【中国联通】尊敬的用户，本月流量剩余 28.5GB。"
  assert bp["isArchive"] == 1
  assert "【发送号码】+8610010\n【短信内容】" in bp["body"]
  print("SMS_FORWARDER_SELF_TEST_OK")


def main() -> int:
  parser = argparse.ArgumentParser(description="c4 SIM SMS receiver & Bark forwarder")
  parser.add_argument("--daemon", action="store_true", help="Run continuously in background")
  parser.add_argument("--once", action="store_true", help="Poll modem once and exit")
  parser.add_argument("--test-push", action="store_true", help="Send a test notification to Bark")
  parser.add_argument("--self-test", action="store_true", help="Run offline PDU & payload unit tests")
  args = parser.parse_args()

  if args.self_test:
    run_self_test()
    return 0

  cfg = load_config()
  if args.test_push:
    ok = push_to_bark(
      cfg["bark_url"],
      "c4-SIM测试",
      "c4 短信转发服务连通性测试成功！",
      time.strftime("%Y-%m-%d %H:%M:%S"),
      group=cfg["group"],
    )
    return 0 if ok else 1

  fwd = SmsForwarder(cfg)
  if args.once:
    fwd.poll_once()
    return 0

  poll_s = max(5.0, float(cfg.get("poll_s", DEFAULT_POLL_S)))
  log.info("Starting c4 SMS forwarder daemon (poll=%.0fs, group=%s)", poll_s, cfg["group"])
  while True:
    try:
      fwd.poll_once()
    except Exception:
      log.exception("Unexpected error in SMS poll loop")
    time.sleep(poll_s)


if __name__ == "__main__":
  sys.exit(main())
