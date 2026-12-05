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
        d.sim_model.argtypes = [ctypes.c_char_p, ctypes.c_int]
        d.sim_model.restype = ctypes.c_int
        d.sim_set_catalog_count.argtypes = [ctypes.c_int]
        self._buf = ctypes.create_string_buffer(SCENE_CAP)
        self._model = None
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

    def model(self):
        """The look table / group table as look_menu.c sees it right now.

        NOT cached, on purpose. It used to be read once per Sim because the
        table never changed -- but v3.46 gave every look its own three custom
        slots, so a group's row list grows when something is saved. Caching it
        made the suite compare a stale 4-row list against a 5-row strip and call
        that a product bug. The static half is still there (`groups[].base`,
        plus every scalar), so "a group holds at most GROUP_MAX looks" stays
        assertable without depending on what happens to be saved."""
        n = self._d.sim_model(self._buf, SCENE_CAP)
        if n <= 0:
            raise RuntimeError("model buffer too small")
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
