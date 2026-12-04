"""Regenerate the screenshots the README shows.

    python sim/server.py 8900 &
    python tools/shots.py 8900

Why this exists: the README images are evidence, and evidence that nobody can
regenerate rots. These had rotted twice -- they still showed the 「USB 连着相机」
switch after it was deleted, and three of them were cropped to the camera screen
alone, so a reader saw the overlay but not the thing this repo actually is (a
page with an operation panel beside it).

So every shot here is the FULL page, at one fixed viewport, from the same
sequence a human would do. No cropping, no compositing.
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "assets" / "screenshots"
PORT = sys.argv[1] if len(sys.argv) > 1 else "8900"
URL = f"http://127.0.0.1:{PORT}/"

# 1500x1000 keeps the whole page (camera screen + operation panel) legible at
# the width GitHub renders a README, without shrinking the labels into mush.
VIEWPORT = {"width": 1500, "height": 1000}


def fit_height(pg):
    """Shrink the viewport to the page's actual content height.

    A fixed 1000 px leaves a large black band under the panels, which reads as
    "the page is broken" in a README thumbnail. Measuring is also what keeps
    this right if the operation panel grows a card later.
    """
    h = pg.evaluate("Math.ceil(document.documentElement.scrollHeight)")
    h = max(480, min(h, 1600))
    if abs(pg.viewport_size["height"] - h) > 4:
        pg.set_viewport_size({"width": VIEWPORT["width"], "height": h})
        time.sleep(0.25)
    return h


def shot(pg, name, note):
    fit_height(pg)
    pg.screenshot(path=str(OUT / f"{name}.png"))
    print(f"{name:15s} {note}")


def find_chromium():
    import os

    env = os.environ.get("A7C_CHROME", "")
    if env:
        return env if Path(env).exists() else ""
    roots = [
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ""),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright"),
        str(Path.home() / ".cache" / "ms-playwright"),
    ]
    for root in roots:
        if not root or not Path(root).is_dir():
            continue
        for pat in ("chromium-*/chrome-win64/chrome.exe",
                    "chromium-*/chrome-linux/chrome",
                    "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium"):
            hits = sorted(Path(root).glob(pat), reverse=True)
            if hits:
                return str(hits[0])
    return ""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=find_chromium() or None)
        pg = b.new_page(viewport=VIEWPORT, device_scale_factor=1)
        pg.goto(URL, wait_until="networkidle")

        # Boot runs ~3 s at BOOT_SPEED; wait for the page's own signal, not a sleep.
        pg.wait_for_selector("#boot.hide", state="attached", timeout=30000)
        time.sleep(0.5)
        shot(pg, "01-ready", "gate not passed yet")

        # Gate: shutter -> touch -> long press MENU. Same order as on the body.
        pg.click("#btnShutter"); time.sleep(0.25)
        pg.click("#btnTouch"); time.sleep(0.45)
        shot(pg, "02-gated", "ready, overlay still closed")

        btn = pg.locator("#btnMenu")
        box = btn.bounding_box()
        pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        pg.mouse.down(); time.sleep(2.4); pg.mouse.up()
        time.sleep(0.7)
        shot(pg, "03-no-look", "overlay open, slot 0")

        screen = pg.locator("#screen").bounding_box()
        sx, sy = screen["width"] / 640, screen["height"] / 480

        def tap(x, y, wait=0.4):
            pg.mouse.move(screen["x"] + x * sx, screen["y"] + y * sy)
            pg.mouse.down(); time.sleep(0.06); pg.mouse.up(); time.sleep(wait)

        # Page 3 row 1 = Velvia (slot 13). The row heights come from the scene,
        # not from a hardcoded y, so a layout change moves this with it.
        tap(80, 458 - 458 + 103)          # 上一页 area is y<73; pick first row
        sc = pg.evaluate("fetch('/scene').then(r=>r.json())")
        rows = sorted({round(n["y"] + n["h"] / 2) for n in sc["nodes"]
                       if n["k"] == 2 and n["x"] < 40}, key=int)
        for _ in range(2):                # two pages forward -> page 3
            tap(80, 404)
        time.sleep(0.4)
        tap(80, rows[2])                  # 3rd row on that page
        time.sleep(0.7)
        shot(pg, "04-picked", "a look selected, strength bar lit")

        # Last page: 下一页 until it stops moving (18 looks -> 4 pages, last has 3).
        for _ in range(3):
            tap(80, 404)
        time.sleep(0.6)
        shot(pg, "05-lastpage", "last page, unused rows collapsed")

        # 微调 mode: the five fields, slider on a continuous rail.
        tap(76, 458)
        time.sleep(0.6)
        shot(pg, "06-adjust", "微调 mode, five fields")

        # Strength comparison: three FULL-page shots. Coordinates come from the
        # layout, and the result is read back -- the first version of this used
        # x=210 and x=620, which land in gaps (弱's hot zone ends at 200, the
        # slider starts at 212, the track ends at 566). Both taps did nothing and
        # the shot was labelled "strength 1" while showing 10/10.
        # The slider's hit zone starts at SLIDER_HIT_X0 = 212 (弱's 44 px hot
        # zone ends at 200, and 201..211 belongs to neither), so anything below
        # 212 silently does nothing. Track is 206..566 for values 1..10.
        tap(76, 458)                      # 完成, back to the list
        time.sleep(0.5)
        for name, x, want in (("07-strength-1", 213, 1),
                              ("08-strength-5", 366, 5),
                              ("09-strength-10", 566, 10)):
            tap(x, 458)
            time.sleep(0.6)
            got = pg.evaluate("fetch('/scene').then(r=>r.json()).then(s=>s.menu.strength)")
            if got != want:
                print(f"{name}: WRONG -- strength is {got}, expected {want}", file=sys.stderr)
                b.close()
                return 1
            shot(pg, name, f"strength {got}/10")

        b.close()
    print(f"\nwritten to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
