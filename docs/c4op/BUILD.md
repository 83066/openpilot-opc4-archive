# Building c4op

The supported native build environment for this branch is comma four, AGNOS 20.6 and Python 3.12. Build in a separate checkout while the vehicle remains parked. Preserve the current running installation for rollback.

The repository is private during validation. Clone it using an authorized GitHub account and its configured credential provider.

```sh
git clone --branch op --single-branch https://github.com/83066/c4op.git /data/c4op
cd /data/c4op
```

The deployment base had its SCons files stripped. This branch restores those files from the exact source versions listed in tools/c4op/source_pins.json. Dependencies are vendored in the repository. The upstream project dependency lock is uv.lock.

Use the project's Python 3.12 dependency environment. The build checks required imports before invoking SCons. Resolve dependency failures with the pinned project configuration and retain the log. The device's existing /usr/local/venv is the initial validation environment.

```sh
/usr/local/venv/bin/python3 tools/c4op/build.py --firmware-only
/usr/local/venv/bin/python3 tools/c4op/build.py
```

Build logs and artifact hashes are written under .c4op. The firmware-only target builds panda_h7 from source, including real startup RAM, CPU and FPU self-tests. The full target builds the application's normal minimal SCons targets.

The original snapshot depends on /data/tesla_coexist being present. Installation must record and restore its previous state. Keep EAP coexistence marked unfinished. Model bundles, longitudinal control and vehicle-specific settings need their existing configuration preserved.

Activation and flashing remain pending hardware verification of the rebuilt artifacts. Keep the current /data/openpilot path and its firmware backed up. A clone or a successful compiler exit alone does not establish an installed, working driving system.
