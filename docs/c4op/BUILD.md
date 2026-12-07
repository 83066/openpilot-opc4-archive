# Building c4op

The supported native build environment for this branch is comma four, AGNOS 20.6 and Python 3.12. Build in a separate checkout while the vehicle remains parked. Preserve the current running installation for rollback.

The repository is private during validation. Clone it using an authorized GitHub account and its configured credential provider.

```sh
git -c filter.lfs.process= -c filter.lfs.smudge=cat -c filter.lfs.required=false clone --branch op --single-branch https://github.com/83066/c4op.git /data/c4op
cd /data/c4op
```

The deployment base had its SCons files stripped. This branch restores those files from the exact source versions listed in tools/c4op/source_pins.json. Dependencies are vendored in the repository. The upstream project dependency lock is uv.lock.

Use the project's Python 3.12 dependency environment. The build checks required imports before invoking SCons. Resolve dependency failures with the pinned project configuration and retain the log. The device's existing /usr/local/venv is the initial validation environment.

```sh
/usr/local/venv/bin/python3 tools/c4op/build.py --firmware-only
/usr/local/venv/bin/python3 lfs.py pull
/usr/local/venv/bin/python3 tools/c4op/build.py
```

Build logs and artifact hashes are written under .c4op. The firmware-only target builds panda_h7 from source, including real startup RAM, CPU and FPU self-tests. The full target builds the application's normal minimal SCons targets.

The original snapshot depends on /data/tesla_coexist being present. Installation must record and restore its previous state. Keep EAP coexistence marked unfinished. Model bundles, longitudinal control and vehicle-specific settings need their existing configuration preserved.

Activation and flashing remain pending hardware verification of the rebuilt artifacts. Keep the current /data/openpilot path and its firmware backed up. A clone or a successful compiler exit alone does not establish an installed, working driving system.

## Model downloads through a Mac proxy

The full build fetches missing model resources before compilation and verifies their pinned SHA256. Resource failures are recorded in .c4op/resource-download.log. Use --proxy when the build host needs an HTTP proxy.

127.0.0.1 on the c4 refers to the c4 itself. To use a proxy listening on the Mac at 127.0.0.1:6152, run the following command on the Mac. Replace C4_HOST with the c4's current address. The sample address is from an iPhone hotspot.

```sh
C4_HOST=172.20.10.4
ssh -o ExitOnForwardFailure=yes -R 127.0.0.1:16152:127.0.0.1:6152 "comma@$C4_HOST" \
  'cd /data/c4op && /usr/local/venv/bin/python3 tools/c4op/build.py --proxy http://127.0.0.1:16152'
```

The reverse tunnel binds to the c4 loopback interface and closes when this SSH command exits. Proxy variables apply to the build subprocesses. Existing system proxy settings remain governed by their current configuration.

For offline preparation, the same model objects can be downloaded on a connected machine, verified against their LFS SHA256 and copied into the target checkout's .git/lfs/objects cache. Run lfs.py pull to materialize the verified cached objects before compilation.
