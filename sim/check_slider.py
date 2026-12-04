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

            # page 1 -> page 3, pick Velvia (the strongest look in the family)
            for expect in (1, 2):
                tap(88, 390, 0.45)
                got = api(port, "/scene")["menu"]["page"]
                check(f"翻到第 {expect + 1} 页", got == expect, f"page={got}")
            rows = sorted({round(n["y"] + n["h"] / 2) for n in api(port, "/scene")["nodes"]
                           if n["k"] == 2 and n["x"] < 40 and n["t"]})
            tap(80, rows[2], 0.9)          # v3.22: one tap applies
            sc = api(port, "/scene")
            check("单击选中 Velvia（slot 13）", sc["slot"] == 13, f"slot={sc['slot']}")

            # v3.22: 弱/强 are -/+ step buttons with 44 px hot zones inside the
            # bar band, tested before the slider. Probing the C side for "this
            # press entered drag mode" is the only reliable way to find the
            # slider's real range -- arithmetic on label widths is off by a few
            # pixels, which is exactly one strength step.
            seg = [n for n in sc["nodes"] if n["k"] == 1 and 6 <= n["h"] <= 10
                   and n["y"] > 430]
            seg_x0 = round(min(n["x"] for n in seg))
            seg_x1 = round(max(n["x"] + n["w"] for n in seg))
            weak = [n for n in sc["nodes"] if n["k"] == 2 and n["t"] == "弱"][0]
            ty = round(weak["y"] + weak["h"] / 2)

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
            b.close()

        check("混合比例随强度递增",
              [int(p.rstrip('%')) for p in (pcts["s1"], pcts["s5"], pcts["s10"])]
              == sorted(int(p.rstrip('%')) for p in pcts.values()),
              str(pcts))
        check("强度 1 不是 0%（否则滑杆下半段全废）", int(pcts["s1"].rstrip('%')) >= 20, pcts["s1"])

        imgs = {k: live_region(v) for k, v in shots.items()}
        sats = {k: saturation(v) for k, v in imgs.items()}
        print("        饱和度  " + "  ".join(f"{k}={v:.1f}" for k, v in sats.items()))
        check("饱和度随强度单调上升",
              sats["s1"] < sats["s5"] < sats["s10"],
              "  ".join(f"{k}={v:.1f}" for k, v in sats.items()))
        d1 = mean_diff(imgs["s1"], imgs["s10"])
        d2 = mean_diff(imgs["s5"], imgs["s10"])
        check(f"强度 1 与 10 画面明显不同（Δ={d1:.1f}）", d1 > 4.0, f"Δ={d1:.2f}")
        check(f"强度 5 与 10 也能看出差别（Δ={d2:.1f}）", d2 > 2.0, f"Δ={d2:.2f}")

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
