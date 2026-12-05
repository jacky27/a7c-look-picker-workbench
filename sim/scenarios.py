"""Headless scenario run over the real overlay code.

    python sim/scenarios.py

Each scenario pokes the DLL exactly the way the camera would (MENU sample,
touch down/up, virtual clock), then asserts on what came back out of the C
state machine.

Two rules keep this suite from going red for the wrong reason:

  * **Geometry is read back out of the scene.** No layout constant is
    duplicated here, so moving a key or a row just moves the target.
  * **Content comes from the model, not from a copy of it.** `Sim.model()`
    exports the look table, the group table and the field table straight out of
    look_menu.c, so "row 3 of group 标准 is Provia" is derived, never typed in.
    The old suite hard-coded "上一页 + 5 rows + 下一页 + card" and "row N -> slot
    N"; grouping (v3.41) and the group-name key (v3.42/44) made both lies at
    once and 10 cases failed with nothing broken.

What is asserted is therefore behaviour: does a tap do what the model says it
should, do the edges hold, does the state machine stay consistent. Copy and
layout are free to change.

This is the part that can be trusted without a body in hand; what it cannot
prove is listed in sim/README.md.
"""
import ctypes
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from render import save_png          # noqa: E402
from simlib import Sim               # noqa: E402

OUT = HERE / "build"

MODE_LIST, MODE_ADJUST, MODE_CHOOSE = 0, 1, 2


def hint_text():
    """Copy of the reserved row in the 「自定义」 group, read from the source.

    The model exports the row's *id* but not its wording, so this one string
    has to be known here -- and it is worth asserting: the row is deliberately
    not tappable, so if it ever reads like an entry the user will tap it and
    get nothing.

    It is *read*, not typed in. It used to be the literal 「（预留）」, and when
    v3.55 renamed it to 「（还没有存档）」 the suite went red on two cases that
    were describing a product that had simply moved on. Copy is not a contract;
    "the row says whatever the source says" is.
    """
    if not hasattr(hint_text, "_cache"):
        import build as _build                       # sim/build.py, same dir
        root = _build.find_upstream(None)
        assert root, "no main project source found; cannot read the hint copy"
        src = (root / "src" / "look_ui.c").read_text(encoding="utf-8")
        # GROUP_HINT is tested more than once (the accent bar, then the text),
        # and only the text branch carries a literal -- so walk every block and
        # keep the first that actually draws something.
        lit = None
        for blk in re.finditer(r"if \(item == GROUP_HINT\)\s*\{(.*?)\}\s*else if",
                               src, re.S):
            lit = re.search(r'"([^"]*)"', blk.group(1))
            if lit:
                break
        assert lit, "no GROUP_HINT branch in look_ui.c draws a string literal"
        hint_text._cache = lit.group(1)
    return hint_text._cache


# --------------------------------------------------------------------------
# scene readers -- geometry only, never copy
# --------------------------------------------------------------------------

def labels(scene):
    return [n for n in scene["nodes"] if n["k"] == 2 and n.get("t")]


def _mid(n):
    return (round(n["x"] + n["w"] / 2), round(n["y"] + n["h"] / 2))


def _band_mid(ns):
    """Centre of the union of a band of labels (a key may hold several)."""
    x0 = min(n["x"] for n in ns)
    x1 = max(n["x"] + n["w"] for n in ns)
    y0 = min(n["y"] for n in ns)
    y1 = max(n["y"] + n["h"] for n in ns)
    return (round((x0 + x1) / 2), round((y0 + y1) / 2))


def strip_width(scene):
    """Width of the opaque left column, measured off its background slab.

    It used to be the literal 152. Reading it back means a strip that grows or
    narrows moves every strip target with it instead of silently tapping the
    live view."""
    slabs = [n for n in scene["nodes"]
             if n["k"] == 1 and n["x"] <= 0.5 and n["h"] >= 400 and n["w"] > 40]
    assert slabs, "strip background slab not found in the scene"
    return max(n["w"] for n in slabs)


def strip_labels(scene):
    w = strip_width(scene)
    return sorted((n for n in labels(scene) if n["x"] + n["w"] / 2 < w),
                  key=lambda n: (n["y"], n["x"]))


def _bands(ls, tol=4):
    """Group labels that share a y band -- one band per key or row.

    The group key draws three labels (`<`, the name, `>`) on the same line; a
    band is one control, so they must not be mistaken for three rows."""
    out = []
    for n in ls:
        if out and abs(n["y"] - out[-1][-1]["y"]) <= tol:
            out[-1].append(n)
        else:
            out.append([n])
    return out


def corner_keys(s):
    """(exit_xy, native_xy) of the two top-band keys, by position not by text.

    They were labelled 关 / 原, then 离开 / 原色. Their wording is copy; their
    *place* is the contract (exit at the top right, look-off immediately left
    of it). Anything else landing in that band is a regression worth failing on.
    """
    nodes = [n for n in labels(s.scene()) if 0 < n["y"] < 70 and n["x"] > 150]
    if len(nodes) != 2:
        raise AssertionError(f"expected 2 top-band keys on the right, got "
                             f"{[(n['t'], n['x']) for n in nodes]}")
    nodes.sort(key=lambda n: n["x"])
    return _mid(nodes[1]), _mid(nodes[0])       # (exit, native)


def _step_glyphs(s):
    """(minus_xy, plus_xy) of the 弱 / 强 step buttons, read off the drawn bars.

    Both are drawn as two bars in 微调 mode. The knob pointer is *also* a thin
    vertical bar, and the old rule ("vertical bar right of x=560") only held in
    微调 -- in 列表 the buttons are not drawn as glyphs at all, and the same
    lookup silently returned the knob. So: take the horizontal bars as the two
    glyphs, and pair the right-most one with the vertical bar that sits on it.

    The bars are near-white (230,236,242); dividers are grey and the accent
    rules orange, so all three channels must be bright -- checking red alone
    also passed the orange selection line.
    """
    bars = [n for n in s.scene()["nodes"]
            if n["k"] == 1 and min(n["c"][:3]) >= 200 and n["y"] > 400
            and (n["w"] <= 6 or n["h"] <= 6) and (n["w"] >= 14 or n["h"] >= 14)]
    horiz = sorted((n for n in bars if n["h"] <= 6), key=lambda n: n["x"])
    vert = [n for n in bars if n["w"] <= 6]
    if not horiz:
        raise AssertionError("no step-button bars drawn (列表 mode does not draw them)")
    minus = _mid(horiz[0])
    plus_h = horiz[-1]
    on_it = [n for n in vert
             if n["x"] + n["w"] > plus_h["x"] and n["x"] < plus_h["x"] + plus_h["w"]]
    plus = _band_mid([plus_h] + on_it)
    return minus, plus


def plus_center(s):
    return _step_glyphs(s)[1]


def minus_center(s):
    return _step_glyphs(s)[0]


def track(s):
    """(x_left, x_right, y) of the strength SLIDER's usable range.

    Probed, not measured: a press that enters drag mode (dragging == 1) is a
    slider hit, so scanning the bar band and keeping the drag-capable x range
    gives the real hot zone whatever it is drawn as.

    That matters because v3.48 changed both ends of it. The 弱/强 step buttons
    were removed, so the hot zone now spans the whole bottom bar, and the track
    itself went from 6 px to 16 px thick. The old lookup ("a panel 6-10 px tall
    in the bar band") matched neither any more and every slider case failed
    with "strength track not found" while the slider worked fine.

    The band is found from the bar slab rather than a hardcoded y, and the scan
    is bounded by that slab's own x range.
    """
    bar = [n for n in s.scene()["nodes"]
           if n["k"] == 1 and n["y"] > 400 and n["w"] >= 300 and n["h"] >= 20]
    if not bar:
        raise AssertionError("bottom bar slab not found")
    bar = max(bar, key=lambda n: n["w"])
    y = round(bar["y"] + bar["h"] / 2)
    x0, x1 = round(bar["x"]), round(bar["x"] + bar["w"])

    def hits_slider(x):
        s.touch(5, x, y)
        s.run(16)
        inside = s.scene()["menu"]["dragging"] == 1
        s.touch(6, x, y)
        s.run(16)
        return inside

    xs = [x for x in range(x0, x1 + 1) if hits_slider(x)]
    if not xs:
        raise AssertionError(f"no drag-capable x found in {x0}..{x1}")
    return min(xs), max(xs), y


