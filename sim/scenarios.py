"""Headless scenario run over the real overlay code.

    python sim/scenarios.py

Each scenario pokes the DLL exactly the way the camera would (MENU sample,
touch down/up, virtual clock), then asserts on what came back out of the C
state machine. Hit points are read back out of the scene itself -- no layout
constant is duplicated here, so a layout change cannot silently invalidate the
test (it just moves the targets).

This is the part that can be trusted without a body in hand; what it cannot
prove is listed in sim/README.md.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from render import save_png          # noqa: E402
from simlib import Sim               # noqa: E402

OUT = HERE / "build"

LOOK_NAMES = {
    "ST 标准", "PT 人像", "NT 中性", "FL 胶片", "FL2", "FL3", "IN 即刻", "SH 高调",
    "ClassicChrome", "ClassicNeg", "NostalgicNeg", "Astia", "Velvia", "ProNegHi",
    "ProNegStd", "Provia", "GR_Positive", "GR_Negative",
}


def labels(scene):
    return [n for n in scene["nodes"] if n["k"] == 2 and n.get("t")]


def find(scene, text):
    """Centre of the label whose text is exactly `text`."""
    for n in labels(scene):
        if n["t"] == text:
            return (round(n["x"] + n["w"] / 2), round(n["y"] + n["h"] / 2))
    raise AssertionError(f"no label {text!r} in the scene")


def corner_keys(s):
    """(exit_xy, native_xy) of the two top-band keys, by position not by text.

    These were labelled 关 / 原, then 离开 / 原色. Their wording is copy, and
    copy changes; their *place* is the contract (exit at the top right, look-off
    immediately left of it). Anything else that lands in the top band is a
    regression worth failing on.
    """
    nodes = [n for n in labels(s.scene()) if 0 < n["y"] < 70 and n["x"] > 150]
    if len(nodes) != 2:
        raise AssertionError(f"expected 2 top-band keys on the right, got "
                             f"{[(n['t'], n['x']) for n in nodes]}")
    nodes.sort(key=lambda n: n["x"])
    mid = lambda n: (round(n["x"] + n["w"] / 2), round(n["y"] + n["h"] / 2))
    return mid(nodes[1]), mid(nodes[0])       # (exit, native)


def rows(s):
    """Centres of the visible look rows, taken from their labels."""
    ys = sorted(round(n["y"] + n["h"] / 2) for n in labels(s.scene())
                if n["t"] in LOOK_NAMES and n["x"] < 40)
    if not ys:
        raise AssertionError("no look rows drawn")
    return ys


def row_names(s):
    return [n["t"] for n in sorted(labels(s.scene()), key=lambda n: n["y"])
            if n["t"] in LOOK_NAMES and n["x"] < 40]


def field_rows(s):
    """Centres of the five field rows in adjust mode.

    Drawn by the same loop as look rows, so the geometry is identical -- only
    the text differs ("对比度 0" instead of "Velvia"). Reading y out of the
    scene rather than duplicating STRIP_Y0 keeps this honest when layout moves.
    """
    ys = sorted(round(n["y"] + n["h"] / 2) for n in labels(s.scene())
                if n["x"] < 40 and any(f in n["t"] for f in
                                       ("对比度", "饱和度", "高光", "阴影", "淡出")))
    if not ys:
        raise AssertionError("no field rows drawn")
    return ys


def _glyph(s, vertical):
    """A + / - glyph, found as a PANEL and confirmed by its colour.

    GEN_Label has one font size, so a text plus could never be bigger than body
    text -- both are drawn as two bars. Geometry alone is not enough: the bar's
    top rule is also wide and thin and sits left of 220, and it was matched as a
    minus (tapping it landed mid-track and zeroed the field). The glyphs are
    near-white (230,236,242); dividers are grey and the accent rules are orange,
    so all three channels must be bright -- checking red alone also passed the
    orange selection line.
    """
    for n in s.scene()["nodes"]:
        if n["k"] != 1 or min(n["c"][:3]) < 200:
            continue
        if vertical and n["w"] <= 6 and n["h"] >= 14 and n["x"] > 560:
            return (round(n["x"] + n["w"] / 2), round(n["y"] + n["h"] / 2))
        if not vertical and n["h"] <= 6 and n["w"] >= 14 and n["x"] < 220:
            return (round(n["x"] + n["w"] / 2), round(n["y"] + n["h"] / 2))
    raise AssertionError(f"no {'+' if vertical else '-'} glyph panel found")


def plus_center(s):
    return _glyph(s, vertical=True)


def minus_center(s):
    return _glyph(s, vertical=False)


def track(s):
    """(x_left, x_right, y) of the strength SLIDER's usable range.

    Not the segment strip, and not "label width + padding" either: since v3.22
    the 弱/强 glyphs are -/+ step buttons (44 px hot zones) that sit inside the
    bar band and are tested *before* the slider, so the leftmost segment means
    "one step down" and anything past SLIDER_X1+8 is 强 instead of the track.

    So probe for the real thing: a press that enters drag mode (dragging == 1)
    is a slider hit. Scan the bar band and keep the drag-capable x range.
    """
    segs = [n for n in s.scene()["nodes"] if n["k"] == 1 and 6 <= n["h"] <= 10
            and n["y"] > 400 and n["w"] > 10]
    if not segs:
        raise AssertionError("strength track not found")
    y = round(segs[0]["y"] + segs[0]["h"] / 2)
    seg_x0 = round(min(n["x"] for n in segs))
    seg_x1 = round(max(n["x"] + n["w"] for n in segs))

    def hits_slider(x):
        s.touch(5, x, y)
        s.run(16)
        inside = s.scene()["menu"]["dragging"] == 1
        s.touch(6, x, y)
        s.run(16)
        return inside

    xs = [x for x in range(max(0, seg_x0 - 20), seg_x1 + 60) if hits_slider(x)]
    if not xs:
        raise AssertionError(f"no drag-capable x found in {seg_x0}..{seg_x1}")
    return min(xs), max(xs), y


def page_no(s):
    for n in labels(s.scene()):
        if re.fullmatch(r"\d+/\d+", n["t"]):
            return n["t"]
    raise AssertionError("page readout not found")


def main():
    checks = []

    def case(fn):
        checks.append(fn)
        return fn

    @case
    def long_press_opens(s):
        s.open_overlay()
        sc = s.scene()
        assert sc["menu"]["visible"] == 1, "overlay did not open"
        assert sc["menu"]["page"] == 0, "should open on page 1 when sel=0"
        assert len(sc["nodes"]) > 20, f"only {len(sc['nodes'])} widgets drawn"
        assert len(rows(s)) == 5, f"expected 5 rows on page 1, got {len(rows(s))}"
        save_png(sc, OUT / "01-opened.png")

    @case
    def long_press_closes(s):
        s.open_overlay(); s.close_overlay()
        assert s.scene()["menu"]["visible"] == 0, "second long press did not close"

    @case
    def short_press_ignored(s):
        s.menu(True); s.run(900); s.menu(False); s.run(200)
        assert s.scene()["menu"]["visible"] == 0, "900 ms must not open the overlay"

    @case
    def single_tap_applies(s):
        # v3.22 dropped the double-tap commit: one tap is the whole gesture.
        s.open_overlay(); s.wake_touch()
        y = rows(s)[2]
        s.tap(80, y)
        sc = s.scene()
        assert sc["applies"] == 1, f"one tap must apply once, got {sc['applies']}"
        assert sc["slot"] == 3, f"row 3 -> slot 3, got {sc['slot']}"
        assert sc["menu"]["sel"] == 3, sc["menu"]

    @case
    def repeat_tap_same_row(s):
        s.open_overlay(); s.wake_touch()
        y = rows(s)[1]
        s.tap(80, y)
        first = s.scene()["applies"]
        s.run(700)                          # no window any more: time must not matter
        s.tap(80, y)
        sc = s.scene()
        assert sc["applies"] == first + 1, f"each tap applies, got {sc['applies']}"
        assert sc["slot"] == 2, f"row 2 -> slot 2, got {sc['slot']}"

    @case
    def tap_two_rows_in_a_row(s):
        s.open_overlay(); s.wake_touch()
        r = rows(s)
        s.tap(80, r[0])
        assert s.scene()["slot"] == 1
        s.tap(80, r[3])
        sc = s.scene()
        assert sc["slot"] == 4, f"second tap picks row 4 -> slot 4, got {sc['slot']}"

    @case
    def pick_first_row(s):
        s.open_overlay(); s.wake_touch()
        y = rows(s)[0]
        s.tap(80, y)
        sc = s.scene()
        assert sc["slot"] == 1 and sc["menu"]["sel"] == 1, sc["menu"]
        assert sc["packed"] >> 24 == 10, "default strength 10 rides in bits 24..31"
        assert sc["dbg"][4] == 0, "dbg[4] must be 0 (kernel accepted)"
        save_png(sc, OUT / "02-picked.png")
        # the same frame with the look actually applied, i.e. what the finder shows
        save_png(sc, OUT / "02b-picked-graded.png", slot=sc["slot"],
                 strength=sc["menu"]["strength"])

    @case
    def paging_edges(s):
        s.open_overlay(); s.wake_touch()
        s.tap(*find(s.scene(), "上一页"))       # page 1: dimmed, must not wrap
        assert s.scene()["menu"]["page"] == 0, "上一页 on the first page must not wrap"
        for expect in (1, 2, 3):
            s.tap(*find(s.scene(), "下一页"))
            got = s.scene()["menu"]["page"]
            assert got == expect, f"next -> page {expect}, got {got}"
        s.tap(*find(s.scene(), "下一页"))
        assert s.scene()["menu"]["page"] == 3, "下一页 on the last page must not wrap"
        assert page_no(s) == "4/4", page_no(s)
        save_png(s.scene(), OUT / "03-last-page.png")

    @case
    def last_page_collapses_rows(s):
        s.open_overlay(); s.wake_touch()
        for _ in range(3):
            s.tap(*find(s.scene(), "下一页"))
        names = row_names(s)
        assert len(names) == 3, f"page 4 holds 3 looks, drew {names}"
        assert names[-1] == "GR_Negative", names[-1]
        sc = s.scene()
        next_y = find(sc, "下一页")[1]          # anything above this is list area
        boxes = [n for n in sc["nodes"] if n["k"] == 1 and n["w"] > 100 and n["h"] > 40
                 and n["y"] > 70 and n["y"] + n["h"] < next_y]
        assert len(boxes) == 3, f"unused rows must collapse to 0 size, {len(boxes)} panels left"
        # The 1 px row rules are separate widgets: check they stop with the rows.
        # Folded rows must take their 1 px separator with them. The rule that
        # sits exactly at the last real row's bottom edge is the list's own
        # bottom border and is expected to stay.
        last_bottom = max(n["y"] + n["h"] for n in boxes)
        stray = [n for n in sc["nodes"] if n["k"] == 1 and n["h"] <= 2 and n["w"] > 100
                 and last_bottom < n["y"] < next_y]
        assert not stray, (f"{len(stray)} separator(s) left under folded rows "
                           f"at y={[int(n['y']) for n in stray]}")

    @case
    def slider_left_end(s):
        s.open_overlay(); s.wake_touch()
        x0, x1, y = track(s)
        s.tap(x0, y)
        sc = s.scene()
        assert sc["menu"]["strength"] == 1, f"left end -> 1, got {sc['menu']['strength']}"
        assert sc["packed"] >> 24 == 1

    @case
    def slider_right_end(s):
        s.open_overlay(); s.wake_touch()
        x0, x1, y = track(s)
        s.tap(x1 - 2, y)
        sc = s.scene()
        assert sc["menu"]["strength"] == 10, f"right end -> 10, got {sc['menu']['strength']}"

    @case
    def slider_drag(s):
        s.open_overlay(); s.wake_touch()
        x0, x1, y = track(s)
        s.drag(x1 - 20, y, x0 + (x1 - x0) // 2, steps=10)
        sc = s.scene()
        st = sc["menu"]["strength"]
        assert 1 < st < 10, f"drag should land mid-track, got {st}"
        assert sc["menu"]["dragging"] == 0, "drag flag must clear on release"
        assert sc["packed"] >> 24 == st, f"packed {sc['packed'] >> 24} != strength {st}"
        save_png(sc, OUT / "04-slider.png")

    @case
    def slider_throttle(s):
        s.open_overlay(); s.wake_touch()
        x0, x1, y = track(s)
        s.touch(5, x0 + 20, y); s.run(40)
        before = s.scene()["applies"]
        for k in (40, 60, 80, 100):
            s.touch(5, x0 + k, y); s.run(16)       # faster than the 110 ms throttle
        mid = s.scene()["applies"]
        s.run(200)
        s.touch(5, x1 - 40, y); s.run(40)
        after = s.scene()["applies"]
        assert mid - before <= 2, f"throttle should cap applies, got {mid - before} in ~64 ms"
        assert after > mid, "after the throttle window it must apply again"

    @case
    def exit_key(s):
        s.open_overlay(); s.wake_touch()
        y = rows(s)[0]
        s.tap(80, y); s.tap(80, y)
        s.tap(*corner_keys(s)[0])
        assert s.scene()["menu"]["visible"] == 0, "关 must close the overlay"

    @case
    def native_key(s):
        s.open_overlay(); s.wake_touch()
        y = rows(s)[0]
        s.tap(80, y); s.tap(80, y)
        s.tap(*corner_keys(s)[1])
        sc = s.scene()
        assert sc["menu"]["visible"] == 1, "原 must keep the overlay open"
        assert sc["menu"]["sel"] == 0, "原 must switch the look off"
        assert sc["slot"] == 0, f"原 must push slot 0, got {sc['slot']}"
        save_png(sc, OUT / "05-native.png")

    @case
    def closed_overlay_ignores_touches(s):
        s.open_overlay(); s.wake_touch()
        y = rows(s)[0]
        s.tap(80, y); s.tap(80, y)
        x0, _, ty = track(s)                 # probe the track before it disappears
        s.tap(*corner_keys(s)[0])
        assert s.scene()["menu"]["visible"] == 0, "overlay should be closed here"
        before = s.scene()["applies"]
        s.tap(x0 + 40, ty)
        s.tap(80, y)
        assert s.scene()["applies"] == before, "taps while closed must not reach the kernel"

    @case
    def adjust_mode_enters(s):
        s.open_overlay(); s.wake_touch()
        s.tap(80, rows(s)[0])               # pick a look first
        s.tap(*find(s.scene(), "微调"))
        sc = s.scene()
        assert sc["menu"]["mode"] == 1, f"mode should be MODE_ADJUST, got {sc['menu']}"
        assert sc["menu"]["field"] == 0, "should land on 对比度"
        names = {n["t"] for n in labels(sc)}
        for want in ("对比度", "饱和度", "高光", "阴影", "淡出"):
            assert any(want in n for n in names), f"missing field row {want}: {names}"
        assert "完成" in names, "no 完成 key in adjust mode"
        save_png(sc, OUT / "06-adjust.png")

    @case
    def adjust_field_navigates(s):
        s.open_overlay(); s.wake_touch()
        s.tap(*find(s.scene(), "微调"))
        s.tap(*find(s.scene(), "下一项"))
        assert s.scene()["menu"]["field"] == 1, "下一项 should move to 饱和度"
        s.tap(*find(s.scene(), "上一项"))
        assert s.scene()["menu"]["field"] == 0, "上一项 should move back"

    @case
    def adjust_row_selects_field(s):
        s.open_overlay(); s.wake_touch()
        s.tap(*find(s.scene(), "微调"))
        s.tap(80, field_rows(s)[3])         # 阴影 row
        assert s.scene()["menu"]["field"] == 3, "tapping a row should select that field"

    @case
    def adjust_steps_and_packs(s):
        s.open_overlay(); s.wake_touch()
        s.tap(80, rows(s)[0])
        s.tap(*find(s.scene(), "微调"))
        for _ in range(3):
            s.tap(*plus_center(s))
        sc = s.scene()
        assert sc["menu"]["adj"][0] == 3, f"three + taps -> +3, got {sc['menu']['adj']}"
        # contrast sits in bits 0..4, stored as value + 9.
        assert (sc["packed"] & 0x1F) == 12, f"contrast +3 -> 12, packed={sc['packed']:#x}"
        assert sc["packed"] >> 28 == 0, "bits 28+ must stay clear or the kernel drops it"
        for _ in range(5):
            s.tap(*minus_center(s))
        assert s.scene()["menu"]["adj"][0] == -2, "five - taps should walk back past zero"

    @case
    def adjust_back_returns_to_list(s):
        s.open_overlay(); s.wake_touch()
        s.tap(*find(s.scene(), "微调"))
        s.tap(*find(s.scene(), "完成"))
        sc = s.scene()
        assert sc["menu"]["mode"] == 0, "完成 should return to MODE_LIST"
        assert "微调" in {n["t"] for n in labels(sc)}, "list mode should show 微调 again"
        save_png(sc, OUT / "07-back-to-list.png")

    failures = 0

    @case
    def adjust_rapid_taps_reach_kernel(s):
        """Every discrete step must reach the kernel, even when tapped faster
        than the apply throttle.

        THE BUG THIS CATCHES: LOOK_ADJUSTED is throttled to 110 ms so a drag
        does not flood the kernel. But a discrete +/- step is final, and the
        commit path used to only write a log line instead of re-applying. Tapping
        + three times quickly therefore left packed at the first tap's value:
        the number on screen said +3 while the image never changed -- the UI
        claiming success is the worst failure mode there is.
        """
        s.open_overlay(); s.wake_touch()
        s.tap(80, rows(s)[0])
        s.tap(*find(s.scene(), "微调"))
        px, py = plus_center(s)
        for expect in range(1, 6):
            s.tap(px, py)                 # settle 40+40 ms < the 110 ms throttle
            sc = s.scene()
            got_adj = sc["menu"]["adj"][0]
            got_packed = sc["packed"] & 0x1F
            assert got_adj == expect, f"tap {expect}: adj is {got_adj}"
            assert got_packed == expect + 9, (
                f"tap {expect}: packed field is {got_packed}, expected "
                f"{expect + 9} -- the step was throttled out and never re-applied")

    for fn in checks:
        sim = Sim()
        try:
            fn(sim)
            print(f"[OK   ] {fn.__name__}")
        except AssertionError as exc:
            failures += 1
            print(f"[FAIL ] {fn.__name__}  ->  {exc}")
        except Exception as exc:                       # noqa: BLE001
            failures += 1
            print(f"[ERROR] {fn.__name__}  ->  {type(exc).__name__}: {exc}")

    print(f"\n{len(checks) - failures}/{len(checks)} passed, PNGs in {OUT}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
