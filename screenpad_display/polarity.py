"""Which way the running kernel's asus-wmi maps bl_power to the ScreenPad.

Ubuntu 7.0.0-45 and later (upstream commits "asus-wmi: fix unclear usage of
bd->props.power" and "fix screenpad power state detection") swapped what
bl_power 0 and 4 do. The kernels before them, and any 7.x without the fix,
are the legacy polarity this tool was written for; the others are the fixed
one:

legacy  bl_power 0 darkens (and so does any brightness write), 4 shows the
        picture once the firmware reports powered; see light().
fixed   bl_power 0 shows the picture, 4 darkens; nothing else is needed.

The fixed asus-wmi.ko is the only one with the string MARKER, the warning it
prints for a bl_power value that is neither 0 nor 4, so the module installed
for the running kernel tells them apart without touching the panel. The
touch bar reads the answer with 'screenpad polarity'.
"""

import gzip
import lzma
import os
import subprocess
from dataclasses import dataclass

from .common import BACKLIGHT, log
from .system import read_bytes, read_text

MARKER = b"Invalid screenpad backlight power state"
MODULE_DIR = "lib/modules"
MODULE_NAME = "asus-wmi.ko"
# Where Ubuntu and Debian put it, tried before searching the whole tree.
MODULE_PATH = "kernel/drivers/platform/x86/" + MODULE_NAME

LEGACY = "legacy"
FIXED = "fixed"


@dataclass(frozen=True)
class Polarity:
    name: str
    lit: str  # what bl_power reads after 'light', 'on' and 'replug'
    dark: str  # and after 'dark' and 'off'


POLARITIES = {
    LEGACY: Polarity(LEGACY, lit="4", dark="0"),
    FIXED: Polarity(FIXED, lit="0", dark="4"),
}


def module_files(env, release):
    root = env.path(MODULE_DIR, release)
    found = [os.path.join(root, MODULE_PATH + ext) for ext in ("", ".zst", ".xz", ".gz")]
    found = [p for p in found if os.path.isfile(p)]
    if found:
        return found
    for base, _dirs, names in os.walk(root):
        found += [os.path.join(base, n) for n in sorted(names) if n.startswith(MODULE_NAME)]
    return found


def module_bytes(env, path):
    """The module's contents, decompressed."""
    if path.endswith(".zst"):
        return env.capture(["zstd", "-dc", path])
    data = read_bytes(path)
    if data is None:
        raise OSError("cannot read %s" % path)
    if path.endswith(".xz"):
        return lzma.decompress(data)
    if path.endswith(".gz"):
        return gzip.decompress(data)
    return data


def detect(env):
    """The polarity of the running kernel's asus-wmi; the fixed one if it cannot be told."""
    release = env.release
    errors = []
    for path in module_files(env, release):
        try:
            data = module_bytes(env, path)
        except (OSError, ValueError, EOFError, lzma.LZMAError, subprocess.CalledProcessError) as e:
            errors.append("%s: %s" % (path, e))
            continue
        return POLARITIES[FIXED if MARKER in data else LEGACY]
    log(
        "cannot read asus-wmi for kernel %s (%s); assuming the fixed bl_power polarity"
        % (release, "; ".join(errors) or "no module found")
    )
    return POLARITIES[FIXED]


def polarity(env):
    """detect(), once per command."""
    if env.polarity is None:
        env.polarity = detect(env)
    return env.polarity


def is_dark(env):
    return read_text(env.path(BACKLIGHT, "bl_power")) == polarity(env).dark
