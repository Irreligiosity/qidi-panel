# Dependencies and provenance

The project uses [GPL-3.0-only](../LICENSE) for the code, documentation, fixtures and illustrations to the extent the contributors hold rights in them. Third-party dependencies retain their own terms. This project grants no rights in other projects’ names, marks or firmware.

## Source and asset origins

| Component | Source and review boundary |
| --- | --- |
| `qpanel/` | Python serial client, UI, geometric drawing primitives, state, action guards, image processing and toolpath preview from the local development project. Client code uses a small subset of the documented [TJC drawing](https://wiki.tjc1688.com/commands/xstr.html), [touch](https://wiki.tjc1688.com/variables/sendxy.html) and [volatile speed](https://wiki.tjc1688.com/variables/baud.html) interfaces. No display project, vendor code, extracted fonts or firmware is included. |
| `deploy/` and launchers | Project Python archive builder, Linux manager and Windows scripts. The runtime contains only named Python modules, an entry point and a digest manifest. No SSH identity or machine-specific connection defaults. |
| `bench/` and `tests/` | Project simulator, procedural part geometry, generated PNG data, hand-constructed API responses, miniature text toolpath and test doubles. The screenshots are generated from that code. No printer captures or personal slicer projects. |
| `tools/` and documentation | Project release list and local inspection utility. No scanner, external executables, CI keys or proprietary documentation are bundled. |

The maintainer used OpenAI Codex to develop this project. The initial review covered the original working files, the selected release files and the generated screenshots. It identified no unresolved third-party material in this release. The working directory lacked a complete Git history, and the review cannot establish exclusive ownership of every AI-assisted element.

`qpanel/art.py` draws icons from lines and simple shapes. `bench/fixtures.py` generates the geometry and previews for the simulator. The mixed plate uses those same generated shapes. `tests/test_part_previews.py` creates its own labeled extrusion paths. The runtime projects the active job locally. No personal model or captured toolpath is included. The display’s built-in fonts stay on the device. The names of other display services in the installer are used to detect a busy port.

## License text

The [GNU GPL version 3](https://spdx.org/licenses/GPL-3.0-only.html) text in `LICENSE` is a verbatim copy of the license document distributed as [COPYING](https://github.com/Klipper3d/klipper/blob/master/COPYING). Its notice permits verbatim copying. The selection is version 3 only. Keep the license, notices and corresponding source together when distributing builds. See the [release procedure](RELEASING.md).

## External components

- [Python](https://docs.python.org/3/license.html) and its standard library provide the host runtime. [Tk](https://github.com/tcltk/tk/blob/main/license.terms) is needed for the desktop window. [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE) uses the MIT-CMU license and is required for simulation and optional for printer previews. The simulated screen uses [Pillow’s default scalable face](https://github.com/python-pillow/Pillow/blob/main/src/PIL/ImageFont.py), [Aileron](https://dotcolon.net/fonts/aileron/), marked “No Rights Reserved” by its publisher. No font file is shipped.
- The host supplies [systemd](https://github.com/systemd/systemd/blob/main/LICENSES/README.md) under component-specific terms, a Linux serial driver and shell utilities. The workstation uses [PowerShell](https://github.com/PowerShell/PowerShell/blob/master/LICENSE.txt) under MIT terms and [OpenSSH](https://github.com/openssh/openssh-portable/blob/master/LICENCE) under permissive component licenses.
- [Git](https://github.com/git/git/blob/master/COPYING) uses GPLv2. [Gitleaks](https://github.com/gitleaks/gitleaks/blob/master/LICENSE) and [Ruff](https://github.com/astral-sh/ruff/blob/main/LICENSE) use MIT terms. All three are external development tools. Reassess notices and obligations if bundling any dependency.
- The client uses [Moonraker’s HTTP API](https://moonraker.readthedocs.io/en/stable/external_api/printer/) and [file metadata](https://moonraker.readthedocs.io/en/stable/external_api/file_manager/). [Klipper](https://github.com/Klipper3d/klipper/blob/master/COPYING) and [Moonraker](https://github.com/Arksine/moonraker/blob/master/LICENSE) publish GPLv3 texts. Both are separately installed. No code from either project is intentionally bundled.
- The [QIDI X-Plus 3 repository](https://github.com/QIDITECH/QIDI_PLUS3/blob/main/LICENSE) includes a GPLv3 text. Treat firmware binaries, LCD resources, logos and marks as separate rights questions. None is part of this candidate. Use names only to describe compatibility.
- [FreeDi’s licensing map](https://github.com/Phil1988/FreeDi/blob/master/LICENSING.md) describes a split from version 3.00. Its [PolyForm Shield terms](https://github.com/Phil1988/FreeDi/blob/master/LICENSE.md) restrict competing uses. Its [core terms](https://github.com/Phil1988/FreeDi/blob/master/LICENSE-CORE.md) restrict modification, extraction and redistribution. Some components have their own terms. Earlier releases have different terms. No FreeDi code, layouts, images, icons, fonts or firmware are included.
- [KlipperScreen](https://github.com/KlipperScreen/KlipperScreen/blob/master/LICENSE) and [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer/blob/main/LICENSE.txt) publish AGPLv3 texts. No files from either project are included. The development COLPIC decoder was informed by reading [slicer source](https://github.com/OrcaSlicer/OrcaSlicer/blob/main/src/libslic3r/GCode/Thumbnails.cpp). The decoder and its dedicated fixture are excluded. Any proposal to reintroduce them requires a separate review. Use standard PNG or a toolpath projection.

## Project scope

Maintain this narrow serial client separately. Its factory-page drawing, host deployment and test harness have a different lifecycle from a graphical Linux UI or a full printer image. Propose protocol clarifications or generic fixes upstream only where maintainers want them and the contribution’s origin and licensing have been cleared. Recheck the exact revisions and terms before each release.
