---
name: display
description: Load before changing the display CLI - screenpad.py and the screenpad_display package (the EDID checksum fix and capture, NVIDIA card, connector, DDC and debugfs discovery, the asus_screenpad backlight light/darken sequence, kernel lockdown and drm.edid_firmware, the active flag, status, the grub subcommand) or its tests (tests/test_screenpad*.py).
---

# Display CLI

Owning files: `screenpad_display/`, one module per concern, and `screenpad.py`, the launcher that runs its `cli.main()`. Installed as `/usr/local/lib/screenpad/`, with `/usr/local/sbin/screenpad` a link to `screenpad.py` there, and run as root by `screenpad.service` (`on --wait 30` at boot, `off` at stop) and the resume hook `systemd/screenpad-sleep` (`replug --if-active --keep-dark`), and as the user by the touch bar (`light`, `dark`, for Fn+F6); see the [install](../install/SKILL.md) skill. The modules (map in [docs/development.md](../../../docs/development.md#layout)): `common` (paths, constants, errors), `edid`, `system` (`Env`, file and sysfs access), `lockdown`, `discovery`, `polarity`, `actions`, `commands`, `grub`, `cli`. New code goes in the module of its concern; the imports go one way, `common` at the bottom and `cli` on top.

Read first:

- [docs/display.md](../../../docs/display.md): how the panel is lit, every command, Secure Boot, the manual rollback. It owns the explanation; keep it in step with the code.
- [README.md](../../../README.md#supported-hardware-and-what-was-tested): what was tested on the hardware and what only by unit tests.

## Rules

- **One machine only**: every command starts with `check_dmi` against `SUPPORTED_DMI` (the UX480FD). Adding a model means its DMI id plus checking the connector, the EDID and the WMI calls on that hardware; `install.sh` has its own `PRODUCT` check to change with it.
- **All filesystem access and side effects go through `Env`** (`env.path()` under `root`, `sleep`, `euid`, `i2c_read`, `clock`, `run`), so the tests can run on a fake sysfs, debugfs, procfs and `/etc` tree. Never read or write an absolute path directly. Attribute writes are `system.write_attr(...)`, called through the module (never imported by name), so the panel tests replace it with a fake asus-wmi in one place.
- **What `bl_power` means depends on the kernel** (`polarity.py`, [docs/display.md](../../../docs/display.md#which-kernel-the-bl_power-polarity)): Ubuntu 7.0.0-45 and later swapped 0 and 4. Never write or compare a literal `bl_power` value: ask `polarity(env)` (`lit`, `dark`; one detection per `Env`, from the string `Invalid screenpad backlight power state` that only the fixed running kernel's asus-wmi.ko (plain or zstd, under `/lib/modules/<release>/kernel/drivers/platform/x86/`) has, the fixed polarity if it cannot be read) and use `is_dark(env)`. Legacy: `light()` darkens first (a `LIGHT` write, so `bl_power` 0 and a `brightness` rewrite), waits, then writes 4 (`SCREENPAD_POWER=0`, the picture); any later `brightness` write darkens it. Fixed: `light()` writes 4, waits, writes 0; `darken()` writes 4 only. The comments above `darken()` and the doc explain why; a change to a sequence needs the panel tests for it (`test_screenpad_panel.py` legacy, `test_screenpad_polarity.py` fixed) from every starting state.
- **Lockdown changes the EDID path**: without lockdown the EDID goes through debugfs `edid_override`; in lockdown (Secure Boot) through `drm.edid_firmware` and `/lib/firmware/screenpad/edid.bin`. Both paths are tested; only the lockdown one was checked on the hardware.
- **`on` and `replug` end lit, `off` and `dark` end dark**, and `on`/`off` create and remove `/run/screenpad/active`, which the touch bar daemon watches. `light` and `dark` only light or darken (`light` refuses without the active flag) and leave the connector, the EDID and the flag alone. `replug --keep-dark` ends dark instead when `bl_power` read its dark value before it started (only `dark` leaves that while active), so Fn+F6's choice survives a resume; the touch bar learns which value is lit from `screenpad polarity` (`lit=0 dark=4 kernel=fixed`), which any change to that output must keep.
- **Root, except `light` and `dark`**: those call no `require_root`, because the udev rule `udev/70-screenpad-backlight.rules` lets group `input` write the two backlight attributes; a refused write names that rule (`panel_access`). Every other command that writes stays root-only.
- **GRUB is edited only by `screenpad grub apply|remove`**, never by `install.sh`; `remove` after `apply` gives back the original file, and `show` prints the change without making it.
- Errors are one-line messages: raise `ScreenpadError` (`Unsupported` for a refused machine); `main()` prints them and exits 1, or 2 for `Unsupported`.

## Tests

- `tests/test_screenpad.py` covers checksums, DMI refusal, discovery, the exact writes `on`, `off` and `replug` make on unlocked and locked-down kernels, and the command line; `test_screenpad_panel.py` lockdown, the panel through a fake asus-wmi and compositor (`light`, `dark` and `replug --keep-dark` among them) on the older polarity, and the DDC retry; `test_screenpad_polarity.py` the detection and the same panel on the fixed kernel; `test_screenpad_grub.py` `grub`. They share `tests/screenpad_support.py` (`FakeSys`, `FakeAsusWmi` with `fixed=`, `FakeClock`, `Base.make(fixed=...)`, which installs the matching `asus-wmi.ko` under the fake root). No root or hardware. `install.sh` has its own tests (the [install](../install/SKILL.md) skill).
- [docs/development.md](../../../docs/development.md#tests) lists what they cover; keep it in step.
