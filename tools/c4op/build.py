#!/usr/bin/env python3
"""Build the c4op checkout without activating it or flashing hardware."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[2]


def run_build(firmware_only, jobs):
  if sys.version_info[:2] != (3, 12):
    raise RuntimeError("Use Python 3.12 from the AGNOS dependency environment")
  if platform.system() != "Linux" or platform.machine() != "aarch64":
    raise RuntimeError("Native validation targets comma four on Linux aarch64")
  if not Path("/AGNOS").exists() or Path("/VERSION").read_text().strip() != "20.6":
    raise RuntimeError("This build profile targets AGNOS 20.6")

  required = ["SConstruct", "panda/SConstruct", "panda/SConscript", "msgq_repo/SConscript",
              "panda/board/stm32h7/self_test.s", "opendbc_repo/opendbc/safety/modes/tesla.h"]
  missing = [name for name in required if not (ROOT / name).is_file()]
  if missing:
    raise RuntimeError("Missing source files " + ", ".join(missing))

  self_test = (ROOT / "panda/board/drivers/self_test.h").read_text()
  if "CUSTOM_NO_SELFTEST" in self_test or "static inline uint32_t cpu_test" in self_test:
    raise RuntimeError("CPU/FPU self-test implementation has been replaced")
  if "bool ram_ok = (self_test_cookie == SELF_TEST_PASS);" not in self_test:
    raise RuntimeError("Boot RAM self-test cookie check is missing")
  if 'env.Object("./board/stm32h7/self_test.s")' not in (ROOT / "panda/SConscript").read_text():
    raise RuntimeError("Firmware build must link the startup self-test assembly")

  environment = os.environ.copy()
  environment["PYTHONPATH"] = str(ROOT)
  environment["PATH"] = str(Path(sys.executable).parent) + os.pathsep + environment.get("PATH", "")
  imports = "import SCons, opendbc" if firmware_only else "import SCons, numpy, nanobind, eigen, opendbc"
  subprocess.run([sys.executable, "-c", imports],
                 cwd=ROOT, env=environment, check=True)
  subprocess.run([sys.executable, "-c",
                  "from openpilot.common.hardware import COMMA_HARDWARE; "
                  "assert COMMA_HARDWARE.get_device_type() == 'mici', 'This profile targets comma four (mici)'"],
                 cwd=ROOT, env=environment, check=True)

  output = ROOT / ".c4op"
  output.mkdir(exist_ok=True)
  scope = "firmware" if firmware_only else "application"
  log_path = output / (scope + "-build.log")
  command = [sys.executable, "-m", "SCons", "-j", str(jobs)]
  build_directory = ROOT
  if firmware_only:
    build_directory = ROOT / "panda"
    command.append("board/obj/panda_h7.bin.signed")
  else:
    command.append("--minimal")

  with log_path.open("w") as log:
    result = subprocess.run(command, cwd=build_directory, env=environment, stdout=log, stderr=subprocess.STDOUT)
  if result.returncode:
    print(log_path.read_text(errors="replace")[-12000:], file=sys.stderr)
    raise RuntimeError("Build failed, see " + str(log_path))

  artifact = ROOT / "panda/board/obj/panda_h7.bin.signed"
  record = {
    "scope": scope,
    "built_at_unix": int(time.time()),
    "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
    "firmware_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
    "firmware_size": artifact.stat().st_size,
    "source_self_tests": "real CPU/FPU assembly and boot RAM cookie check",
    "hardware_installation_verified": False,
  }
  (output / (scope + "-build.json")).write_text(json.dumps(record, indent=2) + "\n")
  print(json.dumps(record, indent=2))
  print("Build log", log_path)


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--firmware-only", action="store_true")
  parser.add_argument("--jobs", type=int, default=2, choices=range(1, 5))
  arguments = parser.parse_args()
  try:
    run_build(arguments.firmware_only, arguments.jobs)
  except (RuntimeError, OSError, subprocess.SubprocessError) as error:
    print("c4op build failed", str(error), file=sys.stderr)
    return 1
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
