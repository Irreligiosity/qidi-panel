# QIDI Panel

**Use the original X-Plus 3 touchscreen with a mainline Klipper setup.** QIDI Panel is an independent community project. It runs on the printer’s Linux host and talks to Moonraker. It draws on the factory serial LCD and reads taps through the existing connector. The design needs no second display computer, permanent bridge or LCD firmware flash.

**0.1.0-rc.2 · experimental · installed in VIEW on one X-Plus 3**

Start at **115200 baud**. The RC1 trial recorded a tap at this speed after two failed attempts at 921600. After the [RC2 update](docs/TESTING.md#rc2-update-in-view), the service reported a ready LCD in four checks over 34 seconds. It recorded no taps. Screen appearance and touch response still need a hands-on check with RC2.

**VIEW blocks printer commands, including the on-screen stop.** Keep an independent stop available. Motion, heating, print controls and object exclusion have only been tested in software. See the [test record](docs/TESTING.md) for the exact setup and open checks.

| Home and temperature history | File preview |
| --- | --- |
| ![Simulated dashboard with temperatures and controls](docs/screens/home.png) | ![Simulated turbine wheel preview and print estimates](docs/screens/preview.png) |
| **Print progress** | **Select a part to skip** |
| ![Simulated print with a model thumbnail](docs/screens/job.png) | ![Simulated mixed plate with a turbine wheel selected and enlarged](docs/screens/mixed.png) |

*These are simulator views with generated parts, sample readings and approximate LCD fonts.*

## Try it offline

Use Python 3.12 with Tk and Pillow. From a working copy on Windows, run the following in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-demo.txt
& '.\Try Panel.cmd'
```

You can also double-click **Try Panel.cmd** after setup. On Linux, use a virtual environment with the same requirements and run `python -B -m bench.desktop`. The simulator opens no network or serial connection.

- Open **Print → Turbine wheel** to see a static preview. Press **1** to simulate an active job.
- Press **3** for a mixed plate. Tap a small model or its number to enlarge just that part. Check the highlighted position, name and image. **Skip object** opens a separate confirmation.
- Press **2** for [ten identical spacers](docs/screens/objects.png). Use the highlighted position to distinguish copies. The final remaining part cannot be skipped.
- Press **Home** to reset, or **Escape** to go back. Explore the mesh, heater presets, fan controls and scan models under the relevant menus.

The [part preview guide](docs/OPERATIONS.md#identifying-a-part) covers slicer labels, G-code projections and the outline fallback. The new object picker has only been tested in software.

## What works where

| Component | Evidence and limits |
| --- | --- |
| LCD | Original 5-inch 800 × 480 `TJC8048X250_011R`, firmware **156**, startup page **66**. An earlier bench demo exercised drawing and touch at the stock and temporary fast serial rates. Other models or firmware are refused. |
| Printer | One modified X-Plus 3 with a [specific profile](docs/OPERATIONS.md#compatibility) and the original cable. Model name alone does not establish compatibility. |
| Host | Makerbase MKSPI, Armbian on Debian 12, Python 3.11.2, Klipper 0.13.0 with local changes and Moonraker 0.11.0. See [tested versions](docs/TESTING.md#printer-trial). |
| VIEW | Browse files and model previews, monitor progress and temperatures, inspect available fan, mesh and probe data. Data depends on installed components and slicer output. |
| LIVE | Adds print controls, object exclusion, movement, temperatures, extrusion, tuning, lighting and selected macros. Requires separate activation and hardware validation. |
| Boundaries | Static thumbnails or approximate toolpath projections. No rotating model, camera streaming, general terminal or full KlipperScreen compatibility. |

## How it works

```text
Stock LCD ⇄ serial drawing and touch ⇄ qpanel service ⇄ local Moonraker ⇄ Klipper
                                         ↑
                              Windows updater over SSH
```

The UI and action rules are shared with the simulator. The Linux service owns one UART. The updater verifies a Python archive and switches releases on the host. Normal updates use SSH while the LCD stays attached. No LCD or MCU image is distributed.

## Before using hardware

Start with the [operator guide](docs/OPERATIONS.md) for prerequisites, build, installation, updates, rollback, removal and troubleshooting. First installation starts in **VIEW**. Follow the supervised [acceptance check](docs/TESTING.md#hardware-acceptance) before considering live use.

The offline simulation needs no printer. For hardware, first confirm the [UART mapping and speed](docs/OPERATIONS.md#display-port-and-speed). The installer leaves boot configuration alone.

## Project status

Independent project. QIDI and other project names identify compatibility. No vendor endorsement is implied. [FreeDi](https://github.com/Phil1988/FreeDi) offers a broader printer and display stack. [KlipperScreen](https://github.com/KlipperScreen/KlipperScreen) is an alternative for a graphical touchscreen host.

[Changes](CHANGELOG.md) · [Contributing and support](CONTRIBUTING.md) · [Security](SECURITY.md) · [Provenance](docs/PROVENANCE.md) · [Maintainer procedure](docs/RELEASING.md)

## License

QIDI Panel is free software under the [GNU General Public License, version 3 only](LICENSE) (`GPL-3.0-only`). You may use, modify and redistribute the covered code and project materials under those terms. The software comes without warranty.

See [source and asset origins](docs/PROVENANCE.md) for the scope of this license, the AI-assisted development process and external dependencies.