# --------------------------------------------------------------------------
# model readers -- what *should* be on screen, derived from look_menu.c
# --------------------------------------------------------------------------

def group_items(s, sc):
    """Item ids of the current group, in row order.

    Read live from the model: since v3.46 a look expands into itself plus its
    saved slots, so the row list changes the moment something is saved. The
    model export already drops unused slots, so there is nothing to filter
    here -- and the custom group is no longer special, it just holds one
    reserved hint row.
    """
    m = s.model()
    return m["groups"][sc["menu"]["group"]]["items"]


def visible_items(s, sc):
    m = s.model()
    top = sc["menu"]["page"] * m["visible"]
    return group_items(s, sc)[top:top + m["visible"]]


def choose_base(sc):
    """The look whose three slots the overwrite picker is asking about."""
    return sc["menu"]["sel"] - 1


def row_count(s, sc):
    """How many rows the strip must draw right now.

    List mode: one per visible item (the group may be shorter than a screen).
    Adjust mode: one per imaging field.
    Choose mode: one per *used* slot -- the picker offers exactly the saves
    that exist, so with one save it is a one-row screen."""
    mode = sc["menu"]["mode"]
    if mode == MODE_ADJUST:
        return s.model()["adj_count"]
    if mode == MODE_CHOOSE:
        return sc["menu"]["custom_saves"][choose_base(sc)]
    return len(visible_items(s, sc))


def is_custom(m, item):
    """Is this a saved-slot id (CUSTOM_BASE + base*3 + slot)?

    The upper bound matters (v3.64). Setting ids live at 200, ABOVE
    custom_id_base, so a bare `>= 100` test classified 「UI透明度」 as a
    custom save and then decoded base = (200-100)/3 = 33 -- past the end of
    m->custom, which only has LOOK_COUNT(18) rows. That is how four cases
    died with "IndexError: list index out of range": the product was fine,
    the test's decoder was not.

    Kept as two comparisons rather than importing the product's enum order,
    because the point of this helper is to independently re-derive the id
    space and notice when the product changes it.
    """
    return m["custom_id_base"] <= item < m["setting_base"]


def is_setting(m, item):
    return item >= m["setting_base"]


def custom_parts(m, item):
    """(base_look_index, slot) behind a custom item id.

    The id is CUSTOM_BASE + base*CUSTOM_SLOTS + slot; the base look is *not*
    stored in the slot any more (storing it twice is how the two copies drift
    apart), so it is decoded from the id.
    """
    off = item - m["custom_id_base"]
    return off // m["custom_slots"], off % m["custom_slots"]


def row_texts(s, sc):
    """Expected row copy, rebuilt from the model + state (never typed in)."""
    m = s.model()
    menu = sc["menu"]
    if menu["mode"] == MODE_ADJUST:
        out = []
        for f in range(m["adj_count"]):
            v = menu["adj"][f]
            name = m["fields"][f]["name"]
            out.append(f"{name}  0" if v == 0 else f"{name}  {v:+d}")
        return out
    out = []
    for item in visible_items(s, sc):
        if item == m["group_hint"]:
            out.append(hint_text())
        elif is_setting(m, item):
            # 设置行（v3.64）：显示的是**透明度**（100 - 不透明度），
            # 所以默认档 10 显示 70%，而不是 30% —— 面板本来就 70% 透。
            pct = 100 - opacity_pct(m, menu["ui_tr"])
            out.append("UI透明度 %d%%" % pct if item == m["setting_ui_tr"] else "")
        elif not is_custom(m, item):
            out.append(m["looks"][item])
        else:
            base, slot = custom_parts(m, item)
            out.append(f"{m['looks'][base]}-v{slot + 1}")
    return out


def opacity_pct(m, tr):
    """档位 1..10 -> 面板不透明度百分比 30..60，独立复算 look_menu.c 的公式。

    Deliberately not reading the product's number: the whole point of the
    check is that the drawn percentage and the actual alpha agree. Re-deriving
    it here means a typo in either place shows up as a mismatch.
    """
    lo, hi = 30, 60
    tr = max(m["ui_tr_min"], min(m["ui_tr_max"], tr))
    span = m["ui_tr_max"] - m["ui_tr_min"]
    return lo + round((m["ui_tr_max"] - tr) * (hi - lo) / span)


def expected_slot(s, sc, row):
    """Kernel slot a row must push: the base look + 1.

    A custom row pushes its *parent* look's slot -- the slot is what the kernel
    grades with, the saved adj/strength ride along in the packed word.
    """
    m = s.model()
    item = visible_items(s, sc)[row]
    if not is_custom(m, item):
        return item + 1
    return custom_parts(m, item)[0] + 1


def _strip_slabs(scene):
    """Big panels inside the strip: keys, rows and the mode card."""
    w = strip_width(scene)
    return sorted((n for n in scene["nodes"]
                   if n["k"] == 1 and n["w"] >= 100 and n["h"] >= 40
                   and n["x"] + n["w"] / 2 < w and n["x"] > 0.5),
                  key=lambda n: (n["y"], n["x"]))


def uncaptioned_slabs(scene):
    """Strip slabs that carry no label at all.

    A key that draws as a blank bar is the failure mode this exists for: it
    looks like a row, it eats taps, and nothing on screen says what it does.
    The 「更多...」 key shipped one build with a zero-width label for exactly
    this reason (its caption width was measured from a buffer that had never
    been filled), and only a screenshot noticed.
    """
    labs = labels(scene)
    bad = []
    for p in _strip_slabs(scene):
        inside = [l for l in labs
                  if p["x"] <= l["x"] + l["w"] / 2 <= p["x"] + p["w"]
                  and p["y"] <= l["y"] + l["h"] / 2 <= p["y"] + p["h"]]
        if not inside:
            bad.append((round(p["x"]), round(p["y"]), round(p["w"]), round(p["h"])))
    return bad


def parts(s, sc=None):
    """{top, rows[], row_texts[], bottom, card} of the strip, from the scene.

    The strip is asserted to be: optionally the top key, N rows, optionally the
    bottom key, then the mode card. The card is the one band that is always
    there; the keys are not.

    "Optionally the top key" is v3.62's doing, and it is why this used to read
    `bands[0]` and quietly mis-describe the screen: adjust mode dropped its
    second nav key, so the strip there starts straight at row 0 and bands[0]
    was the first *field*, not a key. Three cases then compared a 5-label list
    against 4 fields + 「下一项」 and reported a product bug that did not exist.

    So the rows are located by content, not by position: N comes from the model,
    so does the copy of each row, and the window of N bands whose words match
    the model is the row block. Keys are whatever falls outside that window.
    A window that matches nothing falls back to the position-based guess, which
    is what makes the *caller's* assertion print the real diff instead of this
    helper raising something about band counts.
    """
    sc = sc if sc is not None else s.scene()
    n = row_count(s, sc)
    bands = _bands(strip_labels(sc))
    if len(bands) < 2:
        raise AssertionError(
            f"strip has {len(bands)} label bands: {[[x['t'] for x in b] for b in bands]}")
    card_band = bands[-1]
    cand = bands[:-1]
    row_bands, top_band, bottom_band = _row_window(s, sc, cand, n)
    rows = [_band_mid(b) for b in row_bands]
    card = _band_mid(card_band)
    bottom = None
    floor = rows[-1][1] if rows else card[1]
    slabs = [p for p in _strip_slabs(sc)
             if floor < p["y"] + p["h"] / 2 < card_band[0]["y"]]
    if slabs:
        bottom = _mid(slabs[-1])
    elif bottom_band:
        bottom = _band_mid(bottom_band)
    return {"top": _band_mid(top_band) if top_band else None,
            "rows": rows,
            "row_texts": [b[0]["t"] for b in row_bands],
            "bottom": bottom,
            "card": card}


