"""Keep each C4's driving-model picks across branch updates.

Model slots live in Params, not in Git. A software update can still empty a
slot (catalog reset, failed parse, migration). The last explicit pick is
stored under /data (with a verified last-good backup and cross-process flock)
so a later pull of this branch cannot replace it with the author's current
default, and missing model files never crash modeld on boot.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import tempfile
import time

CHOICES_PATH = Path("/data/opc4_model_choices.json")
SCHEMA_VERSION = 2
ACTIVE_BUNDLE_KEYS = {
  "qcom": "ModelManager_ActiveBundle",
  "chestnut": "ModelManager_ActiveBundleChestnut",
}
CARRY_OVER_KEY = "ModelManager_CarryOver"
DOWNLOAD_REF_KEY = "ModelManager_DownloadRef"
PREVIOUS_KEY = "previous"  # in the last-good file: the runnable pick each source had before its current one
_DEFAULT = {"mode": "default"}


def last_good_path(path: Path = CHOICES_PATH) -> Path:
  return path.with_name(f"{path.stem}.last_good{path.suffix}")


def _default_model_root() -> str:
  try:
    from openpilot.common.hardware.hw import Paths
    return Paths.model_root()
  except Exception:
    return "/data/models"


def _read(path: Path) -> dict:
  try:
    data = json.loads(path.read_text(encoding="utf-8"))
  except (OSError, ValueError):
    return {}
  return data if isinstance(data, dict) else {}


def _write(path: Path, data: dict) -> None:
  path.parent.mkdir(parents=True, exist_ok=True)
  payload = dict(data)
  payload["schema_version"] = SCHEMA_VERSION
  with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as f:
    temp = Path(f.name)
    try:
      json.dump(payload, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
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


def _bundle_filenames(bundle: dict) -> set[str]:
  names: set[str] = set()
  for model in bundle.get("models") or ():
    if not isinstance(model, dict):
      continue
    artifact = model.get("artifact")
    if isinstance(artifact, dict) and isinstance(artifact.get("fileName"), str) and artifact["fileName"]:
      names.add(artifact["fileName"])
    elif isinstance(artifact, dict) and isinstance(artifact.get("file_name"), str) and artifact["file_name"]:
      names.add(artifact["file_name"])
    elif isinstance(model.get("file_name"), str) and model["file_name"]:
      names.add(model["file_name"])
  return names


def _bundle_files_exist(bundle: dict, model_root: str | Path) -> bool:
  names = _bundle_filenames(bundle)
  if not names:
    return True
  root = Path(model_root)
  return all((root / fn).is_file() and (root / fn).stat().st_size > 0 for fn in names)


def _bundle_entry(raw, *, origin: str = "auto") -> dict | None:
  if not isinstance(raw, dict) or not isinstance(raw.get("ref"), str) or not raw["ref"].strip():
    return None
  # Reject malformed/truncated models lists (e.g. non-list or entries missing artifact filenames).
  if "models" in raw:
    models = raw["models"]
    if not isinstance(models, list) or (models and not _bundle_filenames(raw)):
      return None
  return {"mode": "bundle", "bundle": raw, "origin": origin}


def _should_replace(existing, candidate: dict) -> bool:
  is_manual = candidate.get("origin") == "manual"
  if not isinstance(existing, dict) or existing.get("mode") not in ("bundle", "default"):
    return True
  if not is_manual:
    # Auto snapshots / fallback downloads must never overwrite an existing user pick or explicit Default.
    return False
  if existing.get("mode") == "default":
    return True
  old_bundle = existing.get("bundle")
  new_bundle = candidate.get("bundle")
  if not isinstance(old_bundle, dict) or not isinstance(new_bundle, dict):
    return True
  # Never let a partial/corrupt dict without models overwrite a complete saved bundle.
  if _bundle_filenames(old_bundle) and not _bundle_filenames(new_bundle):
    return False
  return old_bundle != new_bundle


def _seq_map(data: dict) -> dict[str, int]:
  raw = data.get("choice_seq")
  if isinstance(raw, dict):
    return {k: int(v) for k, v in raw.items() if k in ACTIVE_BUNDLE_KEYS and isinstance(v, int)}
  return {}


def get_choice_seq(source: str, path: Path = CHOICES_PATH) -> int:
  return _seq_map(_read(path)).get(source, 0)


def _bump_seq(data: dict, source: str) -> int:
  seqs = _seq_map(data)
  seqs[source] = seqs.get(source, 0) + 1
  data["choice_seq"] = seqs
  return seqs[source]


def _set_last_good(lg: dict, source: str, entry: dict) -> None:
  """Make entry the last-good pick, keeping the different model it replaces: the newest pick is usually
  also the last good one, so on its own it is no fallback when that pick's files go missing."""
  old = lg.get(source)
  if isinstance(old, dict) and isinstance(old.get("bundle"), dict) and old["bundle"].get("ref") != entry["bundle"]["ref"]:
    previous = lg.get(PREVIOUS_KEY)
    lg[PREVIOUS_KEY] = {**(previous if isinstance(previous, dict) else {}), source: old}
  lg[source] = entry


