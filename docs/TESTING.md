# Verification and acceptance

**0.1.0-rc.2 · 72 distinct software tests passed · limited VIEW check on one printer**

## What the evidence covers

An earlier bench build drew 22 views on one original 800 × 480 `TJC8048X250_011R` panel reporting firmware 156 and stock page 66. A temporary serial bridge carried draws and taps with no printer connected. Both 115200 and 921600 baud were exercised. Some previews took several seconds. The final bench session ended by disconnection, so its restore handshake was not observed. No permanent display upgrade was attempted.

That demonstration predates the current object picker, blower page, preview retention and safety checks. RC1 had 59 distinct software tests. RC2 adds 13 cases. The images in this checkout use generated demo data.

| Check | Result for this candidate |
| --- | --- |
| Windows, Python 3.12.14 and Pillow 13.0.0 | 62 passed, ten Linux-only skips. The launcher exercised a hidden Tk window, taps and reset. Fourteen views rendered without reported layout overflow. |
| Isolated Alpine Linux guest, Python 3.12.16, non-root | 29 passed. Ten are the Linux-only cases above. The other 19 overlap. Linux pseudo-terminals, an emulated LCD, a loopback server and a simulated service manager were used. |
| Packaged service in simulation | VIEW rendered, browsed files, received taps and blocked a print request. The test server saw zero POSTs. Graceful shutdown restored the simulated LCD. |
| Deployment and recovery | Tested package repeatability and integrity, extra-file rejection, failed initial activation, update, settings preservation, rollback, failed update recovery, managed removal and reinstall against a simulated manager. |
| Controls | Checked stale confirmations, rapid taps, firmware version matching, missing or rounded heater data, unsafe moves, job changes, selection of ten footprints and the last-object guard. |

The part tests exercise interleaved geometry, curved extrusion paths, file metadata, process cancellation, stale drawings, label matching, missing or duplicate names, crowded bed maps, separate confirmation and VIEW lockout. The real preview subprocess ran on Windows with synthetic text G-code. The Linux suite ran the model tests and the emulated service. Performance at the printer’s actual serial rate is unverified.

## Printer trial

### RC1 installation

On 30 December 2026 the `0.1.0-rc.1-e4c972cf95ae` runtime was installed in VIEW on a single modified X-Plus 3. This was an idle connectivity test. No test print was started.

| Component | Observation |
| --- | --- |
| Host | Makerbase MKSPI, Armbian 24.2.0-trunk on Debian 12, kernel `6.6.17-current-rockchip64`, systemd 252 and Python 3.11.2. |
| Software | Klipper `v0.13.0-828-ga86759335-dirty` and Moonraker `v0.11.0-4-gb559b9a`. Local Klipper changes limit generalization. |
| Display | Factory `TJC8048X250_011R`, firmware 156, page 66. UART1 worked on the stock cable after separate board-specific setup. |
| Setup | Pinned SSH to the non-root print account. The Python archive passed `verify`, `check` and `install`. All 20 installed files matched the reviewed build. The service was active and enabled for startup. The control flag was absent. |
| Link | The first ready report at 921600 was brief. After two fast-session failures the service recovered at 115200. Later heartbeats showed VIEW, a ready display, Klipper Ready and a registered tap. The saved setting was verified at 115200. |
| Read-only checks | A separate client trial matched the profile, read status, detected configured fan and object-exclusion capabilities and decoded two PNG previews. No user data from those checks is included. |
| Printer state | All four stepper drivers reported disabled before and after installation. Both velocities and all three heater targets read zero. The queue was empty. No motion, heater, fan or print command was sent by the installer. |

### RC2 update in VIEW

