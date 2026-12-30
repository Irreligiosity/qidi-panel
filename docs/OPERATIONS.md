# Operator guide

This is an experimental host service. Use a disposable copy of the reviewed source for builds. Keep an independent control interface and a recovery copy of the printer configuration. The archive installer ran in VIEW on [one printer](TESTING.md#printer-trial). The Windows remote workflow and full maintenance cycle still require on-device validation.

## Compatibility

- The accepted serial display reports `TJC8048X250_011R`, firmware 156 and startup page 66. Use the original cable only. Disconnect all power before changing connections. Disconnect any bench adapter. Never power or drive the LCD from both sources.
- The Linux host must use systemd, `/usr/bin/python3` version 3.9 or later with standard Linux serial support, a non-root print account with its own standard home, `~/printer_data/gcodes`, read/write access to `/dev/ttyS1`, the `dialout` group, `fuser`, `sudo`, `systemctl` and normal shell utilities. Python 3.11.2 ran on the printer and Python 3.12 was tested in isolation. The minimum accepted version remains untested. The stock UART must be free of console, MCU, getty and competing display clients. Do not stop another service to force installation.
- Moonraker must answer on local IPv4 loopback, normally port 7125. Required Klipper settings include `corexy`, X/Y/Z maximums each between 275 and 290 mm, `extruder`, `heater_bed`, `heater_generic chamber`, `virtual_sdcard`, `output_pin caselight` and `fan_generic part_cooling_fan`. Required live status includes print stats, virtual SD, pause/resume, idle timeout, webhooks, toolhead and G-code move. Profile matching checks configuration only.
- Optional features depend on the actual names and capabilities. The probe blower requires `fan_generic cartographer_fan` mapped to `PA8` and idle status. Check physical wiring separately. The pin name alone cannot identify an attached blower. The exhaust uses `fan_generic chamber_exhaust_fan`. Scan models require Cartographer support. The filament switch uses `filament_switch_sensor fila`. Review all macros, material targets and limits before arming anything.
- Windows administration uses PowerShell 7, OpenSSH client tools and an independently verified SSH host key. The client ignores SSH config files and expects the standard SSH port. Use an authorized print login, never root. The host must permit the required service operations through sudo. Keep existing authentication and host checks intact.

## Display port and speed

On this MKSPI profile `/dev/ttyS0` belongs to the MCU. Leave it alone. A device named `/dev/ttyS1` can exist even when the LCD pins are disabled. With the intended print account, check the host before installing. These Linux commands only read local state.

```sh
readlink -f /sys/class/tty/ttyS1/device
readlink -f /sys/class/tty/ttyS1/device/driver
cat /sys/class/tty/ttyS1/uartclk
cat /sys/class/tty/console/active
sudo fuser /dev/ttyS1
```

On the tested board the active driver was `dw-apb-uart`, the controller was `serial@ff120000` and its clock read 24000000. A placeholder serial driver or a zero clock calls for a board check. An active console, existing port owner or mapped MCU rules out using the port. Verify the actual printer configuration separately. A missing field or failed check is inconclusive.

**Board-specific recovery.** This host required an existing `rockchip-mkspi-uart1.dtbo` with `overlay_prefix=rockchip`. Its `mkspi-uart1` token in the single `overlays` setting of `/boot/armbianEnv.txt` enabled UART1 and disabled conflicting SPI display and touch nodes. The generic `rk3328-uart1` overlay left conflicts in the simulated device tree. The installer never changes these settings.

Before considering a boot change, check the [Armbian documentation](https://docs.armbian.com/config/kernel/), exact overlay contents, pin conflicts, other devices, current settings and an independent recovery path. Preserve a verified backup off the printer. Do not copy another machine’s boot file. Preserve existing overlay tokens. Any reboot requires a safe, idle, supervised machine. Recheck mapping, port ownership, printer state and other devices afterward. To undo a separate overlay change, first disable the client, then restore only the prior overlay setting or a verified unchanged backup. A supervised reboot is required for boot changes. Panel rollback leaves them alone.

**Start at 115200 baud.** Before the first install on a compatible board, run this once in the non-root print account’s Linux shell. It creates only a fresh client settings file. If a file already exists, inspect it and preserve existing settings. The empty macro list is deliberate.

```sh
python3 -I -B - <<'PY'
import json
from pathlib import Path

folder = Path.home() / ".config" / "qidi-panel"
folder.mkdir(mode=0o700, parents=True, exist_ok=True)
with (folder / "settings.json").open("x", encoding="utf-8") as out:
    json.dump({"baud": 115200, "macros": []}, out)
PY
```

This setting avoids a fast session attempt on the tested screen. The factory LCD firmware stays intact.

## Build locally

Use an activated Python environment from the source root. The runtime uses the standard library. Pillow enables JPEG and improves image scaling if already available to the host service.

```powershell
python -B -m deploy.build
python -I -B dist/qidi-panel.pyz verify
.\Panel.ps1 Verify
```

Verify the source or a trusted release hash before running code. An adjacent checksum detects corruption and does not authenticate an author. The Windows helper checks the local archive for every operation, so keep the matching package and checksum together.

## First connection

Keep hardware off until the carriage is reassembled, wiring is secured and an operator has cleared power-up. The printer can run its own startup routines. Work locally with no active or paused job, all heater targets off and a safe way to stop the machine.

1. Confirm the SSH host fingerprint through a trusted independent channel. Use a dedicated known-hosts file outside the project. A saved host key proves identity only. The following PowerShell prompts collect connection details locally.

```powershell
$panel = @{
    Printer = Read-Host 'Printer address'
    UserName = Read-Host 'Non-root print login'
    KnownHosts = Read-Host 'Path to verified known-hosts file'
    Interactive = $true
}
.\Panel.ps1 Check @panel
```

2. Interactive mode uses SCP, SSH and terminal prompts. For existing key access, omit `Interactive` and supply `IdentityFile` if needed. Noninteractive service operations require existing noninteractive sudo rights. Do not relax permissions. Remote actions transfer a temporary checked package, including `Check`. Check reads state and port ownership without opening the LCD or submitting printer commands. An unprivileged port check can miss other users’ processes. Installation repeats it with privilege.
3. Proceed only with a verified profile, ready Klipper, idle state and free port. A diagnostic check can return during a Klipper error. That is not clearance. Confirm the control names against the actual configuration.

```powershell
.\Panel.ps1 Install @panel
.\Panel.ps1 Status @panel
```

4. Confirm **VIEW**, a ready display at 115200 and Klipper Ready. Wait at least 30 seconds, browse one page and run `Status` again. Check the touch count and confirm the link stayed ready. A first handshake can precede a disconnect. Follow the [hardware checklist](TESTING.md#hardware-acceptance). VIEW sends temporary LCD commands and reads printer state. It cannot command the printer. The on-screen stop is unavailable in VIEW and requires confirmation in LIVE.
5. Only after independent mechanical and calibration checks, a successful VIEW trial and explicit operator clearance can `.\Panel.ps1 Enable @panel -CarriageReady` be considered. It requires an idle verified printer with measured heater data and zero targets. This sets a **persistent** permission. A reboot does not relock it. Immediately verify mode with `Status`. Use `View` to relock before service, upgrades or any uncertainty. Software cannot check physical clearance.

## Maintenance and recovery

Run `.\Panel.ps1 <Action> @panel` with the same verified settings. Stop maintenance if a job starts. None of these operations cancels a print.

| Action | Effect |
| --- | --- |
| `Status` and `Logs` | Read release links, heartbeat and touch count, or the last 40 unit journal entries. Keep output private. |
| `View` | Clear the live permission and restart the managed unit in VIEW. This path can work when Moonraker is unavailable. Verify the result. |
| `Update` | After returning to VIEW, build and verify the new reviewed source locally. Update switches the current release over SSH, preserving settings and the existing mode. Check Status and repeat VIEW acceptance. |
| `Rollback` | Select the previous verified runtime. Check Status and repeat VIEW checks. Settings and host service definitions are separate from release rollback. A first install has no previous version. |
| `Stop` and `Start` | Stop temporarily, or start and enable startup. The prior permission persists. Stop is not a lock. |
| `Disable` | Lock controls, stop the service and disable startup. Retain files and unit for recovery. |
| `Uninstall` | Lock, stop, disable and remove the unchanged managed unit and active release links. Keep configuration, release directories and cached images. Reinstall from a reviewed build in VIEW. |

The updater stages named files, verifies hashes, changes a symlink and waits up to 95 seconds for the expected display heartbeat. On activation failure it attempts to restore the prior release and mode. This is best effort. If state is unclear, use the independent printer interface, verify actual job and heater state, then inspect `Status` and `Logs`. Do not retry a timed-out print or motion command blindly. An altered unit or damaged release requires local inspection.

After removal, verify the service is absent and the port is free. The last screen can remain visible after an interrupted shutdown. Restore power only under normal safe startup conditions. Factory display behavior depends on the original host software. No other LCD client is installed or reactivated.

### Files retained on the printer

The service uses `~/.local/share/qidi-panel` for releases and `~/.config/qidi-panel` for settings and mode. The unit is `/etc/systemd/system/qidi-panel.service`. Its runtime status is in `/run/qidi-panel`. Preview cache data under `/var/cache/qidi-panel` can reveal model geometry. Treat these directories as private. For full local cleanup after removal, review ownership and archive or remove only the three retained panel directories, including any private key material, under local policy. Never remove the printer data directory.

`settings.json` accepts only `port`, `baud`, `toolpath` and `macros`. Defaults are 7125, 921600, true and the three BEEP macros. Use an empty macro list unless each definition has been checked. If authentication is required, create the owner-only configuration directory and `moonraker.key` privately on the host before Check. Use mode 0700 for that directory and 0600 for the key. Never put credentials in the checkout, command line or an issue. Edit settings only while stopped and restart in VIEW.

## Identifying a part

On **Skip object**, tap a model, its number or a numbered footprint. **Prev** and **Next** work even if the map has no coordinates. Check the new number, highlighted bed position and name against the slicer. On a crowded plate or when drawings would overlap, the map keeps its numbers and the selected part still gets the larger preview when available. Icons can appear for up to 12 well-spaced parts.

- **G-code** shows an approximate projection of the extrusion paths for the selected name. It can take time to draw. A slicer thumbnail of the whole plate cannot identify one part.
- **Outline** shows the footprint supplied by Klipper. Without a usable footprint or a matching projection, the panel shows the name and reports that no preview is available.
- **Model** in the simulator uses generated examples. Actual projections can look different, particularly for thin features and supports.

For individual projections leave `toolpath` enabled. The active local text file must match the file list metadata. Use unique names and balanced `EXCLUDE_OBJECT_START NAME=...` and `EXCLUDE_OBJECT_END` markers. Missing or ambiguous markers, a changed file and render limits can prevent previews. The renderer accepts files up to 135 MiB and at most 48 named parts. It does not save individual projections to disk.

Selecting a part never sends an exclusion. **VIEW** keeps the action locked. In **LIVE**, **Skip object** opens a second step with the selected part still visible. Use the highlighted position to distinguish identical copies. If the name or position is uncertain, go back. Exclusion cannot be undone during that print.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| Fingerprint mismatch, missing host pin or access denied | Stop and verify the host and the account independently. Do not bypass the pin. |
| Waiting for LCD, missing port or busy UART | Check cable with power off, original startup page, permissions, competing clients and actual board mapping. Leave other services alone. |
| Slow drawing or fast link failure | The session starts at 115200 and can temporarily use 921600. Two failed fast sessions trigger a fallback for the life of the process. The faster setting failed on the tested printer. Set `baud` to 115200 while stopped if needed. |
| Empty model preview | Prefer a PNG thumbnail such as 320 × 320 in slicer output. Check Moonraker metadata and the local file root. Embedded blocks are searched near the start. JPEG needs Pillow. COLPIC is excluded. Text toolpaths up to 135 MiB may fall back to an approximate projection. |
| Skip unavailable or footprint missing | Check [Klipper object exclusion](https://www.klipper3d.org/Exclude_Object.html), slicer labels and per-object definitions. Map selection needs coordinates. Confirm the selected part by name. The last remaining object is protected. |
| Locked blower or unavailable controls | Check VIEW, actual idle state, stale data, exact configuration names, extra capabilities and pin assignments. Keep locks intact. |
