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


def _select_any_look():
    """Open the overlay, tap a real look row, return the resulting slot.

    Coordinates come out of the scene's own node list, so a layout change moves
    the target instead of invalidating it. Only rows are candidates: the group
    key sits at the very top and the paging key / card sit below the rows, and
    tapping either of those would leave slot == 0 and prove nothing.

    Retried, because opening the overlay is a 2 s HOLD measured against the
    server's own virtual clock: a machine that starves the tick loop for a
    moment can end the hold short of 2000 ms and the panel never opens. That
    showed up as two failures in the same run (the selection and the LUT check
    downstream of it) once in a while -- the classic flaky gate, which is worse
    than a missing one because it teaches people to re-run instead of read.
    Three attempts, then a message that says the hold itself failed.
    """
    for attempt in range(3):
        if attempt:
            time.sleep(0.6)
        slot = _open_and_tap_a_row()
        if slot > 0:
            return slot
    return 0


def _open_and_tap_a_row():
    api("/event", {"type": "reset"})
    api("/event", {"type": "menu", "down": True})
    time.sleep(2.15)                     # the hold needs 2000 ms of virtual clock
    api("/event", {"type": "menu", "down": False})
    sc = api("/scene")
    if not sc.get("menu", {}).get("visible"):
        return 0                          # the hold did not register
    labels = [n for n in sc.get("nodes", []) if n.get("k") == 2 and n.get("t")]
    if not labels:
        return 0
    card_y = max(n["y"] for n in labels)          # the mode card is the bottom band
    # Rows: labels that sit clearly below the top key and above the card, and
    # are the widest band of the strip. y step is uniform, so take the first
    # two candidates that are at least a row height apart.
    rows = sorted((n for n in labels
                   if 55 < n["y"] < card_y - 40 and n.get("x", 0) < 160),
                  key=lambda n: n["y"])
    for n in rows:
        x, y = n["x"] + n["w"] / 2, n["y"] + n["h"] / 2
        api("/event", {"type": "down", "x": round(x), "y": round(y)})
        api("/event", {"type": "up", "x": round(x), "y": round(y)})
        got = api("/scene")["slot"]
        if got > 0:
            return got
    return 0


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
    #
    # The slot is *read back*, not aimed at. This block used to tap hard-coded
    # pixels for "the 13th look" and assert slot == 13; when v3.62 moved the
    # strip those taps landed on a different row and the case failed with
    # "slot=16" -- a product that was working, measured with a map that no
    # longer matched the terrain. What the wiring actually promises is "a .cube
    # named after the active slot takes over that slot", so the test asks the
    # scene which slot is active and names the file after that.
    try:
        api("/scene")
    except Exception:
        print("[SKIP ] 服务器未运行，跳过 /lut 接线检查（python sim/server.py 8900）")
    else:
        # Self-contained precondition. /kernel/catalog exists so a case can
        # pretend the boot loader failed; that means a leftover count from
        # another tool can make THIS file fail for a reason that has nothing to
        # do with LUTs. A gate that can be poisoned by ambient state is a gate
        # that will be ignored, so the empty-catalogue state is cleared first.
        api("/kernel/catalog", {"count": 18})
        slot = _select_any_look()
        check("能选中一个 look（slot > 0）", slot > 0, f"slot={slot}")
        target = LUT_DIR / f"{slot:02d}.cube"
        shutil.copy(LUT_DIR / "velvia_demo.cube", target)
        try:
            api("/lut/reload", {})
            sc = api("/scene")
            check(f"放入 {target.name} 后 slot {slot} 走真 LUT",
                  sc["slot"] == slot and sc["lut"]["mode"] == "cube", str(sc["lut"]))
        finally:
            target.unlink(missing_ok=True)
            api("/lut/reload", {})
        sc = api("/scene")
        check("移除后回到近似色阶", sc["lut"]["mode"] == "approx", str(sc["lut"]))

    print(f"\n{'PASS' if not fails else f'{fails} FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