def _row_window(s, sc, cand, n):
    """(row bands, top key band or None, bottom key band or None).

    Matches the model's own copy against each N-band window of the strip. Two
    keys straddling N rows give len(cand) == n + 2, one key gives n + 1, none
    gives n -- and only the copy says *which* of those bands is the key.
    """
    want = row_texts(s, sc)
    if len(cand) < n:
        raise AssertionError(
            f"strip carries {len(cand)} label bands above the card, the model "
            f"asks for {n} rows: {[[x['t'] for x in b] for b in cand]}")
    for i in range(len(cand) - n + 1):
        win = cand[i:i + n]
        if [b[0]["t"] for b in win] == want:
            top = cand[i - 1] if i > 0 else None
            after = cand[i + n:]
            return win, top, (after[-1] if after else None)
    # Nothing matched: keep going positionally so the caller's diff is the one
    # the reader sees. A blank caption is a real failure mode here (see
    # uncaptioned_slabs), and it must not turn into an index error.
    if len(cand) == n + 2:
        return cand[1:-1], cand[0], cand[-1]
    if len(cand) == n + 1:
        return cand[:-1], cand[0], cand[-1]
    return cand[:n], None, None


def tap_row(s, i, sc=None):
    s.tap(*parts(s, sc)["rows"][i])


def choose_bands(sc):
    """Label bands of the overwrite picker: top key, one per used slot, 取消.

    Its rows are *not* look rows, so `parts()` cannot describe it: the picker
    has no card (the card is disabled while a slot must be chosen), which means
    the bottom-most band is 取消 rather than the card.
    """
    return _bands(strip_labels(sc))


def choose_rows(s, sc):
    """Tap targets of the picker's slot rows, oldest first."""
    bands = choose_bands(sc)
    n = row_count(s, sc)
    assert len(bands) == n + 2, (
        f"picker should draw {n} slot rows between its top key and 取消, "
        f"got {[[x['t'] for x in b] for b in bands]}")
    return [_band_mid(b) for b in bands[1:1 + n]]


def choose_cancel(sc):
    return _band_mid(choose_bands(sc)[-1])


def group_with(s, pred):
    """Index of the first group whose *base* look count satisfies pred, or None.

    Counting base looks, not rows: saved slots make a group's row count vary
    with state, and a case that wants "a short group" means the table, not
    whatever happens to be saved right now.
    """
    m = s.model()
    for g, grp in enumerate(m["groups"]):
        if pred(len(grp["base"])):
            return g
    return None


def go_to_group(s, g):
    """Tap the group key until the strip shows group g (it only cycles forward)."""
    m = s.model()
    for _ in range(len(m["groups"]) + 1):
        if s.scene()["menu"]["group"] == g:
            return
        s.tap(*parts(s)["top"])