def _runnable_fallback(lg: dict, source: str, root: str | Path) -> dict | None:
  previous = lg.get(PREVIOUS_KEY)
  for entry in (lg.get(source), previous.get(source) if isinstance(previous, dict) else None):
    bundle = entry.get("bundle") if isinstance(entry, dict) and entry.get("mode") == "bundle" else None
    if isinstance(bundle, dict) and bundle.get("ref") and _bundle_files_exist(bundle, root):
      return bundle
  return None


def record_manual_choice(params, source: str, path: Path = CHOICES_PATH, model_root: str | Path | None = None,
                         *, clear_download: bool = True) -> int:
  """Persist a user's explicit model selection, bump choice_seq, and clear stale carry-over/download state.
  clear_download=False is for the manager finishing a download: a ref queued meanwhile is a newer pick."""
  if source not in ACTIVE_BUNDLE_KEYS:
    raise ValueError("invalid model source")
  seq = 0
  try:
    with _locked(path):
      data = _read(path)
      entry = _bundle_entry(params.get(ACTIVE_BUNDLE_KEYS[source]), origin="manual")
      if entry is not None and _should_replace(data.get(source), entry):
        entry["updated_at"] = round(time.time(), 1)
        data[source] = entry
      seq = _bump_seq(data, source)
      _write(path, data)
      if entry is not None and _bundle_files_exist(entry["bundle"], model_root or _default_model_root()):
        lg = _read(last_good_path(path))
        _set_last_good(lg, source, entry)
        _write(last_good_path(path), lg)
  except OSError:
    pass
  _clear_pending_for_source(params, source, clear_download=clear_download)
  return seq


def _clear_pending_for_source(params, source: str, *, clear_download: bool = True) -> None:
  if params is None:
    return
  try:
    pending = params.get(CARRY_OVER_KEY)
    if isinstance(pending, dict) and source in pending:
      updated = {k: v for k, v in pending.items() if k != source}
      if updated:
        params.put(CARRY_OVER_KEY, updated, block=True)
      else:
        params.remove(CARRY_OVER_KEY)
  except Exception:
    pass
  if not clear_download:
    return
  try:
    dl_ref = params.get(DOWNLOAD_REF_KEY)
    if isinstance(dl_ref, bytes):
      dl_ref = dl_ref.decode(errors="ignore")
    if isinstance(dl_ref, str) and dl_ref:
      cache_key = "ModelManager_ModelsCache_Chestnut" if source == "chestnut" else "ModelManager_ModelsCache"
      raw = params.get(cache_key)
      in_source = isinstance(raw, dict) and any(b.get("ref") == dl_ref for b in (raw.get("bundles") or []))
      if in_source:
        params.remove(DOWNLOAD_REF_KEY)
  except Exception:
    pass


def snapshot_model_choices(params, path: Path = CHOICES_PATH, model_root: str | Path | None = None) -> dict:
  """Record whatever is currently selected. Empty or partial slots keep the previous record."""
  root = model_root or _default_model_root()
  try:
    with _locked(path):
      data = _read(path)
      changed = False
      lg_updates: dict[str, dict] = {}
      for source, key in ACTIVE_BUNDLE_KEYS.items():
        entry = _bundle_entry(params.get(key))
        if entry is not None and _should_replace(data.get(source), entry):
          entry["updated_at"] = round(time.time(), 1)
          data[source] = entry
          changed = True
        if entry is not None and _bundle_filenames(entry["bundle"]) and _bundle_files_exist(entry["bundle"], root):
          lg_updates[source] = entry
      if changed:
        _write(path, data)
      if lg_updates:
        lg_path = last_good_path(path)
        lg = _read(lg_path)
        lg_changed = False
        for source, entry in lg_updates.items():
          if _should_replace(lg.get(source), entry):
            lg[source] = entry
            lg_changed = True
        if lg_changed:
          _write(lg_path, lg)
      return data
  except OSError:
    return _read(path)


def remember_default(source: str, path: Path = CHOICES_PATH, params=None) -> None:
  if source not in ACTIVE_BUNDLE_KEYS:
    raise ValueError("invalid model source")
  try:
    with _locked(path):
      data = _read(path)
      data[source] = {**_DEFAULT, "origin": "manual", "updated_at": round(time.time(), 1)}
      _bump_seq(data, source)
      _write(path, data)
  except OSError:
    pass
  _clear_pending_for_source(params, source)


def forget_file(file_name: str, path: Path = CHOICES_PATH) -> list[str]:
  """Drop any saved bundle referencing a deleted artifact so reboot will not restore a missing file."""
  if not file_name:
    return []
  removed: list[str] = []
  try:
    with _locked(path):
      for target_path in (path, last_good_path(path)):
        data = _read(target_path)
        changed = False
        previous = data.get(PREVIOUS_KEY)
        for entries in (data, previous if isinstance(previous, dict) else {}):
          for source in list(ACTIVE_BUNDLE_KEYS):
            saved = entries.get(source)
            if isinstance(saved, dict) and saved.get("mode") == "bundle" and isinstance(saved.get("bundle"), dict):
              if file_name in _bundle_filenames(saved["bundle"]):
                entries.pop(source, None)
                if target_path == path and source not in removed:
                  removed.append(source)
                changed = True
        if changed:
          _write(target_path, data)
  except OSError:
    pass
  return removed


