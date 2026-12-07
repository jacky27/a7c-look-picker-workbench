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
        # Let the page's own 90 ms poll settle before driving the hold.
        #
        # /event advances the simulator by however much REAL time elapsed since
        # the last request (see advance_clock in server.py), so a request that
        # lands mid-cycle shares its delta with the page's poll. Firing the hold
        # in the same instant the page happened to poll is what made this step
        # fail intermittently -- verified: a standalone loop of six holds opened
        # every time, while the same sequence inside this script failed about
        # one run in five. The difference was not the hold, it was the company
        # it kept.
        time.sleep(0.4)
        # Retry the whole hold, not just the wait. Polling the state (below)
        # fixed the "shipped too little virtual time" case, but there is a
        # second way to lose: the `down` event itself lands while the previous
        # release is still being consumed, so no hold ever starts and 4 s of
        # polling waits for something that was never armed. Releasing and
        # pressing again is the only fix that covers both.
        opened = False
        for attempt in range(3):
            api("/event", {"type": "menu", "down": True})
            for _ in range(40):                  # up to ~4 s of real time
                time.sleep(0.1)
                if api("/scene")["menu"]["visible"] == 1:
                    opened = True
                    break
            api("/event", {"type": "menu", "down": False})
            time.sleep(0.3)
            if opened:
                break
            print(f"  (hold attempt {attempt + 1} did not open; retrying)")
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
        #
        # Each gate is CONFIRMED before the next one. The page keeps #btnMenu
        # disabled until phase == 'live', and `menuDown()` starts with
        # `if (bm.disabled) return;` -- so a gate click that did not take makes
        # every later long press silently do NOTHING. That is what "long press
        # did not open the overlay" was really reporting, several steps after
        # the actual miss, and why retrying the hold alone never fixed it.
        def gate(btn_id, want, timeout=3.0):
            """Click a gate button until the phase badge says `want`."""
            if want not in pg.inner_text("#phaseBadge"):
                pg.click(btn_id)
            deadline = time.time() + timeout
            while time.time() < deadline:
                if want in pg.inner_text("#phaseBadge"):
                    return True
                pg.click(btn_id)             # no-op if already disabled
                time.sleep(0.2)
            return False

        ok_shutter = gate("#btnShutter", "触摸已激活")
        ok_touch = gate("#btnTouch", "就绪")
        badge = pg.inner_text("#phaseBadge")
        print(f"phase after gate: {badge}")
        menu_enabled = pg.evaluate("!document.getElementById('btnMenu').disabled")
        print(f"#btnMenu enabled: {menu_enabled}")
        if not (ok_shutter and ok_touch and menu_enabled):
            fails.append(f"could not walk the boot gate to live: {badge!r}")

        # long press MENU (real 2 s of server clock)
        #
        # Retried, and the result is READ BACK rather than assumed. The hold is
        # judged against the server's virtual clock, which advances by real
        # elapsed time, so a machine that starves the tick loop for a moment
        # can end the hold short of 2000 ms and the panel never opens. Measured
        # at roughly one run in five, and it then showed up as
        # "long press did not open the overlay" with readout '0（关）'.
        def long_press_menu(attempts=3):
            btn = pg.locator("#btnMenu")
            for _ in range(attempts):
                box = btn.bounding_box()
                pg.mouse.move(box["x"] + box["width"] / 2,
                              box["y"] + box["height"] / 2)
                pg.mouse.down()
                for _ in range(12):          # up to 3 s, checking as we go
                    time.sleep(0.25)
                    if pg.evaluate(
                            "fetch('/scene').then(r=>r.json())"
                            ".then(s=>s.menu.visible)") == 1:
                        break
                pg.mouse.up()
                time.sleep(0.4)
                if pg.evaluate(
                        "fetch('/scene').then(r=>r.json())"
                        ".then(s=>s.menu.visible)") == 1:
                    return True
            return False

        if not long_press_menu():
            fails.append("long press did not open the overlay")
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
        #
        # Settle first. The overlay was drawn a few hundred ms ago, and the page
        # pulls /scene on a 90 ms poll, so the very first frame after the hold
        # can still be the pre-poll one. Measured: without this wait the case
        # failed roughly one run in five with a 251/255 delta -- a double
        # difference against a frame that simply was not the settled image yet.
        # That is a false alarm about a real property, which is worse than no
        # check, so the frames are taken only once two consecutive polls agree
        # on the scene clock.
        prev_clock = None
        for _ in range(20):
            c = pg.evaluate("fetch('/scene').then(r=>r.json()).then(s=>s.clock)")
            if c == prev_clock:
                break
            prev_clock = c
            time.sleep(0.12)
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

        # Arm the touch state machine BEFORE any row tap.
        #
        # simlib.Sim.wake_touch() does this in the Python-side cases for the
        # same reason: the first tap after opening is EATEN (touch_ready is
        # armed by a release). This file never did it, so whether the first
        # row tap landed depended on timing -- and the failure surfaced later
        # as "could not select a look row". It has to happen HERE, before the
        # row taps below, not after the helpers are defined.
        sc0 = pg.evaluate("fetch('/scene').then(r=>r.json())")
        screen0 = pg.locator("#screen").bounding_box()
        pg.mouse.move(screen0["x"] + 320 * screen0["width"] / 640,
                      screen0["y"] + 240 * screen0["height"] / 480)
        pg.mouse.down(); time.sleep(0.06); pg.mouse.up(); time.sleep(0.35)

        # double-tap the 3rd row
        sc = pg.evaluate("fetch('/scene').then(r=>r.json())")
        rows = sorted({round(n["y"] + n["h"] / 2) for n in sc["nodes"]
                       if n["k"] == 2 and n["x"] < 40}, key=int)
        screen = pg.locator("#screen").bounding_box()
        sx, sy = screen["width"] / 640, screen["height"] / 480

        def tap(x, y):
            pg.mouse.move(screen["x"] + x * sx, screen["y"] + y * sy)
            pg.mouse.down(); time.sleep(0.06); pg.mouse.up(); time.sleep(0.06)

        # Two taps on the same row, then CHECK the look actually got taken.
        #
        # Why the retry: the first tap after the shot is sometimes swallowed
        # (touch_ready is armed by a release), and this case used to fire both
        # taps with only 60 ms of settle and then assume a look was selected.
        # When the pair fell through, the failure surfaced four steps later as
        # "微调没进入（mode=0）" -- a message about adjust mode for a problem
        # that happened in the list. Measured: roughly one run in three.
        for _ in range(3):
            tap(80, 160); tap(80, 160)
            time.sleep(0.5)
            if pg.evaluate("fetch('/scene').then(r=>r.json()).then(s=>s.slot)") > 0:
                break
        else:
            fails.append("could not select a look row (taps never landed)")
        time.sleep(0.3)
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

        # ---- 底栏几何：从场景推导，不再写死 ------------------------------
        #
        # 这里原来把底卡点击点写死成 (76, 458)、滑块拖拽写成 y=458。
        # 底卡后来从 431..480 移到 378..431（SLIDER_TRACK_Y=423），
        # 于是两处都点在了热区**外面** —— 四条断言一起红（进不了微调 ->
        # 值没变 -> 画面没变），读起来像产品坏了，实际是脚本过期。
        #
        # 教训：坐标写死的测试会安静地和布局脱钩，然后给出错误的结论。
        # 现在底卡纵向从 scene 的节点里读（x≈4 的最下面那块面板），
        # 滑块纵向 = 底卡下沿 - 8（= SLIDER_TRACK_Y 423 <-> BAR_Y0 431）。
        # 横向仍是常量：底卡内部 4..72 是页码、76..148 是微调键，
        # 取其中点 112；这两个数在 look_ui.c 的注释里也写着。
        def bottom_card():
            sc = api("/scene")
            cards = [n for n in sc["nodes"]
                     if n["k"] == 1 and n["x"] <= 6 and n["w"] > 150
                     and n["y"] > 300 and n["h"] > 40]
            if not cards:
                return None
            c = max(cards, key=lambda n: n["y"])
            return c["y"], c["y"] + c["h"]

        geom = bottom_card()
        if geom is None:
            fails.append("场景里找不到底卡面板（无法定位微调键）")
            return 1
        card_y0, card_y1 = geom
        CARD_CX = 112                    # 微调键 76..148 的中点
        ADJUST_Y = (card_y0 + card_y1) / 2
        SLIDER_Y = card_y1 - 8           # = SLIDER_TRACK_Y 423
        print(f"底卡 {card_y0:g}..{card_y1:g} -> 微调键 ({CARD_CX}, {ADJUST_Y:g})，"
              f"滑块 y={SLIDER_Y:g}")

        def enter_adjust():
            """Press the bottom card until the server says it is in 微调.

            The card is one tap in the product, and normally one is enough.
            But the tap travels page -> POST /event -> C state machine, and a
            press that lands in the same 90 ms poll window as the previous
            release is sometimes dropped. Asserting `mode == 1` right after a
            single fire-and-forget tap made this case fail as
            "微调没进入（mode=0）" about one run in four.
            """
            for _ in range(3):
                tap2(CARD_CX, ADJUST_Y)
                time.sleep(0.25)
                if pg.evaluate(
                        "fetch('/scene').then(r=>r.json()).then(s=>s.menu.mode)") == 1:
                    return True
            return False

        if not enter_adjust():
            fails.append("could not enter 微调 mode")
        before = 1 if not fails else pg.evaluate(
            "fetch('/scene').then(r=>r.json()).then(s=>s.menu.mode)")
        sig_before = look_sig()
        pg.mouse.move(screen["x"] + 300 * sx, screen["y"] + SLIDER_Y * sy)
        pg.mouse.down()
        for x in (340, 400, 460):
            pg.mouse.move(screen["x"] + x * sx, screen["y"] + SLIDER_Y * sy); time.sleep(0.15)
        pg.mouse.up(); time.sleep(0.9)      # refetch + grade + encode
        sig_after = look_sig()

        def leave_adjust():
            for _ in range(3):
                tap2(CARD_CX, ADJUST_Y)
                time.sleep(0.25)
                if pg.evaluate(
                        "fetch('/scene').then(r=>r.json()).then(s=>s.menu.mode)") == 0:
                    return True
            return False

        left = leave_adjust()
        after = pg.evaluate("fetch('/scene').then(r=>r.json())")
        banner = pg.locator("#paintErr").is_visible()
        adjusted = after["menu"]["adj"][0]
        if before != 1:
            fails.append(f"微调没进入（mode={before}）")
        if not left:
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
        tap(520, SLIDER_Y)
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
