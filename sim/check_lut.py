"""Correctness check for the real .cube LUT path (sim/cube.py).

    python sim/check_lut.py

The point of this file: "real filter" must mean *exact*, not "looks about
right". Three properties are asserted:

  1. an identity LUT returns the input pixel-for-pixel (proves the trilinear
     interpolation and the [b, g, r] index order are right);
  2. a known constant LUT returns that constant everywhere (proves clamping
     and out-of-range handling);
  3. dropping <slot>.cube into sim/lut/ makes the server report mode="cube"
     for that slot, and removing it goes back to "approx".

If any of these pass while the picture is wrong, the preview would lie about
what the camera does -- which is the one thing this simulator must not do.
"""
import json
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import cube as cube_mod        # noqa: E402
import render                  # noqa: E402

OUT = HERE / "build"
LUT_DIR = HERE.parent / "lut"   # <repo>/lut, same place the README points at
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8900
BASE_URL = f"http://127.0.0.1:{PORT}"


def api(path, data=None):
    req = urllib.request.Request(
        BASE_URL + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=15))


def write_cube(path, size, fn):
    lines = [f"LUT_3D_SIZE {size}"]
    for b in range(size):
        for g in range(size):
            for r in range(size):
                v = fn(r / (size - 1), g / (size - 1), b / (size - 1))
                lines.append(f"{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    fails = 0

    def check(label, ok, detail=""):
        nonlocal fails
        print(f"[{'OK   ' if ok else 'FAIL '}] {label}" + (f"  -> {detail}" if detail and not ok else ""))
        if not ok:
            fails += 1

    photo = render.cover(Image.open(HERE.parent / "assets" / "viewfinder.jpg"))
    small = photo.resize((240, 180))

    # ---- 1. identity ----
    ident = LUT_DIR / "identity.cube"
    if not ident.exists():
        write_cube(ident, 33, lambda r, g, b: (r, g, b))
    lut = cube_mod.CubeLUT.load(ident)
    out = lut.apply(small)
    a = np.asarray(small, dtype=np.int16)
    b = np.asarray(out, dtype=np.int16)
    err = np.abs(a - b)
    check(f"身份 LUT 逐像素还原（最大误差 {err.max()} 级）", err.max() <= 1,
          f"max={err.max()}")
    check("身份 LUT 的平均误差 < 0.2 级", err.mean() < 0.2, f"mean={err.mean():.3f}")

    # ---- 2. constant LUT -> constant output ----
    const = OUT / "_const.cube"
    OUT.mkdir(parents=True, exist_ok=True)
    write_cube(const, 17, lambda r, g, b: (0.25, 0.5, 0.75))
    lutc = cube_mod.CubeLUT.load(const)
    outc = np.asarray(lutc.apply(small), dtype=np.int16)
    want = np.array([round(0.25 * 255), round(0.5 * 255), round(0.75 * 255)])
    okc = np.all(np.abs(outc - want) <= 1)
    check(f"常量 LUT 输出全图一致 {tuple(want)}", okc, f"got {outc.reshape(-1,3)[0]}")
    const.unlink(missing_ok=True)

    # ---- 3. strength blend goes from untouched to full ----
    lutv = cube_mod.CubeLUT.load(LUT_DIR / "velvia_demo.cube")
    full = np.asarray(lutv.apply(small), dtype=np.float32)
    zero = np.asarray(lutv.apply(small, strength=0.0), dtype=np.float32)
    check("strength=0 等于原图", np.abs(zero - np.asarray(small, np.float32)).max() <= 1,
          f"max={np.abs(zero - np.asarray(small, np.float32)).max():.0f}")
    check("strength=1 等于满档", np.abs(np.asarray(lutv.apply(small, 1.0), np.float32) - full).max() == 0)

    # ---- 4. server picks the .cube up and lets it go again ----
    try:
        api("/scene")
    except Exception:
        print("[SKIP ] 服务器未运行，跳过 /lut 接线检查（python sim/server.py 8900）")
    else:
        target = LUT_DIR / "13.cube"
        shutil.copy(LUT_DIR / "velvia_demo.cube", target)
        try:
            api("/lut/reload", {})
            api("/event", {"type": "reset"})
            api("/event", {"type": "menu", "down": True})
            time.sleep(2.15)                     # the hold needs 2000 ms of virtual clock
            api("/event", {"type": "menu", "down": False})
            for _ in range(2):
                api("/event", {"type": "down", "x": 88, "y": 390})
                api("/event", {"type": "up", "x": 88, "y": 390})
            for _ in range(2):
                api("/event", {"type": "down", "x": 80, "y": 221})
                api("/event", {"type": "up", "x": 80, "y": 221})
            sc = api("/scene")
            check(f"放入 13.cube 后 slot 13 走真 LUT（slot={sc['slot']}）",
                  sc["slot"] == 13 and sc["lut"]["mode"] == "cube", str(sc["lut"]))
        finally:
            target.unlink(missing_ok=True)
            api("/lut/reload", {})
        sc = api("/scene")
        check("移除后回到近似色阶", sc["lut"]["mode"] == "approx", str(sc["lut"]))

    print(f"\n{'PASS' if not fails else f'{fails} FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