def mark_catalog_missing(source: str, ref: str, path: Path = CHOICES_PATH, threshold: int = 2) -> bool:
  """Record a catalog miss for a saved pick. Retires it only after repeated misses so a single
  incomplete mirror response never wipes a user's model, while truly retired models stop looping."""
  if source not in ACTIVE_BUNDLE_KEYS or not ref:
    return False
  retired = False
  try:
    with _locked(path):
      data = _read(path)
      saved = data.get(source)
      if (isinstance(saved, dict) and saved.get("mode") == "bundle"
          and isinstance(saved.get("bundle"), dict) and saved["bundle"].get("ref") == ref):
        misses = int(saved.get("catalog_misses", 0)) + 1
        saved["catalog_misses"] = misses
        if misses >= threshold:
          saved["retired"] = True
          retired = True
        data[source] = saved
        _write(path, data)
  except OSError:
    pass
  return retired


def relist_saved_pick(source: str, refs: set[str], path: Path = CHOICES_PATH) -> dict | None:
  """The catalog lists the saved pick (again): forget its misses, so only consecutive ones retire it, and
  un-retire it. Returns the pick when there was something to forget, for the caller to queue it again."""
  def missed(data: dict) -> dict | None:
    saved = data.get(source)
    if (isinstance(saved, dict) and saved.get("mode") == "bundle" and isinstance(saved.get("bundle"), dict)
        and saved["bundle"].get("ref") in refs and (saved.get("catalog_misses") or saved.get("retired"))):
      return saved
    return None

  if source not in ACTIVE_BUNDLE_KEYS or missed(_read(path)) is None:  # asked every manager tick: no lock, no write
    return None
  try:
    with _locked(path):
      data = _read(path)
      if (saved := missed(data)) is None:
        return None
      saved.pop("catalog_misses", None)
      saved.pop("retired", None)
      _write(path, data)
  except OSError:
    return None
  return {"ref": saved["bundle"]["ref"], "internalName": saved["bundle"].get("internalName", "")}


def restore_model_choices(params, path: Path = CHOICES_PATH, model_root: str | Path | None = None) -> list[str]:
  """Refill empty slots from this device's last pick if its files are runnable; otherwise queue CarryOver.
  The big slot is refilled either way: nothing runs a big pick without its files, the manager fetches them,
  and left empty the slot is seeded with the small model (params_migration._migrate_model_bundle_slots)."""
  root = model_root or _default_model_root()
  data = snapshot_model_choices(params, path, model_root=root)
  lg = _read(last_good_path(path))
  restored = []
  carry_over = dict(params.get(CARRY_OVER_KEY) or {})
  carry_changed = False
  for source, key in ACTIVE_BUNDLE_KEYS.items():
    if params.get(key) is not None:
      continue
    saved = data.get(source)
    if not isinstance(saved, dict) or saved.get("mode") != "bundle" or saved.get("retired") is True:
      continue
    bundle = saved.get("bundle")
    if not isinstance(bundle, dict) or not bundle.get("ref"):
      continue
    if _bundle_files_exist(bundle, root):
      params.put(key, bundle, block=True)
      restored.append(source)
      continue
    # Desired pick's files are missing on disk: never activate a broken bundle (would crash modeld).
    # Keep the user's pick in CarryOver to re-download once online, and fall back to last_good if runnable.
    fallback = _runnable_fallback(lg, source, root)
    if fallback is None and source == "chestnut":
      params.put(key, bundle, block=True)
      restored.append(source)
      continue
    pending = carry_over.get(source) or {"ref": bundle.get("ref", ""), "internalName": bundle.get("internalName", "")}
    pending = {k: v for k, v in pending.items() if k != "fallback"}
    if fallback is not None:
      pending["fallback"] = fallback["ref"]  # a slot holding this is still waiting for the pick (carry_over_picks)
      params.put(key, fallback, block=True)
      restored.append(source)
    if carry_over.get(source) != pending:
      carry_over[source] = pending
      carry_changed = True
  if carry_changed:
    params.put(CARRY_OVER_KEY, carry_over, block=True)
  return restored


def saved_bundle(source: str, path: Path = CHOICES_PATH) -> dict | None:
  saved = _read(path).get(source)
  if isinstance(saved, dict) and saved.get("mode") == "bundle" and not saved.get("retired") and isinstance(saved.get("bundle"), dict):
    return saved["bundle"]
  return None


def is_default_choice(source: str, path: Path = CHOICES_PATH) -> bool:
  saved = _read(path).get(source)
  return isinstance(saved, dict) and saved.get("mode") == "default"

