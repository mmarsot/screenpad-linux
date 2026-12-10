"""Tests for the kernel's bl_power polarity: telling the two asus-wmi apart, and
the panel on a kernel with the fixed one (Ubuntu 7.0.0-45 and later), where
bl_power 0 lights it and 4 darkens it; no root and no hardware.

The older kernels' polarity is what test_screenpad.py and test_screenpad_panel.py
run against.

Run with: python3 -m unittest discover -s tests"""

import contextlib
import gzip
import io
import lzma
import os
import subprocess

from screenpad_support import FIXED_MODULE, LEGACY_MODULE, MODULE_PATH, RELEASE, Base, tsb_edid

from screenpad_display.common import RELIGHT_GAP
from screenpad_display.polarity import FIXED, LEGACY, detect, polarity

BL = "sys/class/backlight/asus_screenpad/"


class DetectTests(Base):
    def put(self, name, data):
        """Install asus-wmi as `name` under the running kernel's modules, replacing the plain one."""
        os.unlink(self.sys.p(MODULE_PATH))
        path = self.sys.p(os.path.dirname(MODULE_PATH), name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_the_warning_only_the_fixed_module_has_tells_them_apart(self):
        for module, expected in ((LEGACY_MODULE, LEGACY), (FIXED_MODULE, FIXED)):
            with self.subTest(expected=expected):
                self.make()
                self.sys.write(MODULE_PATH, module)
                self.assertEqual(detect(self.env).name, expected)

    def test_compressed_modules(self):
        for ext, pack in ((".xz", lzma.compress), (".gz", gzip.compress)):
            for module, expected in ((LEGACY_MODULE, LEGACY), (FIXED_MODULE, FIXED)):
                with self.subTest(ext=ext, expected=expected):
                    self.make()
                    self.put("asus-wmi.ko" + ext, pack(module.encode()))
                    self.assertEqual(detect(self.env).name, expected)

    def test_a_zst_module_is_read_with_zstd(self):
        for module, expected in ((LEGACY_MODULE, LEGACY), (FIXED_MODULE, FIXED)):
            with self.subTest(expected=expected):
                self.make()
                path = self.put("asus-wmi.ko.zst", b"compressed")
                seen: list[list[str]] = []

                def capture(argv, seen=seen, module=module):
                    seen.append(argv)
                    return module.encode()

                self.env.capture = capture
                self.assertEqual(detect(self.env).name, expected)
                self.assertEqual(seen, [["zstd", "-dc", path]])

    def test_a_module_outside_the_usual_place_is_found(self):
        self.make()
        os.unlink(self.sys.p(MODULE_PATH))
        self.sys.write("lib/modules/%s/updates/dkms/asus-wmi.ko" % RELEASE, FIXED_MODULE)
        self.assertEqual(detect(self.env).name, FIXED)

    def test_only_the_running_kernels_module_counts(self):
        self.make()  # legacy for the running release
        self.sys.write("lib/modules/7.0.0-99-generic/kernel/drivers/platform/x86/asus-wmi.ko", FIXED_MODULE)
        self.assertEqual(detect(self.env).name, LEGACY)

    def test_an_unreadable_module_assumes_the_fixed_polarity_and_says_so(self):
        def failing(argv):
            raise subprocess.CalledProcessError(1, argv)

        def missing(argv):
            raise FileNotFoundError(2, "No such file or directory", argv[0])

        # (name, module file to install, how zstd behaves)
        for name, module, capture in (
            ("no module", None, None),
            ("zstd fails", "asus-wmi.ko.zst", failing),
            ("no zstd", "asus-wmi.ko.zst", missing),
            ("bad xz", "asus-wmi.ko.xz", None),
        ):
            with self.subTest(name):
                self.make()
                if module is None:
                    os.unlink(self.sys.p(MODULE_PATH))
                else:
                    self.put(module, b"not a module")
                if capture:
                    self.env.capture = capture
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    pol = detect(self.env)
                self.assertEqual(pol.name, FIXED)
                self.assertIn("assuming the fixed bl_power polarity", err.getvalue())

    def test_it_is_found_once_per_command(self):
        self.make()
        self.put("asus-wmi.ko.zst", b"x")
        calls: list[list[str]] = []

        def capture(argv):
            calls.append(argv)
            return FIXED_MODULE.encode()

        self.env.capture = capture
        self.assertIs(polarity(self.env), polarity(self.env))
        self.run_cli("status")
        self.assertEqual(len(calls), 1)

    def test_the_polarity_command_tells_the_touch_bar(self):
        for fixed, line in ((False, "lit=4 dark=0 kernel=legacy"), (True, "lit=0 dark=4 kernel=fixed")):
            with self.subTest(fixed=fixed):
                self.make(fixed=fixed, euid=1000)
                code, out, err = self.run_cli("polarity")
                self.assertEqual((code, out.strip()), (0, line), err)

    def test_status_shows_it(self):
        for fixed, line in ((False, "legacy (bl_power 4 lit, 0 dark)"), (True, "fixed (bl_power 0 lit, 4 dark)")):
            with self.subTest(fixed=fixed):
                self.make(fixed=fixed)
                self.assertIn("polarity:   " + line, self.run_cli("status")[1])


class FixedPanelTests(Base):
    """On the fixed kernel on/replug end at bl_power 0 and off at 4, from either start."""

    STATES = ("0", "4")

    def start(self, bl_power, lockdown="integrity", **kw):
        s = self.make(lockdown=lockdown, fixed=True, **kw)
        os.makedirs(s.p("var/lib/screenpad"))
        with open(s.p("var/lib/screenpad/edid.bin"), "wb") as f:
            f.write(tsb_edid())
        with open(s.p("sys/class/drm/card0-HDMI-A-2/edid"), "wb") as f:
            f.write(tsb_edid())
        s.write(BL + "bl_power", bl_power)
        self.wmi.lit = bl_power == "0"
        return s

    def bl_power(self):
        return self.sys.read(BL + "bl_power")

    def assert_lit(self):
        self.assertTrue(self.wmi.lit)
        self.assertEqual(self.bl_power(), b"0")
        self.assertEqual(self.wmi.calls[-1], ("ON", True))  # while a compositor drives the output

    def assert_dark(self):
        self.assertFalse(self.wmi.lit)
        self.assertEqual(self.bl_power(), b"4")
        self.assertNotIn("ON", [c for c, _ in self.wmi.calls[-1:]])

    def test_on_ends_lit_from_either_state(self):
        for lockdown in ("integrity", None):
            for state in self.STATES:
                with self.subTest(state=state, lockdown=lockdown):
                    self.start(state, lockdown=lockdown)
                    code, _, err = self.run_cli("on")
                    self.assertEqual(code, 0, err)
                    self.assert_lit()
                    self.assertTrue(os.path.exists(self.sys.p("run/screenpad/active")))

    def test_replug_ends_lit_from_either_state(self):
        for state in self.STATES:
            with self.subTest(state=state):
                s = self.start(state)
                s.write("run/screenpad/active", "")
                code, _, err = self.run_cli("replug", "--if-active")
                self.assertEqual(code, 0, err)
                self.assert_lit()

    def test_off_ends_dark_from_either_state(self):
        for state in self.STATES:
            with self.subTest(state=state):
                self.start(state)
                code, _, err = self.run_cli("off")
                self.assertEqual(code, 0, err)
                self.assert_dark()

    def test_light_goes_dark_then_lit_and_dark_is_one_write(self):
        s = self.start("0", euid=1000)
        s.write("run/screenpad/active", "")
        s.write("sys/class/drm/card0-HDMI-A-2/status", "on")
        code, _, err = self.run_cli("dark")
        self.assertEqual(code, 0, err)
        self.assert_dark()
        # Only bl_power: a brightness write is not what darkens it here.
        self.assertEqual(s.read(BL + "brightness"), b"255")
        self.assertEqual([c for c, _ in self.wmi.calls], ["OFF"])
        self.assertEqual(self.time.sleeps, [])
        # Lighting a dark panel needs no time to power down first.
        self.assertEqual(self.run_cli("light")[0], 0)
        self.assertTrue(self.wmi.lit)
        self.assertEqual(self.bl_power(), b"0")
        self.assertEqual([c for c, _ in self.wmi.calls], ["OFF", "ON"])
        self.assertEqual(self.time.sleeps, [])
        # A lit one is switched off, given the gap, and switched on: a bl_power 0 write alone
        # sends nothing, the backlight core skipping an unchanged value.
        self.assertEqual(self.run_cli("light")[0], 0)
        self.assertTrue(self.wmi.lit)
        self.assertEqual(self.bl_power(), b"0")
        self.assertEqual([c for c, _ in self.wmi.calls], ["OFF", "ON", "OFF", "ON"])
        self.assertEqual(self.time.sleeps, [RELIGHT_GAP])
        self.assertEqual(s.read("sys/class/drm/card0-HDMI-A-2/status"), b"on")
        self.assertTrue(os.path.exists(s.p("run/screenpad/active")))

    def test_light_needs_the_screenpad_on_and_neither_needs_root(self):
        s = self.start("4", euid=1000)
        code, _, err = self.run_cli("light")
        self.assertEqual(code, 1)
        self.assertIn("'screenpad on' first", err)
        s.write("run/screenpad/active", "")
        self.assertEqual(self.run_cli("light")[0], 0)
        self.assertEqual(self.run_cli("dark")[0], 0)

    def test_replug_keep_dark_keeps_a_darkened_panel_dark(self):
        for lockdown in ("integrity", None):
            with self.subTest(lockdown=lockdown):
                s = self.start("4", lockdown=lockdown)
                self.assertEqual(self.run_cli("on")[0], 0)
                self.assert_lit()
                # Lit: relit, whatever --keep-dark says.
                self.assertEqual(self.run_cli("replug", "--if-active", "--keep-dark")[0], 0)
                self.assert_lit()
                self.assertEqual(self.run_cli("dark")[0], 0)
                code, _, err = self.run_cli("replug", "--if-active", "--keep-dark")
                self.assertEqual(code, 0, err)
                self.assertIn("kept dark", err)
                self.assert_dark()
                self.assertEqual(s.read("sys/class/drm/card0-HDMI-A-2/status"), b"on")
                # Without --keep-dark a dark panel is lit again.
                self.assertEqual(self.run_cli("replug", "--if-active")[0], 0)
                self.assert_lit()

    def test_on_waits_for_the_compositor_and_lights_last(self):
        self.start("4", compositor_delay=3)
        code, _, err = self.run_cli("on")
        self.assertEqual(code, 0, err)
        self.assert_lit()
        self.assertGreaterEqual(self.time.now, 3)
        self.assertNotIn("not enabled", err)

    def test_on_lights_anyway_without_a_compositor(self):
        self.start("0", compositor_delay=None)
        code, _, err = self.run_cli("on", "--wait", "4")
        self.assertEqual(code, 0, err)
        self.assertIn("card0-HDMI-A-2 is still not enabled by a compositor", err)
        self.assertEqual(self.wmi.calls[-1], ("ON", False))
        self.assertEqual(self.bl_power(), b"0")

    def test_relight_gap_option(self):
        self.start("0")
        self.assertEqual(self.run_cli("on", "--relight-gap", "2.5")[0], 0)
        self.assertEqual(self.time.sleeps, [2.5])
        self.assert_lit()

    def test_a_first_capture_lights_the_panel_for_the_ddc_read(self):
        # No saved EDID: the bridge answers DDC only while the panel is lit.
        s = self.start("4")
        os.unlink(s.p("var/lib/screenpad/edid.bin"))
        code, _, err = self.run_cli("on")
        self.assertEqual(code, 0, err)
        self.assertTrue(self.lit_at_read and all(self.lit_at_read))
        self.assert_lit()
