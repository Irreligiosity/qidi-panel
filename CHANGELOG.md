# Changelog

## 0.1.0-rc.2

The source was published after offline testing. A [later VIEW update](docs/TESTING.md#rc2-update-in-view) confirmed the display link on one X-Plus 3. Visual inspection and touch testing remain pending for RC2.

- Add model icons to uncrowded bed maps. Tap an icon or number to see that part enlarged, with its name and bed position retained through confirmation.
- Project each named part from the active G-code in a background process. Fall back to a labeled outline or name when a reliable match is unavailable. Clear stale drawings when the selection or job changes.
- Add a mixed plate to the simulator on **3** and keep ten identical spacers on **2**. Handle missing temperature readings in the demo.
- Add 13 software tests for model isolation, file changes, selection, redraws, missing data and locked controls. No dependency, control mode or installer change.

## 0.1.0-rc.1

First experimental release candidate. A limited VIEW trial passed on one printer. Full hardware acceptance remains open.

- Reuse one stock X-Plus 3 serial display with a host-side Moonraker client. Browse jobs, preview parts, monitor a print and select individual parts for exclusion.
- Provide a desktop simulator, synthetic jobs, four rendered examples and repeatable Windows and Linux checks.
- Require the observed display model, firmware and startup page. Start in VIEW and require explicit clearance plus valid zero heater targets before enabling controls.
- Include a Windows SSH helper, allowlisted Python package, release switching, rollback and service removal. Supply connection details locally.
- Exclude developer data, vendor assets, bridge firmware, personal jobs and the COLPIC decoder. Document compatibility, privacy and release checks.
- Record the first on-printer VIEW installation, link recovery and the 115200 baud recommendation. Document board-specific UART checks and separate boot recovery.
- Test all command routes in VIEW, retained stock speed and removal of a stale permission during installation. No installed runtime code changed in this review.
- Complete the initial source and asset review. Document AI assistance, project origins, third-party boundaries and the GPL-3.0-only license.
