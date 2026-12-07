# Validation status

This branch originates from the owner's comma four installation of zoompilot main at 62258a0d7ca1cbcf2267013bf2f77319fddb3ba0. That deployment identifies its source commit as f628686b278675501933c8b9aba9efcb43534648.

The owner's vehicle is a 2023 China-market Tesla Model Y, HW3, with EAP purchased and enabled. The underlying OS is AGNOS 20.6. Results for this vehicle describe the owner's observations. Other model years, regions, hardware generations and vehicle software versions require separate validation.

The owner reported OP and original Autopark working after the card crash was fixed. The corrected field access is CS.out.invalidLkasSetting. EAP continues to report auxiliary steering unavailable. OP/EAP/Autopark coexistence is unfinished.

The source retains the vehicle snapshot's stock-steering handoff logic and right-stalk detection. DOWN_2 identifies the second physical detent. Its equivalence to two separate pulls has not been established. The existing 0x3D9 handoff path and its timeout are incomplete, and the new branch must keep that limitation explicit.

The archived panda image has SHA256 31446044280f7ef8aef7b2241a0ec6eebccd8cd4594aebdf0466a86907a1f487. Its old mixed build replaced CPU/FPU tests with fixed passing results and skipped the boot RAM cookie check. That historical image needs those limitations recorded. Rebuilt firmware uses the matching upstream self-test implementation and startup assembly, so it requires its own hardware validation.

An earlier experimental handoff image with SHA256 0fab1ce0f971f69bd775cf1078f18b760ee701f54042da8b637c65172b1a14a6 was reverted after road testing. It left a firmware handoff window active after the host resumed transmitting and blocked OP frames.

interruptRateCan2 and startup CAN1 error spikes remain unresolved. Removing P4CAN was followed by stable counters during an observation, but the fault recurred after restart. P4CAN's causal role remains unconfirmed.

Fresh-source build and installation verification for c4op are in progress. Update this file with commands, results and artifact hashes when those checks complete.
