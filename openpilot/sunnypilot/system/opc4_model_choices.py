"""Keep each C4's driving-model picks across branch updates.

Model slots live in Params, not in Git. A software update can still empty a
slot (catalog reset, failed parse, migration). The last explicit pick is
stored under /data so a later pull of this branch cannot replace it with the
author's current default.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

CHOICES_PATH = Path("/data/opc4_model_choices.json")
ACTIVE_BUNDLE_KEYS = {
  "qcom": "ModelManager_ActiveBundle",
  "chestnut": "ModelManager_ActiveBundleChestnut",
}
_DEFAULT = {"mode": "default"}


def _read(path: Path) -> dict:
  try:
    data = json.loads(path.read_text(encoding="utf-8"))
  except (OSError, ValueError):
    return {}
  return data if isinstance(data, dict) else {}


def _write(path: Path, data: dict) -> None:
  path.parent.mkdir(parents=True, exist_ok=True)
  with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as f:
    temp = Path(f.name)
    try:
      json.dump(data, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
      f.flush()
      os.fsync(f.fileno())
      temp.replace(path)
    finally:
      temp.unlink(missing_ok=True)


def _bundle_entry(raw) -> dict | None:
  if isinstance(raw, dict) and raw.get("ref"):
    return {"mode": "bundle", "bundle": raw}
  return None


def snapshot_model_choices(params, path: Path = CHOICES_PATH) -> dict:
  """Record whatever is currently selected. Empty slots keep the previous record."""
  data = _read(path)
  changed = False
  for source, key in ACTIVE_BUNDLE_KEYS.items():
    entry = _bundle_entry(params.get(key))
    if entry is not None and data.get(source) != entry:
      data[source] = entry
      changed = True
  if changed:
    try:
      _write(path, data)
    except OSError:
      pass
  return data


def remember_default(source: str, path: Path = CHOICES_PATH) -> None:
  if source not in ACTIVE_BUNDLE_KEYS:
    raise ValueError("invalid model source")
  data = _read(path)
  if data.get(source) != _DEFAULT:
    data[source] = dict(_DEFAULT)
    try:
      _write(path, data)
    except OSError:
      pass


def restore_model_choices(params, path: Path = CHOICES_PATH) -> list[str]:
  """Refill empty slots from this device's last pick. Call before migrations."""
  data = snapshot_model_choices(params, path)
  restored = []
  for source, key in ACTIVE_BUNDLE_KEYS.items():
    if params.get(key) is not None:
      continue
    saved = data.get(source)
    if not isinstance(saved, dict) or saved.get("mode") != "bundle":
      continue
    bundle = saved.get("bundle")
    if isinstance(bundle, dict) and bundle.get("ref"):
      params.put(key, bundle, block=True)
      restored.append(source)
  return restored


def saved_bundle(source: str, path: Path = CHOICES_PATH) -> dict | None:
  saved = _read(path).get(source)
  if isinstance(saved, dict) and saved.get("mode") == "bundle" and isinstance(saved.get("bundle"), dict):
    return saved["bundle"]
  return None
