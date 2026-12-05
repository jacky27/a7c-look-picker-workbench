"""Browser smoke test for the simulator page.

    python sim/check_page.py            # needs a live server on 8900
    python sim/check_page.py 8901

Drives the real page in headless Chromium: boot gate -> shutter -> touch ->
long-press MENU -> double-tap a row -> drag the slider, and screenshots each
step. Catches JS errors, dead buttons and canvas that never paints, none of
which the headless C tests can see.
"""
import io
import os
import sys
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageStat
from playwright.sync_api import sync_playwright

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


HERE = Path(__file__).resolve().parent
OUT = HERE / "build"
PORT = sys.argv[1] if len(sys.argv) > 1 else "8900"
URL = f"http://127.0.0.1:{PORT}/"


def api(path, data=None):
    import json
    import urllib.request
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}{path}",
        data=json.dumps(data).encode() if data else None,
        headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=10))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    fails = []
    with sync_playwright() as pw:
        exe = find_chromium()
        b = pw.chromium.launch(executable_path=exe or None)
        pg = b.new_page(viewport={"width": 1500, "height": 1000}, device_scale_factor=1)
        pg.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}")
              if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        # Regression: the server keeps state across page loads. If the overlay
        # was left open, a fresh page used to inherit "already visible", so the
        # next long press toggled it CLOSED -- reported as "MENU stopped
        # working". Opening it on purpose, then loading the page, must fix that.
        #
        # The hold is driven by the SERVER's virtual clock, which advances by
        # real elapsed time. `sleep(2.2)` is therefore a guess: a machine that
        # starves the tick loop ships fewer than 2000 ms of virtual time and the
        # panel stays shut, which showed up here as "setup: could not leave the
        # overlay open" roughly one run in three. Assert on the state instead of
        # on the wall clock.
        api("/event", {"type": "reset"})
        api("/event", {"type": "menu", "down": True})
        opened = False
        for _ in range(40):                      # up to ~4 s of real time
            time.sleep(0.1)
            if api("/scene")["menu"]["visible"] == 1:
                opened = True
                break
        api("/event", {"type": "menu", "down": False})
        time.sleep(0.3)
        if not opened or api("/scene")["menu"]["visible"] != 1:
            fails.append("setup: could not leave the overlay open")
        print(f"left the overlay open on the server (visible=1)")

        pg.goto(URL, wait_until="networkidle")
        time.sleep(0.8)
        if api("/scene")["menu"]["visible"] != 0:
            fails.append("page load did not reset the body to a cold boot")
        print(f"visible right after page load: {api('/scene')['menu']['visible']} (expect 0)")
        time.sleep(0.6)
        pg.screenshot(path=str(OUT / "page-1-boot.png"))
        boot_visible = pg.locator("#boot").is_visible()
        print(f"boot overlay visible: {boot_visible}")

        # wait for boot to finish (BOOT_SPEED compresses 37 s into ~3 s)
        pg.wait_for_selector("#boot.hide", state="attached", timeout=20000)
        print("boot finished")
        pg.screenshot(path=str(OUT / "page-2-ready.png"))

        # shutter -> touch -> ready
        pg.click("#btnShutter"); time.sleep(0.2)
        pg.click("#btnTouch"); time.sleep(0.4)
        badge = pg.inner_text("#phaseBadge")
        print(f"phase after gate: {badge}")

        # long press MENU (real 2 s of server clock)
        btn = pg.locator("#btnMenu")
        box = btn.bounding_box()
        pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        pg.mouse.down()
        time.sleep(2.4)
        pg.mouse.up()
        time.sleep(0.5)
        vis = pg.inner_text("#s-visible")
        print(f"visible after long press: {vis}")
        pg.screenshot(path=str(OUT / "page-3-overlay.png"))

        # ---- the picture must hold still ------------------------------------
        #
        # There used to be a `drift()` -- a 1-2 px sinusoidal handheld shake on
        # both canvases, recomputed every animation frame. It looked alive and
        # made the page useless for its actual job: judging colour. A frame that
        # never stops moving hides whether a look changed the picture or the
        # picture just moved, and comparing two graded frames is exactly what
        # this tool exists for.
        #
        # Asserted by pixel equality across ~4 animation frames' worth of time.
        # Any reintroduced drift, parallax, flicker or idle redraw shows up here
        # as a non-zero difference -- including a 1 px transform, which is what
        # the old code did.
        screen_el = pg.locator("#screen")
        frames = []
        for _ in range(3):
            frames.append(Image.open(io.BytesIO(screen_el.screenshot())).convert("RGB"))
            time.sleep(0.4)
        worst = 0.0
        for i in range(1, len(frames)):
            st = ImageStat.Stat(ImageChops.difference(frames[0], frames[i]))
            worst = max(worst, max(st.extrema[k][1] for k in range(3)))
        print(f"steady-frame max pixel delta: {worst}")
        if worst != 0:
            fails.append(
                f"the viewfinder must not move or repaint while idle: frames "
                f"taken 0.4 s apart differ by up to {worst}/255")

        # double-tap the 3rd row
        sc = pg.evaluate("fetch('/scene').then(r=>r.json())")
        rows = sorted({round(n["y"] + n["h"] / 2) for n in sc["nodes"]
                       if n["k"] == 2 and n["x"] < 40}, key=int)
        screen = pg.locator("#screen").bounding_box()
        sx, sy = screen["width"] / 640, screen["height"] / 480

        def tap(x, y):
            pg.mouse.move(screen["x"] + x * sx, screen["y"] + y * sy)
            pg.mouse.down(); time.sleep(0.06); pg.mouse.up(); time.sleep(0.06)

        tap(80, 160); tap(80, 160)
        time.sleep(0.6)
        print("look:", pg.inner_text("#s-look"), "| packed:", pg.inner_text("#s-packed"))
        pg.screenshot(path=str(OUT / "page-4-picked.png"))

        # A swallowed paint() exception used to freeze the canvas with no
        # message -- indistinguishable from a hang. Prove the page stays live
        # across an adjust round-trip, and that no error banner is showing.
        def tap2(x, y, wait=0.35):
            pg.mouse.move(screen["x"] + x * sx, screen["y"] + y * sy)
            pg.mouse.down(); time.sleep(0.06); pg.mouse.up(); time.sleep(wait)

        # Signature of the graded layer only (not the UI canvas), sampled so it
        # is cheap enough to call between steps.
        def look_sig():
            return pg.evaluate("""() => {
                const c = document.getElementById('cvLook');
                const d = c.getContext('2d').getImageData(0,0,c.width,c.height).data;
                let h = 0;
                for (let i = 0; i < d.length; i += 97) h = (h * 31 + d[i]) | 0;
                return h;
            }""")

        tap2(76, 458)                       # 微调
        before = pg.evaluate("fetch('/scene').then(r=>r.json()).then(s=>s.menu.mode)")
        sig_before = look_sig()
        pg.mouse.move(screen["x"] + 300 * sx, screen["y"] + 458 * sy)
        pg.mouse.down()
        for x in (340, 400, 460):
            pg.mouse.move(screen["x"] + x * sx, screen["y"] + 458 * sy); time.sleep(0.15)
        pg.mouse.up(); time.sleep(0.9)      # refetch + grade + encode
        sig_after = look_sig()
        tap2(76, 458)                       # 完成
        after = pg.evaluate("fetch('/scene').then(r=>r.json())")
        banner = pg.locator("#paintErr").is_visible()
        adjusted = after["menu"]["adj"][0]
        if before != 1:
            fails.append(f"微调没进入（mode={before}）")
        if after["menu"]["mode"] != 0:
            fails.append(f"点完成没回到列表（mode={after['menu']['mode']}）")
        if after["menu"]["visible"] != 1:
            fails.append("点完成把浮层关掉了（visible=0）")
        if banner:
            fails.append("页面报了 paint 错误：" + pg.locator("#paintErr").inner_text()[:120])
        if adjusted == 0:
            fails.append("微调值没保留（adj[0]=0，像是被重置）")
        # The fields reached the packed word from the start; what they did NOT do
        # was change a single pixel. This is the assertion that catches a return
        # to "the numbers move, the picture does not".
        if sig_before == sig_after:
            fails.append("拖微调没有改变画面（cvLook 哈希相同）")
        print(f"adjust round-trip: mode {before}->{after['menu']['mode']}, "
              f"adj[0]={adjusted}, visible={after['menu']['visible']}, banner={banner}")
        print(f"graded pixels changed by 微调: {sig_before} -> {sig_after}")

        # drag the strength slider to the left
        tap(520, 458)
        time.sleep(0.3)
        print("strength:", pg.inner_text("#s-strength"))
        pg.screenshot(path=str(OUT / "page-5-slider.png"))

        # canvas must actually have pixels (not a black void)
        painted = pg.evaluate("""() => {
            const c = document.getElementById('cvUI');
            const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
            let n = 0;
            for (let i = 3; i < d.length; i += 4) if (d[i] > 8) n++;
            return n;
        }""")
        print(f"overlay pixels painted: {painted}")

        # ---- the plate switch ------------------------------------------------
        #
        # One click must advance exactly one photo and wrap. The risk this
        # guards is specific: the button lives on the camera BODY, not on the
        # screen, because a click on the screen is a camera tap. If someone
        # "tidies" it onto the picture, every click both switches the photo and
        # selects a look -- so the assertion is that a click changes the plate
        # index by one AND leaves the overlay's slot alone.
        if api("/scene").get("plate", {}).get("count", 0) < 2:
            fails.append("sim/plates/ is empty: the built-in photo set is missing")
        else:
            before = api("/scene")
            pg.click("#plateCycle")
            time.sleep(0.6)
            after = api("/scene")
            d_index = (after["plate"]["index"] - before["plate"]["index"]) % 3
            print(f"plate click: {before['plate']['builtin']} -> "
                  f"{after['plate']['builtin']} (index +{d_index})")
            if d_index != 1:
                fails.append(f"one click must advance one plate, advanced {d_index}")
            if after["slot"] != before["slot"]:
                fails.append(
                    f"the plate button must not touch the look slot: "
                    f"{before['slot']} -> {after['slot']}")
            # Wrap: one full lap of `count` clicks must come back to the same
            # photo. (N-1 more after the first click, since that one already
            # moved us off the starting index.)
            start_index = after["plate"]["index"]
            for _ in range(after["plate"]["count"]):
                pg.click("#plateCycle")
                time.sleep(0.35)
            wrapped = api("/scene")["plate"]["index"]
            if wrapped != start_index:
                fails.append(
                    f"a full lap of {after['plate']['count']} clicks must return "
                    f"to index {start_index}, got {wrapped}")
            badge = pg.locator("#plateN").inner_text()
            print(f"plate badge: {badge}")
            if "/" not in badge:
                fails.append(f"the plate badge should read N/M, got {badge!r}")

        print(f"js errors: {len(errors)}")
        for e in errors[:6]:
            print("  ", e)

        b.close()

    if painted <= 20000:
        fails.append(f"overlay canvas not painted ({painted} px)")
    if "打开" not in vis:
        fails.append(f"long press did not open the overlay (readout: {vis!r})")
    if errors:
        fails.append(f"{len(errors)} js error(s)")

    for f in fails:
        print(f"[FAIL] {f}")
    print("\nPAGE", "PASS" if not fails else "FAIL")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
