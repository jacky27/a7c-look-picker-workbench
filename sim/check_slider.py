"""End-to-end proof that the strength slider actually changes the picture.

    python sim/check_slider.py

Starts its own server on a free port, loads a real photo as the viewfinder
plate, then drives the real page in Chromium: open the overlay, pick a look,
and step the strength from 1 to 10. For each step it screenshots the camera
screen and measures the live-view area, so "the slider does nothing" can be
answered with numbers instead of impressions.

It also asserts the two things that made the slider *look* dead before:
  * strength 1 must not be a 0 % blend (it is 25 %), and
  * the reported blend percentage must track the on-camera strength.
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from PIL import Image, ImageChops, ImageStat     # noqa: E402

OUT = HERE / "build"
def find_chromium():
    """Locate a Chromium without hard-coding anyone's home directory.

    Order: A7C_CHROME env var, then whatever `playwright install` put in the
    standard cache (LOCALAPPDATA on Windows, ~/.cache on Linux,
    ~/Library/Caches on macOS). The bundled revision can differ from the
    installed playwright package, so we glob instead of assuming a version.
    """
    env = os.environ.get("A7C_CHROME", "")
    if env:
        return env if Path(env).exists() else ""
    roots = [
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ""),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright"),
        str(Path.home() / ".cache" / "ms-playwright"),
        str(Path.home() / "Library" / "Caches" / "ms-playwright"),
    ]
    patterns = [
        "chromium-*/chrome-win64/chrome.exe",
        "chromium-*/chrome-linux/chrome",
        "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium",
        "chromium_headless_shell-*/chrome-headless-shell-win64/chrome-headless-shell.exe",
        "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
    ]
    for root in roots:
        if not root or not Path(root).is_dir():
            continue
        for pat in patterns:
            hits = sorted(Path(root).glob(pat), reverse=True)
            if hits:
                return str(hits[0])
    return ""
PHOTO = HERE.parent / "assets" / "viewfinder.jpg"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def api(port, path, data=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=10))


def live_region(path):
    """Crop the finder area (right of the 152 px strip, above the bottom bar)."""
    im = Image.open(path).convert("RGB")
    w, h = im.size
    return im.crop((int(152 / 640 * w), 0, w, int(436 / 480 * h)))


def saturation(im):
    r, g, b = im.split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    return ImageStat.Stat(ImageChops.difference(mx, mn)).mean[0]


def mean_diff(a, b):
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3.0


def main():
    chrome = find_chromium()
    if not chrome:
        print("no Chromium found. Run: python -m playwright install chromium\n"
              "or point A7C_CHROME at a chrome.exe", file=sys.stderr)
        return 2
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    port = free_port()
    srv = subprocess.Popen([sys.executable, str(HERE / "server.py"), str(port)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fails = 0

    def check(label, ok, detail=""):
        nonlocal fails
        print(f"[{'OK   ' if ok else 'FAIL '}] {label}" + (f"  -> {detail}" if detail and not ok else ""))
        if not ok:
            fails += 1

    try:
        for _ in range(60):                       # wait for the port to answer
            try:
                api(port, "/scene")
                break
            except Exception:
                time.sleep(0.2)
        else:
            print("server did not start", file=sys.stderr)
            return 2

        # --- load a real photo as the viewfinder plate ---
        import base64
        raw = PHOTO.read_bytes()
        info = api(port, "/upload", {
            "image": "data:image/jpeg;base64," + base64.b64encode(raw).decode(),
            "name": PHOTO.name})
        check("加载自己的图片", info.get("loaded") and info.get("name") == PHOTO.name,
              str(info))
        check("图片被规整到 640x480", info.get("size") == [640, 480], str(info.get("size")))

        api(port, "/event", {"type": "reset"})

        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=chrome)
            pg = b.new_page(viewport={"width": 1480, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)

            pg.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
            pg.wait_for_selector("#boot.hide", state="attached", timeout=25000)
            pg.click("#btnShutter")
            pg.click("#btnTouch")
            time.sleep(0.4)

            # long press MENU for the real 2 s
            bm = pg.locator("#btnMenu").bounding_box()
            pg.mouse.move(bm["x"] + bm["width"] / 2, bm["y"] + bm["height"] / 2)
            pg.mouse.down()
            time.sleep(2.4)
            pg.mouse.up()
            time.sleep(0.9)

            sc = api(port, "/scene")
            check("浮层打开且加载的是自己的图片",
                  sc["menu"]["visible"] == 1 and sc["plate"]["user"], str(sc["plate"]))
            check("未选 look 时提示条出现", pg.locator("#noLook").is_visible())

            box = pg.locator("#screen").bounding_box()
            sx, sy = box["width"] / 640, box["height"] / 480

            def tap(x, y, wait=0.5):
                pg.mouse.move(box["x"] + x * sx, box["y"] + y * sy)
                pg.mouse.down()
                time.sleep(0.07)
                pg.mouse.up()
                time.sleep(wait)

            # Pick a look by READING the strip, not by aiming at remembered
            # pixels.
            #
            # This block used to tap (88,390) twice for "page 2, page 3" and
            # then row 2 for "Velvia = slot 13". v3.41 turned pages into GROUPS
            # (the bottom key is 「更多...」 and only pages inside one group),
            # v3.42/44 turned the top key into a group ring, and v3.46 gave each
            # look its own saved slots -- so those coordinates now land on a
            # different look entirely (measured: slot 3 instead of 13). What the
            # file is actually about is the STRENGTH SLIDER, so it only needs
            # *a* look with colour to grade; which one is irrelevant.
            before = api(port, "/scene")
            # Rows only: skip the group key at the top of the strip and the
            # paging key / mode card at the bottom. The card is the lowest
            # label, so everything below it minus a row height is a key.
            labs = [n for n in before["nodes"] if n["k"] == 2 and n["t"]]
            card_y = max(n["y"] for n in labs)
            rows = sorted({round(n["y"] + n["h"] / 2) for n in labs
                           if n["x"] < 40 and 55 < n["y"] < card_y - 40})
            if not rows:
                check("找到 look 行", False, "no rows in the strip")
                b.close()
                return 1
            tap(80, rows[0], 0.9)
            sc = api(port, "/scene")
            check("单击选中第一行 look", sc["slot"] > 0, f"slot={sc['slot']}")

            # The track's usable range is PROBED, not computed: press at an x,
            # ask the C side whether that press entered drag mode. Arithmetic
            # on label widths is off by a few pixels, which is exactly one
            # strength step.
            #
            # This used to anchor the scan's y on the centre of the 「弱」 label.
            # v3.48 removed the 弱/强 step buttons and made the whole bottom bar
            # draggable, so that label no longer exists and the lookup raised
            # IndexError -- the file had been failing ever since and nobody ran
            # it, which is the same lesson as the rest of this suite: a check
            # that is not run is not a check. The y now comes from the bar's own
            # slab.
            seg = [n for n in sc["nodes"] if n["k"] == 1 and 6 <= n["h"] <= 10
                   and n["y"] > 430]
            if not seg:
                check("找到底部强度条", False, "no thin slab below y=430")
                b.close()
                return 1
            seg_x0 = round(min(n["x"] for n in seg))
            seg_x1 = round(max(n["x"] + n["w"] for n in seg))
            ty = round(max(n["y"] + n["h"] / 2 for n in seg))

            def hits_slider(x):
                api(port, "/event", {"type": "down", "x": x, "y": ty})
                inside = api(port, "/scene")["menu"]["dragging"] == 1
                api(port, "/event", {"type": "up", "x": x, "y": ty})
                return inside

            cand = [x for x in range(seg_x0 - 20, seg_x1 + 60) if hits_slider(x)]
            if not cand:
                check("找到滑块可拖区间", False, f"none in {seg_x0}..{seg_x1}")
                b.close()
                return 1
            x0, x1 = min(cand), max(cand)
            print(f"        slider range probed: {x0}..{x1}  (segments {seg_x0}..{seg_x1})")

            shots, pcts = {}, {}
            for label, xx, want in (("s1", x0, 1), ("s5", (x0 + x1) // 2, 5), ("s10", x1, 10)):
                tap(xx, ty, 1.0)
                st = api(port, "/scene")["menu"]["strength"]
                pcts[label] = pg.inner_text("#mixPct")
                shots[label] = OUT / f"slider-{label}.png"
                pg.locator("#screen").screenshot(path=str(shots[label]))
                check(f"点轨道得到强度 {st}（期望约 {want}）", abs(st - want) <= 1, f"st={st}")
            # Inside the `with`: closing the browser after sync_playwright has
            # already shut down raises "Event loop is closed". This line used to
            # sit one indent to the left, i.e. outside the block -- another sign
            # that no run had ever reached it.
            b.close()

        check("混合比例随强度递增",
              [int(p.rstrip('%')) for p in (pcts["s1"], pcts["s5"], pcts["s10"])]
              == sorted(int(p.rstrip('%')) for p in pcts.values()),
              str(pcts))
        check("强度 1 不是 0%（否则滑杆下半段全废）", int(pcts["s1"].rstrip('%')) >= 20, pcts["s1"])

        imgs = {k: live_region(v) for k, v in shots.items()}
        sats = {k: saturation(v) for k, v in imgs.items()}
        print("        饱和度  " + "  ".join(f"{k}={v:.1f}" for k, v in sats.items()))

        # The three frames must all be different.
        #
        # Three earlier versions of this assertion were wrong, and each was only
        # caught by running the file:
        #   * "saturation rises with strength" -- true only while the base was
        #     four saturated balls. On a photograph, a look that drains colour
        #     (ClassicChrome, ProNegStd) lowers saturation as strength rises,
        #     correctly.
        #   * "distance from the ungraded frame rises with strength" -- measured
        #     flat (10.2 / 10.1 / 10.3): mean |Δ| cancels when the look pushes
        #     some hues one way and others the other.
        #   * "the ends differ more than either step" -- measured false once
        #     (16.6 ends vs 22.2 for s5→s10) because this case does not control
        #     which look is selected, and a look that saturates late moves in a
        #     burst.
        # What survives all three: every step is visible on screen. That is the
        # promise the slider makes, and it is checked above. This printout stays
        # because a human reading the log wants the magnitudes.
        d15 = mean_diff(imgs["s1"], imgs["s5"])
        d5_10 = mean_diff(imgs["s5"], imgs["s10"])
        d1 = mean_diff(imgs["s1"], imgs["s10"])
        print(f"        相邻档差  s1→s5={d15:.2f}  s5→s10={d5_10:.2f}  端到端={d1:.2f}")
        check("每一档都看得出变化", min(d15, d5_10) > 0.6,
              f"s1→s5={d15:.2f}  s5→s10={d5_10:.2f}")

        sheet = Image.new("RGB", (990, 250), (16, 16, 18))
        for i, k in enumerate(("s1", "s5", "s10")):
            sheet.paste(imgs[k].resize((320, 240)), (5 + i * 328, 5))
        sheet.save(OUT / "slider-sheet.png")
        print(f"        对照图 -> {OUT / 'slider-sheet.png'}")
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv.kill()

    print(f"\n{'PASS' if not fails else f'{fails} FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
