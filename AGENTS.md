# Working on c4op

Read README.md, docs/c4op/BUILD.md and docs/c4op/STATUS.md before changing or installing this branch.

The owner's test vehicle is a 2023 China-market Tesla Model Y with HW3 and EAP. The device is comma four, internally named mici. Existing road feedback covers OP and Autopark. EAP coexistence remains unresolved.

Keep a precise distinction between the archived vehicle snapshot, a newly compiled application, a newly compiled panda image, and an image verified on hardware. Record the commit, firmware SHA256 and test results for each validation. A successful build proves compilation.

Use the pinned source versions in tools/c4op/source_pins.json. This repository vendors dependencies as ordinary directories. Build them from this checkout. Preserve the upstream licenses and attribution.

Use tools/c4op/build.py --sync-deps as the initial build entry point. Keep caches on /data through the entry point's .c4op paths. Check exit codes. Preserve failure logs and fix the reported dependency or source mismatch. Resolve model LFS pointers before compiling ONNX. For a Mac loopback proxy, use the documented loopback SSH reverse tunnel and --proxy argument. Keep CPU, FPU, RAM, flash and CAN safety checks operational. Never replace a self-test with a fixed passing result or suppress a hardware fault to make installation succeed.

Keep account tokens, SSH keys, VINs, device identifiers, routes and parameter-directory dumps outside commits. Use the user's existing Git credential provider for authentication. Put only the documented feature settings in an installation profile.

Compile in an isolated checkout. Check live vehicle state before stopping services, activating a checkout or flashing firmware. Those actions require a stationary vehicle in P with OP disengaged. Take backups of the current checkout, firmware and changed settings before activation. Preserve those backups until the replacement passes verification.

After installation, verify imports, card and carState liveness, CAN validity, active firmware signature and panda faults. Verify OP, original Autopark and EAP individually with the owner. Report the actual result of each. Keep installation verification pending until the relevant checks have run.

Include Assisted-by: Codex in commits authored with Codex assistance, following docs/AI_POLICY.md.
