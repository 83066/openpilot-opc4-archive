"""Is a downloaded model file the one its catalog entry names?

Hashing a model takes from tenths of a second to seconds, so a result is kept (across processes and
reboots) for as long as the file's size, times and inode stay the same; any change hashes it again.
Standard library only: the boot path uses this before anything else is up.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

HASHES_PATH = Path("/data/opc4_model_hashes.json")
_hashes: dict[str, list] | None = None  # path -> [signature, sha256]


def _signature(path: str) -> list[int]:
  st = os.stat(path)
  return [st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino]


def _load() -> dict[str, list]:
  try:
    data = json.loads(HASHES_PATH.read_text(encoding="utf-8"))
  except (OSError, ValueError):
    return {}
  return {k: v for k, v in data.items() if isinstance(v, list) and len(v) == 2} if isinstance(data, dict) else {}


def _store(path: str, entry: list) -> None:
  global _hashes
  # another process may have added its own since; files that are gone are dropped
  _hashes = {k: v for k, v in {**(_hashes or {}), **_load(), path: entry}.items() if os.path.exists(k)}
  temp = None
  try:
    with tempfile.NamedTemporaryFile("w", dir=HASHES_PATH.parent, delete=False, encoding="utf-8") as f:
      temp = f.name
      json.dump(_hashes, f)
    os.replace(temp, HASHES_PATH)
  except OSError:  # only costs hashing it again in the next process
    if temp is not None:
      Path(temp).unlink(missing_ok=True)


def file_matches(path: str | os.PathLike, sha256: str) -> bool:
  """False for a missing, empty or different file. A file that cannot be read raises OSError."""
  global _hashes
  path = os.fspath(path)
  try:
    before = _signature(path)
    if before[0] == 0:
      return False
    if _hashes is None:
      _hashes = _load()
    known = _hashes.get(path)
    if known is not None and known[0] == before:
      return known[1] == sha256.lower()
    with open(path, "rb") as f:
      digest = hashlib.file_digest(f, "sha256").hexdigest()
    if _signature(path) == before:  # not replaced while it was read
      _store(path, [before, digest])
  except FileNotFoundError:
    return False
  return digest == sha256.lower()
