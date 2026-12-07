"""ctypes wrapper around sim/build/a7c_sim.dll.

The DLL contains the real src/look_ui.c + src/look_menu.c compiled with
A7C_SIM, plus sim/sim_sony.c (fake Sony SDK + kernel channel). This module only
drives it: advance the virtual clock, hold MENU, tap the screen, read the scene.
"""
import ctypes
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB_NAME = {"win32": "a7c_sim.dll",
            "darwin": "a7c_sim.dylib"}.get(sys.platform, "a7c_sim.so")
DLL = ROOT / "sim" / "build" / LIB_NAME
SCENE_CAP = 400_000


def build(force=False):
    cmd = [sys.executable, str(ROOT / "sim" / "build.py")]
    if force:
        cmd.append("--force")
    subprocess.run(cmd, check=True)


class Sim:
    def __init__(self, autobuild=True):
        if not DLL.exists():
            if not autobuild:
                raise FileNotFoundError(DLL)
            build()
        self._d = ctypes.CDLL(str(DLL))
        d = self._d
        d.sim_attach.restype = ctypes.c_int
        d.sim_set_menu.argtypes = [ctypes.c_int]
        d.sim_set_touch.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
        d.sim_tick.argtypes = [ctypes.c_uint]
        d.sim_scene.argtypes = [ctypes.c_char_p, ctypes.c_int]
        d.sim_scene.restype = ctypes.c_int
        # Power / storage. Older builds have no these, so bind them defensively:
        # a stale dylib should degrade to "cold boot unsupported", not crash.
        try:
            d.sim_power_cut.restype = None
            d.sim_format_card.restype = None
            d.sim_sdcard_root.restype = ctypes.c_char_p
            self.has_power = True
        except AttributeError:
            self.has_power = False
        self._buf = ctypes.create_string_buffer(SCENE_CAP)
        self.t = 0
        self.reset()

    def reset(self):
        self._d.sim_init()
        self.t = 0
        self.boot_rc = self._d.sim_attach()
        # The camera has MENU up at boot; one released sample arms the hold.
        self.run(100)

    def run(self, ms, step=16):
        for _ in range(max(1, int(ms // step))):
            self.t += step
            self._d.sim_tick(self.t)

    def menu(self, down):
        self._d.sim_set_menu(1 if down else 0)

    def touch(self, state, x, y):
        """state: 0 none / 5 down / 6 up (the codes the camera reports)."""
        self._d.sim_set_touch(state, int(x), int(y))

    def tap(self, x, y, settle=40):
        self.touch(5, x, y)
        self.run(settle)
        self.touch(6, x, y)
        self.run(settle)

    def drag(self, x0, y0, x1, steps=8, settle=40):
        self.touch(5, x0, y0)
        self.run(settle)
        for i in range(1, steps + 1):
            self.touch(5, x0 + (x1 - x0) * i // steps, y0)
            self.run(settle)
        self.touch(6, x1, y0)
        self.run(settle)

    def scene(self):
        n = self._d.sim_scene(self._buf, SCENE_CAP)
        if n <= 0:
            raise RuntimeError("scene buffer too small")
        return json.loads(self._buf.value.decode("utf-8"))

    def open_overlay(self):
        self.menu(True)
        self.run(2100)
        self.menu(False)
        self.run(60)

    def close_overlay(self):
        self.menu(True)
        self.run(2100)
        self.menu(False)
        self.run(60)

    def wake_touch(self):
        """First tap after opening is eaten: touch_ready is armed by a release."""
        self.tap(320, 240, settle=32)

    # ---------- power ----------

    def power_cut(self):
        """Pull the battery.

        RAM state, open descriptors and the uptime clock all go; the fake SD
        card is left exactly as it is. Follow with reset() to boot again, and
        whatever the overlay wrote through a closed fd is still readable from
        sim/sdcard files. This is the difference between a reload and a cold
        boot -- see the comment above sim_power_cut() in sim_sony.c.
        """
        if not self.has_power:
            raise RuntimeError("this dylib predates power-cut support; rebuild it")
        self._d.sim_power_cut()

    def cold_boot(self):
        """power_cut() then boot -- the full "battery out, battery in" cycle."""
        self.power_cut()
        self.reset()
        return self.boot_rc

    @property
    def sdcard_root(self):
        if not self.has_power:
            return ""
        raw = self._d.sim_sdcard_root()
        return raw.decode("utf-8", "replace") if raw else ""

    def format_card(self):
        """Erase the logging files on the fake card (keeps the directories)."""
        if not self.has_power:
            raise RuntimeError("this dylib predates power-cut support; rebuild it")
        self._d.sim_format_card()
