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

Every tap coordinate is read back from /scene rather than hardcoded: the panel
went 152 -> 202 px wide and rows 58 -> 52 px tall, and the hardcoded version of
this file silently clicked empty space for two releases. Geometry now comes from
the same JSON the renderer draws, so a layout change moves the shots with it.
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
        str(Path.home() / "Library" / "Caches" / "ms-playwright"),
    ]
    for root in roots:
        if not root or not Path(root).is_dir():
            continue
        for pat in ("chromium-*/chrome-win64/chrome.exe",
                    "chromium-*/chrome-linux/chrome",
                    "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium",
                    "chromium-*/chrome-mac-x64/Google Chrome for Testing.app"
                    "/Contents/MacOS/Google Chrome for Testing",
                    "chromium-*/chrome-mac-arm64/Google Chrome for Testing.app"
                    "/Contents/MacOS/Google Chrome for Testing"):
            hits = sorted(Path(root).glob(pat), reverse=True)
            if hits:
                return str(hits[0])
    return ""


def scene(pg):
    return pg.evaluate("fetch('/scene').then(r=>r.json())")


def mask_local_paths(pg):
    """Blur the machine-specific path the 项目源码 card shows.

    That field holds an absolute path out of the operator's own volume, e.g.
    /Volumes/<name>/... . It is right to show it in the live page -- it is what
    the build reads -- but it must not end up in a committed screenshot.
    """
    pg.evaluate("""() => {
      const el = document.getElementById('srcPath');
      if (!el) return;
      el.value = '';
      el.placeholder = '…(masked in README shots)';
      const st = document.getElementById('srcState');
      if (st) st.textContent = '已配置';
      const note = document.getElementById('srcNote');
      if (note) note.textContent = '';
    }""")


def shot(pg, name, note):
    fit_height(pg)
    pg.screenshot(path=str(OUT / f"{name}.png"))
    print(f"{name:15s} {note}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=find_chromium() or None)
        pg = b.new_page(viewport=VIEWPORT, device_scale_factor=1)
        pg.goto(URL, wait_until="networkidle")

        # Boot runs ~3 s at BOOT_SPEED; wait for the page's own signal, not a sleep.
        pg.wait_for_selector("#boot.hide", state="attached", timeout=30000)
        time.sleep(0.5)
        mask_local_paths(pg)
        shot(pg, "01-ready", "gate not passed yet")

        # Gate: shutter -> touch -> long press MENU. Same order as on the body.
        pg.click("#btnShutter")
        time.sleep(0.25)
        pg.click("#btnTouch")
        time.sleep(0.45)
        shot(pg, "02-gated", "ready, overlay still closed")

        btn = pg.locator("#btnMenu")
        box = btn.bounding_box()
        pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        pg.mouse.down()
        time.sleep(2.4)
        pg.mouse.up()
        time.sleep(0.7)
        shot(pg, "03-no-look", "overlay open, slot 0")

        # The camera screen is 640x480 logical px; map scene coords onto it.
        screen = pg.locator("#screen").bounding_box()
        sx, sy = screen["width"] / 640, screen["height"] / 480

        def tap(x, y, wait=0.45):
            pg.mouse.move(screen["x"] + x * sx, screen["y"] + y * sy)
            pg.mouse.down()
            time.sleep(0.06)
            pg.mouse.up()
            time.sleep(wait)

        def rows():
            """Row centres on the current page, top to bottom."""
            sc = scene(pg)
            ys = sorted({round(n["y"] + n["h"] / 2) for n in sc["nodes"]
                         if n["k"] == 2 and n["x"] < 40})
            return ys

        def header_buttons():
            """(prev, next) centres, found from the widest k=1 boxes near top/bottom."""
            sc = scene(pg)
            rows_y = [n["y"] for n in sc["nodes"] if n["k"] == 2 and n["x"] < 40]
            top = min(rows_y) if rows_y else 60
            pan = [n for n in sc["nodes"] if n["k"] == 1 and n["w"] > 150]
            bottom = max(n["y"] + n["h"] for n in pan) if pan else 430
            # The strip has a header (组名) above the rows and a footer below.
            head = [n for n in pan if n["y"] + n["h"] <= top]
            foot = [n for n in pan if n["y"] >= top]
            hx = head[0]["x"] + head[0]["w"] / 2 if head else 100
            hy = head[0]["y"] + head[0]["h"] / 2 if head else 30
            fx = foot[0]["x"] + foot[0]["w"] / 4 if foot else 50
            fy = foot[0]["y"] + foot[0]["h"] / 2 if foot else bottom - 20
            return (fx, fy), (hx, hy)

        def footer_zone():
            """(page_readout_centre, adjust_key_centre) from the strip geometry.

            In 列表 mode the card splits 4..72 (page readout) / 76..148 (微调
            key). Read the footer panel's y from the scene so a layout change
            moves these with it, and keep the x halves fixed to that documented
            split rather than guessing.
            """
            sc = scene(pg)
            rows_y = [n["y"] for n in sc["nodes"] if n["k"] == 2 and n["x"] < 40]
            band_top = min(rows_y) if rows_y else 60
            foot = [n for n in sc["nodes"]
                    if n["k"] == 1 and n["w"] > 150 and n["y"] > band_top + 100]
            if foot:
                f = max(foot, key=lambda n: n["y"])
                return 38, 112, f["y"] + f["h"] / 2
            return 38, 112, 404

        page_x, adjust_x, foot_y = footer_zone()

        # Walk two pages forward, then pick the third row on that page.
        for _ in range(2):
            tap(page_x, foot_y)
        time.sleep(0.4)
        ys = rows()
        if len(ys) >= 3:
            tap(90, ys[2])
        time.sleep(0.7)
        shot(pg, "04-picked", "a look selected, strength bar lit")

        # Last page: keep paging until the row labels stop changing.
        seen = None
        for _ in range(8):
            labels = tuple(n["t"] for n in scene(pg)["nodes"]
                           if n["k"] == 2 and n["x"] < 40 and n["t"])
            if labels == seen:
                break
            seen = labels
            tap(page_x, foot_y)
        time.sleep(0.4)
        shot(pg, "05-lastpage", "last page, unused rows collapsed")

        # 微调 mode: the five fields, slider on a continuous rail.
        tap(adjust_x, foot_y)
        time.sleep(0.6)
        sc = scene(pg)
        if sc["menu"]["mode"]:
            shot(pg, "06-adjust", "微调 mode, five fields")
            # Leave adjust mode the same way it was entered.
            tap(adjust_x, foot_y)
            time.sleep(0.5)
        else:
            print("06-adjust: skipped -- strip button did not enter 微调", file=sys.stderr)

        # Strength comparison is deliberately NOT captured. The rail is a
        # continuous control sampled on tick boundaries: the same drag lands on
        # different values from run to run, so the three-shot set was either
        # unreproducible or mislabelled. A screenshot that has to be verified by
        # hand every time is not evidence. The behaviour is covered by
        # sim/scenarios.py instead, which asserts on state rather than pixels.

        b.close()
    print(f"\nwritten to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