def main():
    checks = []

    def case(fn):
        checks.append(fn)
        return fn

    # ---- open / close ---------------------------------------------------

    @case
    def long_press_opens(s):
        s.open_overlay()
        sc = s.scene()
        assert sc["menu"]["visible"] == 1, "overlay did not open"
        assert sc["menu"]["mode"] == MODE_LIST, "must open in list mode"
        assert len(sc["nodes"]) > 20, f"only {len(sc['nodes'])} widgets drawn"
        p = parts(s, sc)
        assert len(p["rows"]) == row_count(s, sc) > 0, "opened on an empty strip"
        save_png(sc, OUT / "01-opened.png")

    @case
    def long_press_closes(s):
        s.open_overlay(); s.close_overlay()
        assert s.scene()["menu"]["visible"] == 0, "second long press did not close"

    @case
    def short_press_ignored(s):
        s.menu(True); s.run(900); s.menu(False); s.run(200)
        assert s.scene()["menu"]["visible"] == 0, "900 ms must not open the overlay"

    # ---- the strip is what the model says it is -------------------------

    @case
    def strip_matches_model_for_every_group(s):
        """Row count and row copy per group, both read from the model.

        This is the case the old suite could not express: it assumed 5 rows and
        a fixed page order. Now it walks the group ring and checks that whatever
        the table says is exactly what got drawn -- no phantom rows, no
        duplicates from wrapping, no row that belongs to another group.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        start = s.scene()["menu"]["group"]
        for _ in range(len(m["groups"])):
            sc = s.scene()
            g = sc["menu"]["group"]
            p = parts(s, sc)
            assert len(p["rows"]) == row_count(s, sc), f"group {g}: row count"
            got = p["row_texts"]
            assert got == row_texts(s, sc), (
                f"group {g} ({m['groups'][g]['name']}): rows {got} != "
                f"model {row_texts(s, sc)}")
            s.tap(*p["top"])
        assert s.scene()["menu"]["group"] == start, "group ring did not close"

    @case
    def every_slab_is_captioned(s):
        """No interactive slab may render without a caption, in either mode.

        A blank key is worse than a missing one: it occupies a tap zone, it
        looks like a row, and nothing says what it does. This is checked in both
        modes because the two draw different keys.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        for _ in range(len(m["groups"])):
            bad = uncaptioned_slabs(s.scene())
            assert not bad, f"list mode: blank slab(s) at {bad}"
            s.tap(*parts(s)["top"])
        s.tap(*parts(s)["card"])             # into adjust
        bad = uncaptioned_slabs(s.scene())
        assert not bad, f"adjust mode: blank slab(s) at {bad}"

    @case
    def no_group_holds_more_looks_than_a_screen(s):
        """GROUP_MAX is a hard constraint on *looks*, not on rows.

        A group may draw more rows than fit -- three saved versions under each
        look will do that -- and then it pages, which is what the bottom key is
        for. What must never happen is a group whose base table alone overflows
        a screen, because then the paging keys are the only way to reach a look
        that should have been visible.
        """
        m = s.model()
        for g, grp in enumerate(m["groups"]):
            assert len(grp["base"]) <= m["group_max"], (
                f"group {grp['name']} has {len(grp['base'])} looks, "
                f"more than GROUP_MAX ({m['group_max']})")
            assert len(grp["base"]) <= m["visible"], (
                f"group {grp['name']} has {len(grp['base'])} looks, "
                f"more than one screen ({m['visible']})")

    # ---- picking a row --------------------------------------------------

    @case
    def single_tap_applies(s):
        # v3.22 dropped the double-tap commit: one tap is the whole gesture.
        s.open_overlay(); s.wake_touch()
        sc = s.scene()
        row = min(2, row_count(s, sc) - 1)
        want = expected_slot(s, sc, row)
        s.tap(*parts(s, sc)["rows"][row])
        sc = s.scene()
        assert sc["applies"] == 1, f"one tap must apply once, got {sc['applies']}"
        assert sc["slot"] == want, f"row {row} -> slot {want}, got {sc['slot']}"
        assert sc["menu"]["sel"] == want, sc["menu"]
        assert sc["dbg"][4] == 0, "dbg[4] must be 0 (kernel accepted)"

    @case
    def repeat_tap_same_row(s):
        s.open_overlay(); s.wake_touch()
        sc = s.scene()
        row = min(1, row_count(s, sc) - 1)
        xy = parts(s, sc)["rows"][row]
        want = expected_slot(s, sc, row)
        s.tap(*xy)
        first = s.scene()["applies"]
        s.run(700)                          # no window any more: time must not matter
        s.tap(*xy)
        sc = s.scene()
        assert sc["applies"] == first + 1, f"each tap applies, got {sc['applies']}"
        assert sc["slot"] == want, f"same row -> slot {want}, got {sc['slot']}"

    @case
    def tap_two_rows_in_a_row(s):
        s.open_overlay(); s.wake_touch()
        sc = s.scene()
        n = row_count(s, sc)
        assert n >= 2, "need a group with two rows for this case"
        r = parts(s, sc)["rows"]
        s.tap(*r[0])
        assert s.scene()["slot"] == expected_slot(s, sc, 0)
        s.tap(*r[n - 1])
        assert s.scene()["slot"] == expected_slot(s, sc, n - 1), "second tap must win"

    @case
    def pick_first_row(s):
        s.open_overlay(); s.wake_touch()
        sc = s.scene()
        s.tap(*parts(s, sc)["rows"][0])
        sc = s.scene()
        want = expected_slot(s, sc, 0)
        assert sc["slot"] == want and sc["menu"]["sel"] == want, (
            f"row 0 -> slot {want}, got slot {sc['slot']} / sel {sc['menu']['sel']}")
        assert sc["packed"] >> 24 == s.model()["strength_default"], (
            "default strength rides in bits 24..31")
        assert sc["dbg"][4] == 0, "dbg[4] must be 0 (kernel accepted)"
        save_png(sc, OUT / "02-picked.png")
        # the same frame with the look actually applied, i.e. what the finder shows
        save_png(sc, OUT / "02b-picked-graded.png", slot=sc["slot"],
                 strength=sc["menu"]["strength"])

    @case
    def empty_row_is_inert(s):
        """A row the model has no item for must not react.

        v3.43 stopped wrapping rows round to the first looks, so short groups
        leave blank bands. A blank band that still applied something would be
        the "looks like a button, does nothing / does something" failure in its
        worst form -- an invisible target that changes the picture.
        """
        m = s.model()
        g = group_with(s, lambda n: 2 <= n < m["visible"])
        assert g is not None, "no group is both short and non-empty"
        s.open_overlay(); s.wake_touch()
        go_to_group(s, g)
        sc = s.scene()
        rows = parts(s, sc)["rows"]
        assert len(rows) >= 2, "need two drawn rows to measure the row pitch"
        pitch = rows[1][1] - rows[0][1]
        blank = (rows[0][0], rows[-1][1] + pitch)
        before = s.scene()
        s.tap(*blank)
        after = s.scene()
        assert after["applies"] == before["applies"], "blank row applied something"
        assert after["menu"]["sel"] == before["menu"]["sel"], "blank row changed sel"
        assert after["slot"] == before["slot"], "blank row pushed a slot"

    # ---- the two nav keys ----------------------------------------------

    @case
    def settings_group_holds_one_setting_not_a_look(s):
        """「设置」is the last stop of the ring and its row is not a look (v3.64).

        Two failure modes this pins down, both of which the first draft had:

        1. The settings group's `items` is NULL in look_menu.c's table, so any
           loop that walks `items` without skipping it dereferences NULL[0].
           `look_menu_open` -- the "jump to the group holding the current look"
           path -- did exactly that.

        2. A setting id (200) is numerically ABOVE CUSTOM_BASE (100), so the
           "is this a saved slot?" test `item >= CUSTOM_BASE` said yes, decoded
           base = 33 and read m->custom[33][...] past the 18-row array. That is
           an out-of-bounds read, not a cosmetic bug, and it is why the suite
           died with IndexError rather than a wrong-looking screen.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        names = [g["name"] for g in m["groups"]]
        assert m["group_settings"] == len(m["groups"]) - 1, (
            f"设置 must be the LAST group in the ring, index "
            f"{m['group_settings']} of {len(m['groups'])}")
        assert names[m["group_settings"]] == "设置", f"group names: {names}"

        # Walk the whole ring to reach it, the way a user does.
        for _ in range(m["group_settings"]):
            s.tap(*parts(s)["top"])
        sc = s.scene()
        assert sc["menu"]["group"] == m["group_settings"], "did not land on 设置"
        p = parts(s, sc)
        assert len(p["rows"]) == 1, (
            f"设置 holds one row (UI透明度), got {len(p['rows'])}: {p['row_texts']}")
        assert p["row_texts"] == ["UI透明度 70%"], (
            f"default row copy should read the 70% transparency that shipped "
            f"before this setting existed, got {p['row_texts']}")

        # Tapping the row must not become "select a look" -- sel stays put.
        before = s.scene()
        s.tap(*p["rows"][0])
        after = s.scene()
        assert after["slot"] == before["slot"], (
            f"the setting row must not change the active look: "
            f"{before['slot']} -> {after['slot']}")
        assert after["menu"]["adj"] == before["menu"]["adj"], (
            "the setting row must not reset the imaging fields")

    @case
    def settings_slider_moves_transparency_not_strength(s):
        """The bottom slider is shared, and that sharing leaked (v3.64).

        The bar drives `strength` in the look groups. In 设置 it has to drive
        `ui_tr` instead -- without touching strength, because strength is
        PUSHED TO THE KERNEL: a user adjusting how see-through the panel is
        must not silently change how much of the look is applied.

        The leak was real and not obvious: there are TWO write sites for that
        x-band, `look_menu_touch` (press) and `look_menu_drag` (every move).
        Fixing only the first made the press correct and then had the very
        next move write strength anyway -- measured: strength=1 AND ui_tr=1
        from a single drag to the left end.
        """
        s.open_overlay(); s.wake_touch()
        tap_row(s, 0)                        # a look, so strength means something
        m = s.model()
        strength0 = s.scene()["menu"]["strength"]
        for _ in range(m["group_settings"]):
            s.tap(*parts(s)["top"])
        assert s.scene()["menu"]["group"] == m["group_settings"]

        x0, x1, y = track(s)
        applies0 = s.scene()["applies"]
        # Drag across the whole band slowly: several move events, which is what
        # exercised the second write site.
        s.touch(5, x0 + 4, y); s.run(40)
        for frac in (0.25, 0.5, 0.75, 1.0):
            s.touch(5, int(x0 + (x1 - x0) * frac), y); s.run(30)
        s.touch(6, x1 - 2, y); s.run(140)

        sc = s.scene()
        assert sc["menu"]["ui_tr"] == m["ui_tr_max"], (
            f"dragging to the right end should reach the most transparent end "
            f"({m['ui_tr_max']}), got {sc['menu']['ui_tr']}")
        assert sc["menu"]["strength"] == strength0, (
            f"the setting slider must NOT touch strength: {strength0} -> "
            f"{sc['menu']['strength']}")
        assert sc["applies"] == applies0, (
            "transparency is UI-only; it must not push anything to the kernel")

        # And back to the solid end.
        s.touch(5, x0 + 2, y); s.run(40)
        s.touch(6, x0 + 2, y); s.run(140)
        sc = s.scene()
        assert sc["menu"]["ui_tr"] == m["ui_tr_min"], (
            f"left end should reach the most solid end ({m['ui_tr_min']}), "
            f"got {sc['menu']['ui_tr']}")
        assert sc["menu"]["strength"] == strength0, "strength drifted on the way back"

    @case
    def ui_transparency_scales_every_panel_and_keeps_the_layers(s):
        """Transparency must move all the chrome together, in proportion.

        Two things are easy to get wrong and both were thought about up front:

        * Scaling only some panels is worse than not scaling at all. The
          spec already records this: leaving the strip's plate opaque while
          making the rows see-through means you still see black, and the work
          was wasted (docs/07-ui-spec.md, "左栏底板也必须一起透明").

        * Flattening every panel to one alpha destroys the layering the whole
          visual language rests on -- the paging keys are deliberately denser
          than the rows so they read as chrome rather than as another row.
          So the check is on the RATIO, not just "bigger than before".

        Also asserts the default is bit-identical to v3.63: opening the
        overlay must draw exactly the alphas that shipped before this setting
        existed, or every screenshot and every measured contrast figure in the
        docs silently becomes wrong.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        for _ in range(m["group_settings"]):
            s.tap(*parts(s)["top"])

        def panel_alphas():
            sc = s.scene()
            bg = [n for n in sc["nodes"] if n["k"] == 1 and n["x"] <= 0.5
                  and n["h"] >= 400 and n["w"] > 40]
            card = [n for n in sc["nodes"] if n["k"] == 1 and n["x"] < 10
                    and 430 <= n["y"] <= 460 and n["w"] > 100]
            assert bg and card, "could not find the strip plate / bottom card"
            return bg[0]["c"][3], card[0]["c"][3]

        # v3.63's numbers. Hard-coded ON PURPOSE: this is the compatibility
        # promise, so reading them back from the product would make the check
        # tautological.
        BASE_BG, BASE_CARD = 77, 85
        bg0, card0 = panel_alphas()
        assert (bg0, card0) == (BASE_BG, BASE_CARD), (
            f"default transparency must reproduce v3.63 exactly: plate "
            f"{bg0} (want {BASE_BG}), card {card0} (want {BASE_CARD})")

        x0, x1, y = track(s)
        s.touch(5, x0 + 2, y); s.run(40)
        s.touch(6, x0 + 2, y); s.run(140)
        bg1, card1 = panel_alphas()
        assert bg1 > bg0 and card1 > card0, (
            f"the solid end must make the panels more opaque: plate {bg0}->{bg1}, "
            f"card {card0}->{card1}")
        # Ratio preserved within a rounding step.
        assert abs(bg1 * BASE_CARD - card1 * BASE_BG) <= BASE_BG, (
            f"panels must scale in proportion, not flatten: plate {bg0}->{bg1} "
            f"and card {card0}->{card1} no longer keep the "
            f"{BASE_BG}:{BASE_CARD} relationship")
        # And the spec's readability floor: 60% opaque at the solid end.
        assert opacity_pct(m, s.scene()["menu"]["ui_tr"]) == 60, (
            "the solid end should be 60% opaque (the value the readability "
            "table in docs/07-ui-spec.md needs to clear 2.8:1 over white)")

    @case
    def group_key_cycles_and_never_applies(s):
        """Top key = next group, cyclic, and it is navigation only.

        It must not touch the kernel: switching group is browsing, and a browse
        that re-applied a look would change the photo the user is framing.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        n = len(m["groups"])
        start = s.scene()
        seen = [start["menu"]["group"]]
        for _ in range(n):
            before = s.scene()
            s.tap(*parts(s)["top"])
            sc = s.scene()
            want = (before["menu"]["group"] + 1) % n
            assert sc["menu"]["group"] == want, (
                f"group key: {before['menu']['group']} -> {want}, got {sc['menu']['group']}")
            assert sc["menu"]["page"] == 0, "switching group must reset the page"
            assert sc["applies"] == before["applies"], "group key must not apply"
            assert sc["slot"] == before["slot"], "group key must not push a slot"
            seen.append(sc["menu"]["group"])
        assert sorted(seen[:-1]) == list(range(n)), f"ring skipped a group: {seen}"
        assert seen[-1] == start["menu"]["group"], f"ring did not close: {seen}"
        save_png(s.scene(), OUT / "03-group-ring.png")

    @case
    def paging_key_is_inert_while_a_group_fits_one_screen(s):
        """Bottom key = in-group paging. With one page there is nothing to page
        to, so it must do exactly nothing -- not wrap, not switch group."""
        s.open_overlay(); s.wake_touch()
        m = s.model()
        for _ in range(len(m["groups"])):
            sc = s.scene()
            size = len(group_items(s, sc))
            pages = max(1, -(-size // m["visible"]))
            assert sc["menu"]["group_pages"] == pages, (
                f"group_pages {sc['menu']['group_pages']} != {pages} for {size} rows")
            before = s.scene()
            s.tap(*parts(s)["bottom"])
            after = s.scene()
            if pages == 1:
                assert after["menu"]["page"] == before["menu"]["page"], (
                    "single-page group must not page")
                assert after["menu"]["group"] == before["menu"]["group"], (
                    "paging key must not switch group")
                assert after["applies"] == before["applies"], "paging key applied"
            else:
                assert after["menu"]["page"] == (before["menu"]["page"] + 1) % pages, (
                    "multi-page group must cycle")
            s.tap(*parts(s)["top"])

    # ---- strength slider ------------------------------------------------

    @case
    def slider_left_end(s):
        s.open_overlay(); s.wake_touch()
        x0, x1, y = track(s)
        s.tap(x0, y)
        sc = s.scene()
        assert sc["menu"]["strength"] == s.model()["strength_min"], (
            f"left end -> {s.model()['strength_min']}, got {sc['menu']['strength']}")
        assert sc["packed"] >> 24 == sc["menu"]["strength"]

    @case
    def slider_right_end(s):
        s.open_overlay(); s.wake_touch()
        x0, x1, y = track(s)
        s.tap(x1 - 2, y)
        sc = s.scene()
        assert sc["menu"]["strength"] == s.model()["strength_max"], (
            f"right end -> {s.model()['strength_max']}, got {sc['menu']['strength']}")

    @case
    def slider_drag(s):
        s.open_overlay(); s.wake_touch()
        x0, x1, y = track(s)
        s.drag(x1 - 20, y, x0 + (x1 - x0) // 2, steps=10)
        sc = s.scene()
        st = sc["menu"]["strength"]
        lo, hi = s.model()["strength_min"], s.model()["strength_max"]
        assert lo < st < hi, f"drag should land mid-track, got {st}"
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

    # ---- the two corner keys -------------------------------------------

    @case
    def exit_key(s):
        s.open_overlay(); s.wake_touch()
        tap_row(s, 0)
        s.tap(*corner_keys(s)[0])
        assert s.scene()["menu"]["visible"] == 0, "关 must close the overlay"

    @case
    def native_key(s):
        s.open_overlay(); s.wake_touch()
        tap_row(s, 0)
        s.tap(*corner_keys(s)[1])
        sc = s.scene()
        assert sc["menu"]["visible"] == 1, "原 must keep the overlay open"
        assert sc["menu"]["sel"] == 0, "原 must switch the look off"
        assert sc["slot"] == 0, f"原 must push slot 0, got {sc['slot']}"
        save_png(sc, OUT / "05-native.png")

    @case
    def closed_overlay_ignores_touches(s):
        s.open_overlay(); s.wake_touch()
        sc = s.scene()
        row = parts(s, sc)["rows"][0]
        s.tap(*row)
        x0, _, ty = track(s)                 # probe the track before it disappears
        s.tap(*corner_keys(s)[0])
        assert s.scene()["menu"]["visible"] == 0, "overlay should be closed here"
        before = s.scene()["applies"]
        s.tap(x0 + 40, ty)
        s.tap(*row)
        assert s.scene()["applies"] == before, "taps while closed must not reach the kernel"

    # ---- adjust mode ----------------------------------------------------

    @case
    def adjust_mode_enters(s):
        s.open_overlay(); s.wake_touch()
        tap_row(s, 0)                        # pick a look first
        s.tap(*parts(s)["card"])             # bottom card: list -> adjust
        sc = s.scene()
        assert sc["menu"]["mode"] == MODE_ADJUST, f"mode should be adjust, got {sc['menu']}"
        assert sc["menu"]["field"] == 0, "should land on the first field"
        p = parts(s, sc)
        assert len(p["rows"]) == s.model()["adj_count"], (
            f"expected {s.model()['adj_count']} field rows, got {len(p['rows'])}")
        got = p["row_texts"]
        assert got == row_texts(s, sc), f"field rows {got} != {row_texts(s, sc)}"
        save_png(sc, OUT / "06-adjust.png")

    @case
    def adjust_field_navigates_without_wrapping(s):
        """One key walks the fields, and it is a ring (v3.62).

        This case used to assert the opposite -- "stop at both ends" -- because
        there were two keys (上一项/下一项) and a field list that did not loop.
        v3.62 cut it to a single bottom key that cycles, so the old assertions
        failed on a product that had deliberately changed.

        v3.63 changed the top key's MEANING without bringing the second nav key
        back: in 微调 it now says 取消. So the guard is no longer "there is no
        top key" -- that would forbid the cancel button the user asked for --
        but "the top key must not be a second way to walk fields". Two things
        would be a regression: a top label that names a field move, or the top
        key changing `field`. Both are asserted below.
        """
        s.open_overlay(); s.wake_touch()
        s.tap(*parts(s)["card"])             # into adjust
        n = s.model()["adj_count"]
        top = parts(s)["top"]
        assert top is not None, (
            "adjust mode needs a top key now: it is the only 取消, and without "
            "it the only way out is 完成, which saves what you just did")
        # row_texts holds the FIELD rows only; key captions are outside that
        # window by design. Look for the 取消 label directly.
        sc = s.scene()
        tx, ty = top
        cancel = [n for n in sc["nodes"] if n["k"] == 2 and n.get("t") == "取消"
                  and abs(n["y"] + n["h"] / 2 - ty) < 30 and n["x"] < 152]
        assert cancel, (
            f"the top key in adjust mode should read 取消; labels on screen: "
            f"{[n.get('t') for n in sc['nodes'] if n['k'] == 2 and n.get('t')]}")
        before = s.scene()["menu"]["field"]
        s.tap(*top)
        assert s.scene()["menu"]["field"] == before, (
            "the top key must not move the field cursor -- that is the bottom "
            "key's job, and two keys doing it is the v3.61 layout we removed")
        # The top key is 取消, so it leaves adjust entirely. Get back in and
        # walk the ring from there.
        s.tap(*parts(s)["card"])
        seen = []
        for _ in range(n):
            s.tap(*parts(s)["bottom"])
            seen.append(s.scene()["menu"]["field"])
        assert seen == list(range(1, n)) + [0], (
            f"one lap should visit 1..{n - 1} then wrap to 0, got {seen}")

    @case
    def adjust_cancel_reverts_every_field(s):
        """取消 must put back what was there when 微调 was entered.

        The five fields apply live -- dragging writes m->adj and pushes it to
        the kernel immediately -- so a cancel that only changed `mode` would
        leave the picture on the values you just rejected while the UI claims
        you left. That is the worst kind of button: it says one thing and the
        screen shows another.

        Also asserted: the revert has to be RE-PUSHED (applies goes up), not
        merely redrawn. A skipped LOOK_APPLIED is the exact bug v3.57 fixed in
        tick(); it would show up here as state that agrees and pixels that do
        not.
        """
        s.open_overlay(); s.wake_touch()
        tap_row(s, 0)                        # a look, so there is something to grade
        entry = s.scene()["menu"]
        entry_adj = list(entry["adj"])
        entry_strength = entry["strength"]
        s.tap(*parts(s)["card"])             # into adjust
        n = s.model()["adj_count"]

        # Move every field away from where it started, through the real slider.
        for i in range(n):
            s.tap(*parts(s)["rows"][i])      # select field i
            x0, x1, y = track(s)
            s.touch(5, x1 - 6, y); s.run(40)
            s.touch(6, x1 - 6, y); s.run(120)
        moved = s.scene()["menu"]
        assert list(moved["adj"]) != entry_adj, (
            f"this case needs the fields to actually move, still {moved['adj']}")

        applies_before = s.scene()["applies"]
        s.tap(*parts(s)["top"])              # 取消
        sc = s.scene()
        assert sc["menu"]["mode"] == MODE_LIST, (
            f"取消 must leave 微调, mode is {sc['menu']['mode']}")
        assert list(sc["menu"]["adj"]) == entry_adj, (
            f"取消 must restore the entry values: {sc['menu']['adj']} != {entry_adj}")
        assert sc["menu"]["strength"] == entry_strength, (
            f"取消 must restore the entry strength: {sc['menu']['strength']} "
            f"!= {entry_strength}")
        assert sc["applies"] > applies_before, (
            "the revert must be re-pushed to the kernel, not just redrawn")
        assert not s.scene()["menu"]["custom_saves"][0], (
            "取消 must not write a custom slot")

    @case
    def adjust_cancel_and_done_differ(s):
        """完成 saves, 取消 does not. The two keys must not be the same key.

        The simplest way to "add a cancel button" is to make both top and
        bottom leave 微调 -- and then the pair is decorative, because they do
        identical things and the user has to guess which one keeps the work.
        This case pins the difference: same edits, two exits, two outcomes.
        """
        def edit_and_leave(exit_key):
            # open_overlay() drives a real long press on the MENU key, and the
            # server keeps state across a case: the second call found the
            # overlay already open, so the press CLOSED it and every later
            # tap landed on a closed screen (measured: "strip background slab
            # not found", i.e. no strip at all).
            #
            # close_overlay() is a TOGGLE, not a "make it closed" -- calling it
            # on a closed overlay opens it. So the state is read first.
            if s.scene()["menu"]["visible"]:
                s.close_overlay()
            s.open_overlay(); s.wake_touch()
            tap_row(s, 0)
            entry = list(s.scene()["menu"]["adj"])
            s.tap(*parts(s)["card"])
            s.tap(*parts(s)["rows"][0])
            x0, x1, y = track(s)
            s.touch(5, x1 - 6, y); s.run(40)
            s.touch(6, x1 - 6, y); s.run(120)
            edited = list(s.scene()["menu"]["adj"])
            assert edited != entry, "the edit did not take"
            # Re-read the strip: the card/top positions are the same, but going
            # through parts() again keeps this from depending on a stale copy.
            p = parts(s)
            assert p[exit_key] is not None, f"no {exit_key} key to press"
            s.tap(*p[exit_key])
            sc = s.scene()
            assert sc["menu"]["mode"] == MODE_LIST, (
                f"{exit_key} did not leave 微调, mode={sc['menu']['mode']}")
            return entry, edited, list(sc["menu"]["adj"])

        e1, moved1, kept = edit_and_leave("card")       # 完成
        assert kept == moved1, (
            f"完成 must keep the edit: {kept} != {moved1}")
        e2, moved2, reverted = edit_and_leave("top")    # 取消
        assert reverted == e2, (
            f"取消 must drop the edit: {reverted} != {e2}")
        assert moved1 == moved2, "the two runs should produce the same edit"

    @case
    def adjust_row_selects_field(s):
        s.open_overlay(); s.wake_touch()
        s.tap(*parts(s)["card"])             # into adjust
        n = s.model()["adj_count"]
        row = min(3, n - 1)
        tap_row(s, row)
        assert s.scene()["menu"]["field"] == row, "tapping a row should select that field"

    @case
    def adjust_steps_and_packs(s):
        s.open_overlay(); s.wake_touch()
        tap_row(s, 0)
        s.tap(*parts(s)["card"])             # into adjust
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
    def adjust_steps_stop_at_the_model_limits(s):
        """+ / - must clamp at ADJ_MIN / ADJ_MAX (and 0 for the one-way field),
        never wrap and never write a value the kernel would reject."""
        s.open_overlay(); s.wake_touch()
        m = s.model()
        s.tap(*parts(s)["card"])
        for _ in range(m["adj_max"] - m["adj_neutral"] + 3):
            s.tap(*plus_center(s))
        sc = s.scene()
        hi = 9 if m["fields"][0]["one_way"] else m["adj_max"]
        assert sc["menu"]["adj"][0] == hi, f"clamp high: {sc['menu']['adj'][0]} != {hi}"
        for _ in range(2 * m["adj_max"] + 4):
            s.tap(*minus_center(s))
        sc = s.scene()
        lo = 0 if m["fields"][0]["one_way"] else m["adj_min"]
        assert sc["menu"]["adj"][0] == lo, f"clamp low: {sc['menu']['adj'][0]} != {lo}"

    @case
    def adjust_back_returns_to_list(s):
        s.open_overlay(); s.wake_touch()
        s.tap(*parts(s)["card"])             # into adjust
        s.tap(*parts(s)["card"])             # the same card now means "done"
        sc = s.scene()
        assert sc["menu"]["mode"] == MODE_LIST, "the card should return to list mode"
        save_png(sc, OUT / "07-back-to-list.png")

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
        tap_row(s, 0)
        s.tap(*parts(s)["card"])             # into adjust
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

    # ---- custom slots ---------------------------------------------------

    def save_under_row0(s, steps):
        """Pick row 0's look, change adj[0] by `steps`, and 完成.

        Returns (base_look_index, adj, strength) as they were at save time.
        Since v3.46 this stores into *that look's own* three slots and the
        group does not move -- the saved row appears directly under its parent.
        """
        m = s.model()
        tap_row(s, 0)
        base = s.scene()["menu"]["sel"] - 1
        s.tap(*parts(s)["card"])             # into adjust
        for _ in range(steps):
            s.tap(*plus_center(s))
        want_adj = list(s.scene()["menu"]["adj"])
        want_strength = s.scene()["menu"]["strength"]
        s.tap(*parts(s)["card"])             # 完成 -> save
        mode = s.scene()["menu"]["mode"]
        assert mode in (MODE_LIST, MODE_CHOOSE), (
            f"完成 must leave adjustment; mode is {mode}"
            + (" (choose mode means the slots were already full)" if mode == MODE_CHOOSE else ""))
        return base, want_adj, want_strength

    @case
    def neutral_adjust_saves_nothing(s):
        """Leaving adjust without touching anything must not burn a slot."""
        s.open_overlay(); s.wake_touch()
        m = s.model()
        tap_row(s, 0)
        before = s.scene()
        s.tap(*parts(s)["card"])             # into adjust
        s.tap(*parts(s)["card"])             # out again, nothing changed
        sc = s.scene()
        assert sum(sc["menu"]["custom_saves"]) == 0, (
            f"a no-op visit saved a slot: {sc['menu']['custom_saves']}")
        assert sc["menu"]["group"] == before["menu"]["group"], "group must not move"
        assert len(parts(s, sc)["rows"]) == row_count(s, sc), (
            "a no-op save must not change the row count")

    @case
    def saved_slot_hangs_under_its_parent(s):
        """A save must appear directly under the look it was saved from.

        v3.46 moved the slots from a separate 「自定义」 group to three slots per
        look. The row order is the contract: parent first, then its v1/v2/v3 in
        slot order. If a saved row ever landed somewhere else the user would be
        looking for their version in the wrong place.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        base, _adj, _st = save_under_row0(s, 2)
        sc = s.scene()
        items = group_items(s, sc)
        assert m["custom_id_base"] in items, (
            f"the saved slot is not in this group at all: {items}")
        assert items.index(m["custom_id_base"]) == items.index(base) + 1, (
            f"slot must sit directly under its parent {base}, got {items}")
        assert sum(sc["menu"]["custom_saves"]) == 1, (
            f"expected exactly one saved slot: {sc['menu']['custom_saves']}")
        assert sc["menu"]["custom_saves"][base] == 1, (
            f"the save must be counted under look {base}: {sc['menu']['custom_saves']}")

    @case
    def custom_slot_round_trips(s):
        """完成 with real changes stores adj + strength, and tapping the row
        restores both along with the parent look."""
        s.open_overlay(); s.wake_touch()
        m = s.model()
        base, want_adj, want_strength = save_under_row0(s, 2)
        sc = s.scene()
        assert sc["menu"]["sel"] == base + 1, "saving must not change the look"

        # move the strength somewhere else, then come back to the saved row
        x0, _x1, ty = track(s)
        s.tap(x0, ty)
        assert s.scene()["menu"]["strength"] != want_strength, "strength did not move"
        rows = parts(s)["rows"]
        saved = [i for i, it in enumerate(visible_items(s, s.scene()))
                 if is_custom(m, it)]
        assert saved, f"no custom row drawn: {visible_items(s, s.scene())}"
        s.tap(*rows[saved[0]])
        sc = s.scene()
        assert sc["menu"]["sel"] == base + 1, (
            f"slot must restore look {base + 1}, got {sc['menu']['sel']}")
        assert list(sc["menu"]["adj"]) == want_adj, (
            f"slot must restore adj {want_adj}, got {sc['menu']['adj']}")
        assert sc["menu"]["strength"] == want_strength, (
            f"slot must restore strength {want_strength}, got {sc['menu']['strength']}")
        save_png(sc, OUT / "08-custom.png")

    @case
    def full_slots_ask_before_overwriting(s):
        """A fourth save must not silently eat a slot (v3.53).

        The old contract was LRU-silent: the oldest slot was replaced and the
        user was told "已存为 v2" -- a look they had tuned and could no longer
        get back, with nothing on screen saying it was gone. v3.53 replaced it
        with a picker, so what is asserted here is the *asking*: a fourth save
        enters choose mode with one row per existing slot, 取消 goes back to the
        values still being edited, and picking a row writes exactly that slot
        while the count stays capped.

        Every save uses a *different* adj value on purpose -- identical
        parameters are de-duplicated by save_custom, so saving the same thing
        three times would (correctly) still leave one slot in use.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        slots = m["custom_slots"]
        base = None
        for i in range(slots):
            base, _adj, _st = save_under_row0(s, i + 1)
            assert s.scene()["menu"]["custom_saves"][base] == i + 1, (
                f"save {i}: slot count should be {i + 1}, "
                f"got {s.scene()['menu']['custom_saves'][base]}")
        assert slots >= 2, "this case needs at least two slots to mean anything"

        # --- 4th save: ask, do not recycle -------------------------------
        base, want_adj, _st = save_under_row0(s, slots + 2)
        sc = s.scene()
        assert sc["menu"]["mode"] == MODE_CHOOSE, (
            f"a save into full slots must ask which one to overwrite, "
            f"mode is {sc['menu']['mode']}")
        assert sc["menu"]["custom_saves"][base] == slots, (
            f"the picker must not have written anything yet: "
            f"{sc['menu']['custom_saves']}")
        assert row_count(s, sc) == slots, (
            f"the picker should offer one row per used slot ({slots}), "
            f"got {row_count(s, sc)}")

        # --- 取消 keeps the values being edited ---------------------------
        s.tap(*choose_cancel(sc))
        sc = s.scene()
        assert sc["menu"]["mode"] == MODE_ADJUST, (
            f"取消 must go back to the adjustment being edited, "
            f"mode is {sc['menu']['mode']}")
        assert list(sc["menu"]["adj"]) == want_adj, (
            f"取消 must not lose the pending values: {sc['menu']['adj']} "
            f"!= {want_adj}")
        assert sc["menu"]["custom_saves"][base] == slots, (
            "取消 must not have written a slot")

        # --- back to the picker and overwrite the oldest ------------------
        s.tap(*parts(s, sc)["card"])                 # 完成 again -> picker
        sc = s.scene()
        assert sc["menu"]["mode"] == MODE_CHOOSE, (
            f"完成 with full slots must ask again, mode is {sc['menu']['mode']}")
        s.tap(*choose_rows(s, sc)[0])                # overwrite v1
        sc = s.scene()
        assert sc["menu"]["mode"] == MODE_LIST, (
            f"picking a slot must finish the save, mode is {sc['menu']['mode']}")
        assert sc["menu"]["custom_saves"][base] == slots, (
            f"overwriting must not grow the slot count: "
            f"{sc['menu']['custom_saves']}")
        assert sc["menu"]["adj"] == want_adj, (
            f"the overwritten slot must hold the newest values: "
            f"{sc['menu']['adj']} != {want_adj}")
        items = group_items(s, sc)
        drawn = sum(1 for it in items if is_custom(m, it))
        assert drawn == slots, f"drawn custom rows != used slots: {items}"

    # ---- what the kernel does with the submission -----------------------
    #
    # Until now the fake kernel returned 0 unconditionally, so the whole
    # "the body refuses your write" half of the contract was untestable here.
    # These three cases are that half. The rules they assert are the module's
    # own guards, read out of its disassembly (docs/04-kernel-protocol.md
    # §7.2/§7.8), not guesses.

    @case
    def kernel_refuses_every_slot_when_the_catalog_is_empty(s):
        """catalog_count == 0 must reject every slot, and the overlay must say so.

        This is the field failure that most looks like a broken UI: the panel
        opens, rows highlight, taps land -- and the picture never changes,
        because zvc_all_sel1.elf never ran and FD_APPLY answers -EINVAL for
        every slot. A simulator that always says "applied" cannot reproduce it,
        which is how it stayed invisible for so long.

        The assertion is on what the OVERLAY recorded, not on the fake kernel:
        dbg[4] is where look_ui.c stores the raw return, so -22 there proves
        the failure reached the UI rather than dying silently in the stub.
        """
        s.open_overlay(); s.wake_touch()
        assert s.scene()["catalog"] == 18, (
            "a cold boot should leave the catalogue loaded with 18 records")
        s._d.sim_set_catalog_count(0)
        try:
            before = s.scene()
            tap_row(s, 0)
            sc = s.scene()
            assert sc["slot"] > 0, f"the tap should still push a slot, got {sc['slot']}"
            assert sc["rejects"] > before["rejects"], (
                "an empty catalogue must make the kernel refuse the write")
            assert sc["dbg"][4] == 0xFFFFFFEA, (
                f"dbg[4] must carry -EINVAL (0xFFFFFFEA), got {sc['dbg'][4]:#x}")
            assert sc["dbg"][7] > before["dbg"][7], (
                "the overlay's own failure counter must move too")
        finally:
            s._d.sim_set_catalog_count(18)
        tap_row(s, 1)
        sc = s.scene()
        assert sc["dbg"][4] == 0, (
            f"with the catalogue back, a normal slot must be accepted, "
            f"dbg[4]={sc['dbg'][4]:#x}")

    @case
    def kernel_refuses_slot_zero(s):
        """Slot 0 is not "off" -- the kernel rejects it.

        `d54: sub r3, r5, #1` underflows for slot 0, so `cmp r3, #23; bhi`
        takes the error branch. The shipped overlay sends slot 0 while nothing
        is selected and while A/B holds, so those writes legitimately fail and
        the picture simply keeps the last good slot.

        Worth asserting rather than "fixing": the -22 is expected behaviour, and
        a future change that made slot 0 succeed would mean the packed layout or
        the guard had moved.
        """
        s.open_overlay(); s.wake_touch()
        sc = s.scene()
        assert sc["menu"]["sel"] == 0, (
            f"this case needs nothing selected, sel={sc['menu']['sel']}")
        x0, x1, y = track(s)
        before = s.scene()
        s.touch(5, x0 + 20, y); s.touch(6, x0 + 20, y); s.run(120)
        sc = s.scene()
        assert sc["slot"] == 0, f"slot 0 should be on the wire, got {sc['slot']}"
        assert sc["dbg"][4] == 0xFFFFFFEA, (
            f"slot 0 must be refused with -EINVAL, got {sc['dbg'][4]:#x}")

    @case
    def kernel_guards_are_actually_guarding(s):
        """Poke the kernel boundary directly with what the UI never sends.

        The cases above prove the OVERLAY does not produce a bad word. That is
        not the same claim as "the kernel refuses a bad word", and the
        difference is not academic: deleting the bit28 guard from
        sim_kernel_apply() left every one of them green, because the UI clamps
        strength to 10 and simply never emits bit 28+. A gate that cannot go
        red is decoration, so this case calls the boundary the way a buggy or
        future build would.

        Verified to fail when any of the three guards is removed -- that is how
        it earned its place here.
        """
        d = s._d
        d.sim_kernel_apply.argtypes = [ctypes.c_int, ctypes.c_uint32]
        d.sim_kernel_apply.restype = ctypes.c_int

        ok = 0x0A6D2191                       # the neutral word, strength 10
        cases = [
            ("a legal word on a legal slot", 1, ok, 0),
            ("slot 0 (module: slot-1 underflows)", 0, ok, -22),
            ("slot -3", -3, ok, -22),
            ("slot 25 (above the 24-slot limit)", 25, ok, -22),
            ("strength in bit 28 (0xF0000000)", 1, 0xF0000000, -22),
            ("strength in bit 29 (0x20000000)", 1, 0x20000000, -22),
        ]
        for desc, slot, packed, want in cases:
            got = d.sim_kernel_apply(slot, packed)
            assert got == want, (
                f"kernel boundary: {desc} -> {got}, expected {want}")

        # And the catalogue limit, which is the one that depends on runtime
        # state rather than on a constant.
        d.sim_set_catalog_count(5)
        try:
            assert d.sim_kernel_apply(5, ok) == 0, "slot 5 of 5 must be accepted"
            assert d.sim_kernel_apply(6, ok) == -22, (
                "a slot above catalog_count must be refused")
        finally:
            d.sim_set_catalog_count(18)

    @case
    def strength_never_overflows_the_packed_word(s):
        """Every strength the slider can reach must stay inside bits 24..27.

        The kernel drops the whole word when bits 28..31 are set, so a
        STRENGTH_MAX above 15 would silently break every apply. The static gate
        in the main project checks the constant; this checks the actual word
        that goes out at the extremes, which is what the kernel sees.
        """
        s.open_overlay(); s.wake_touch()
        tap_row(s, 0)
        x0, x1, y = track(s)

        def drag_to(x):
            """A real drag: press, move in steps, release. A down+up at one spot
            is a tap, not a slide, and leaves the strength where it was."""
            s.touch(5, x0 + 10, y); s.run(32)
            steps = 6
            for k in range(1, steps + 1):
                s.touch(5, x0 + 10 + (x - x0 - 10) * k // steps, y)
                s.run(24)
            s.touch(6, x, y); s.run(160)
            return s.scene()

        seen = []
        for x in (x0 + 6, x1 - 6, x0 + 6):
            sc = drag_to(x)
            strength = (sc["packed"] >> 24) & 0xF
            seen.append(strength)
            assert (sc["packed"] >> 28) == 0, (
                f"packed {sc['packed']:#010x} leaks into bit 28+ at strength "
                f"{strength}: the kernel would drop it whole")
            assert sc["dbg"][4] == 0, (
                f"a legal strength must be accepted, dbg[4]={sc['dbg'][4]:#x}")
            assert 1 <= strength <= 10, (
                f"strength {strength} is outside STRENGTH_MIN..STRENGTH_MAX, so "
                f"the slider is writing a value the model does not allow")
        assert seen[0] < seen[1], (
            f"dragging right must raise the strength, saw {seen}")
        assert seen[2] < seen[1], (
            f"dragging back left must lower it again, saw {seen}")

    @case
    def every_drawn_custom_row_is_live(s):
        """A custom row that is drawn must be tappable and must restore its slot.

        A row whose id points at an unused slot would draw a name and then do
        nothing when tapped -- a button that lies. Fill the slots of one look,
        then tap every custom row in the group.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        for i in range(m["custom_slots"]):
            save_under_row0(s, i + 1)
        sc = s.scene()
        rows = parts(s, sc)["rows"]
        items = visible_items(s, sc)
        custom_rows = [(i, it) for i, it in enumerate(items) if is_custom(m, it)]
        assert len(custom_rows) == m["custom_slots"], (
            f"{m['custom_slots']} saves must draw {m['custom_slots']} custom rows, "
            f"got {len(custom_rows)} in {items}")
        for i, item in custom_rows:
            base, slot = custom_parts(m, item)
            before = s.scene()
            s.tap(*rows[i])
            after = s.scene()
            assert after["applies"] == before["applies"] + 1, (
                f"custom row {i} did not apply: {after['applies']} vs {before['applies']}")
            assert after["menu"]["sel"] == base + 1, (
                f"custom row {i} (look {base} v{slot + 1}) restored the wrong look")

    @case
    def reserved_row_is_inert(s):
        """The 「自定义」 group holds one reserved hint row, and it must do nothing.

        It is drawn like a row and reads like a row, so if it ever became
        tappable-with-no-effect the user would tap it forever. It must also not
        apply anything: a placeholder that silently changed the photo is worse.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        go_to_group(s, m["custom_group"])
        sc = s.scene()
        items = group_items(s, sc)
        assert items == [m["group_hint"]], f"custom group should hold only the hint: {items}"
        rows = parts(s, sc)["rows"]
        assert len(rows) == 1, f"expected one hint row, got {len(rows)}"
        assert parts(s, sc)["row_texts"] == [hint_text()], (
            f"hint row copy drifted from the source: {parts(s, sc)['row_texts']}")
        before = s.scene()
        s.tap(*rows[0])
        after = s.scene()
        assert after["applies"] == before["applies"], "the reserved row applied something"
        assert after["menu"]["sel"] == before["menu"]["sel"], "the reserved row changed sel"
        assert after["slot"] == before["slot"], "the reserved row pushed a slot"

    failures = 0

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