Later on 30 December 2026, the same X-Plus 3 received `0.1.0-rc.2-49f2a6bc4446` in locked VIEW. A local rebuild of [source commit `b4b7b66`](https://github.com/Irreligiosity/qidi-panel/commit/b4b7b6687ce0d164a16188733557cbc3ef47051b) matched the recorded package SHA-256. Only the panel service restarted. The host did not reboot. Settings and the Klipper and Moonraker processes were unchanged.

All 18 read-only checks passed twice before the update and four times afterward. The four readings spanned 34 seconds. Each showed a ready LCD at 115200 baud, Klipper Ready and no LIVE permission. All four drivers reported disabled, velocities and heater targets were zero and the queue was empty. The updater sent no motion or heating commands.

All 20 active files and all 20 retained RC1 files matched their respective packages. Rollback was available but was not exercised. Both operations ran the Python archive over SSH. The remote functions of `Panel.ps1` remain untested on the printer.

**RC2 recorded zero taps during the check.** The heartbeat reports link status only. Screen appearance, touch, the object picker, cold boot, removal, LIVE controls, probe scans, motion, heating, printing and object exclusion still require supervised checks after reassembly.

## Repeat the checks

Use a separate working copy with the same source as the reviewed snapshot. Run from its root. Use a Python environment with Tk and the demo requirements installed.

```powershell
python -B -m deploy.build
python -I -B dist/qidi-panel.pyz verify
.\Panel.ps1 Verify
& '.\Try Panel.cmd' --check
python -B -m unittest discover -v
python -B -m bench.desktop --capture build/screens
```

Inspect rendered text, tap targets, sample values and model artwork. Compare the five images in `docs/screens` with fresh captures using the recorded Pillow version. Rendering can differ across library versions. Never replace public screenshots with captures of live data.

On an isolated Linux host as a regular user, build first, then run the focused suite with working loopback and pseudo-terminals. There is no need to attach hardware, install a service or grant administrative access.

```sh
python3 -B -m deploy.build
python3 -I -B dist/qidi-panel.pyz verify
python3 -B -m unittest -v tests.test_linux tests.test_service tests.test_deploy tests.test_recovery tests.test_backend.Safety tests.test_part_previews.Models
```

## CI plan

After separate approval to enable CI, use read-only repository permissions and no device credentials. Pin actions to reviewed revisions. Test the Windows entry point and full suite on Python 3.12. Run discovery and the focused suite on Linux with pseudo-terminals. Add a minimum-version job for the standard-library runtime before claiming support there. Check lint, documentation links, archive membership, matching same-environment rebuilds and offline thumbnail generation. Fail on new skips or any unexpected network or hardware dependency.

Keep release approval local. CI must not push, tag, deploy, publish artifacts or expose raw logs. Validate on a representative host separately. Hardware access never belongs in an untrusted pull request.

## Hardware acceptance

Record the date, release hash, board revision, LCD firmware, printer OS, Python, Klipper and Moonraker versions and results privately. Mark every unperformed step pending. Stop on any unexpected state and return to independent controls.

- [ ] Complete mechanical assembly and wiring inspection first. Check the original connector with power off. Remove the bench adapter. Establish an independent stop and recovery path.
- [ ] With operator clearance and the printer idle, verify the host key, account, UART mapping and exclusive ownership. Compare the detected profile, active macros, probe, heater limits and fan pins with the intended hardware. Keep controls locked.
- [x] RC1 registered a tap during the VIEW installation check. The service was active with a fresh heartbeat at 115200 baud and no control flag.
- [x] The RC2 update passed the idle VIEW, serial link and file checks above.
- [ ] On RC2, independently compare the visible badge and status to the host. Verify file list, a generated test thumbnail, navigation, touch count and actual temperatures against an independent interface. Verify no printer commands are sent.
- [ ] While idle and safe, test orderly service stop, return to the stock screen, restart and normal cold boot in VIEW. Check communication recovery. Test rollback to the verified prior release in VIEW during a separately approved maintenance session.
- [ ] Independently verify carriage clearances, calibration, endstops, probe, heating protections and fan wiring. Obtain explicit operator clearance before LIVE. Observe one reversible control such as the case light first. Return to VIEW and verify relocking.
- [ ] Schedule motion, heaters, extrusion, probe cooling and an expendable multi-object print as separate attended tests. Start with differently shaped parts. In VIEW compare each number, highlighted location, name and rendered shape with the slicer. Check tap response and redraw time on the stock link. In a separately approved LIVE test, verify the selection again at confirmation and confirm only the intended part stops printing. Check pause, resume and cancel separately.
- [ ] Check disabled startup, removal and recovery during idle maintenance. Recheck all affected steps after changes. Do not advertise support beyond observed combinations.
