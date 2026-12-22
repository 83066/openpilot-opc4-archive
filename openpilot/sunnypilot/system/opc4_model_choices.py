"""Keep each C4's driving-model picks across branch updates.

Model slots live in Params, not in Git. A software update can still empty a
slot (catalog reset, failed parse, migration). The last explicit pick is
stored under /data so a later pull of this branch cannot replace it with the
author's current default.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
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


@contextmanager
def _locked(path: Path):
  path.parent.mkdir(parents=True, exist_ok=True)
  lock_path = path.with_name(f".{path.name}.lock")
  fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
  try:
    fcntl.flock(fd, fcntl.LOCK_EX)
    yield
  finally:
    try:
      fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
      os.close(fd)


def _bundle_entry(raw) -> dict | None:
  if isinstance(raw, dict) and raw.get("ref"):
    return {"mode": "bundle", "bundle": raw}
  return None


def _bundle_filenames(bundle: dict) -> set[str]:
  names: set[str] = set()
  for model in bundle.get("models") or ():
    if not isinstance(model, dict):
      continue
    artifact = model.get("artifact")
    if isinstance(artifact, dict) and isinstance(artifact.get("fileName"), str) and artifact["fileName"]:
      names.add(artifact["fileName"])
    elif isinstance(model.get("file_name"), str) and model["file_name"]:
      names.add(model["file_name"])
  return names


def snapshot_model_choices(params, path: Path = CHOICES_PATH) -> dict:
  """Record whatever is currently selected. Empty slots keep the previous record."""
  try:
    with _locked(path):
      data = _read(path)
      changed = False
      for source, key in ACTIVE_BUNDLE_KEYS.items():
        entry = _bundle_entry(params.get(key))
        if entry is not None and data.get(source) != entry:
          data[source] = entry
          changed = True
      if changed:
        _write(path, data)
      return data
  except OSError:
    return _read(path)


def remember_default(source: str, path: Path = CHOICES_PATH) -> None:
  if source not in ACTIVE_BUNDLE_KEYS:
    raise ValueError("invalid model source")
  try:
    with _locked(path):
      data = _read(path)
      if data.get(source) != _DEFAULT:
        data[source] = dict(_DEFAULT)
        _write(path, data)
  except OSError:
    pass


def forget_file(file_name: str, path: Path = CHOICES_PATH) -> list[str]:
  """Drop any saved bundle referencing a deleted artifact so reboot will not restore a missing file."""
  if not file_name:
    return []
  removed: list[str] = []
  try:
    with _locked(path):
      data = _read(path)
      changed = False
      for source in list(ACTIVE_BUNDLE_KEYS):
        saved = data.get(source)
        if isinstance(saved, dict) and saved.get("mode") == "bundle" and isinstance(saved.get("bundle"), dict):
          if file_name in _bundle_filenames(saved["bundle"]):
            data.pop(source, None)
            removed.append(source)
            changed = True
      if changed:
        _write(path, data)
  except OSError:
    pass
  return removed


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


def is_default_choice(source: str, path: Path = CHOICES_PATH) -> bool:
  saved = _read(path).get(source)
  return isinstance(saved, dict) and saved.get("mode") == "default"
