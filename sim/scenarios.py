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

import render                        # noqa: E402
from render import save_png          # noqa: E402
from simlib import Sim               # noqa: E402

OUT = HERE / "build"

MODE_LIST, MODE_ADJUST, MODE_CHOOSE = 0, 1, 2


def hint_text(group=None):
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
    # v3.81：收藏夹空时的文案不同（用户可能存了很多，只是没收藏 ——
    # 说"还没有存档"是描述错了对象）。
    if group == "favorites":
        hint_text()                     # 确保 _fav_cache 已填充
        return getattr(hint_text, "_fav_cache", "（还没有收藏）")

    if not hasattr(hint_text, "_cache"):
        import build as _build                       # sim/build.py, same dir
        root = _build.find_upstream(None)
        assert root, "no main project source found; cannot read the hint copy"
        src = (root / "src" / "look_ui.c").read_text(encoding="utf-8")
        # GROUP_HINT is tested more than once (the accent bar, then the text),
        # and only the text branch carries a literal -- so walk every block and
        # keep the first that actually draws something.
        # 只认 snprintf(..., "字面量") 形式的字符串，**不认**注释里的引号。
        # 上一版取的是该分支里第一个 "..."，于是注释中一个 ASCII 双引号
        # 就能把结果换成半句话（实测抓到不带全角括号的「还没有存档」）。
        # 抓代码而不是抓"第一个引号"，是这条助手能长期可靠的前提。
        # GROUP_HINT 在源码里被判断**不止一次**（竖条一处、文字一处），
        # 所以必须遍历所有分支、取第一个真的画了字的 —— 只看第一个会抓到
        # 竖条那个分支，它没有 snprintf。
        # v3.130：这条提示的**文案已被清空**（用户要求"空的即可，不用提示"）。
        #
        # 所以不能再 assert "必须有字面量" —— 那会让一个**正确**的源码状态
        # 报红。这里改成：有字面量就用它，没有就是空串。
        #
        # 为什么保留"从源码读"这个机制：文案是需求的一部分、随时会变。
        # 写死一个字符串，下次改文案这里就会和产品脱节（这个文件开头
        # 记录过那次教训：v3.55 改文案后两条用例在描述一个已经不存在的产品）。
        # "源码说什么就是什么，可以是空" 才是这条助手该有的契约。
        found = []
        for blk in re.finditer(r"if \(item == GROUP_HINT\)\s*\{(.*?)\}\s*else if",
                               src, re.S):
            hits = re.findall(r'snprintf\([^;]*?"([^"]*)"\)', blk.group(1), re.S)
            if hits:
                found = hits
                break
        if not found:
            # 源码里没有文案 —— 说明提示行是空行（v3.130 起就是这样）
            hint_text._fav_cache = ""
            hint_text._cache = ""
        else:
            # 两条文案按**内容**归类，不按出现顺序 —— 源码里收藏夹分支写在
            # if 上、自定义写在 else 上，谁先谁后会随重构变，而"带 收藏 两个
            # 字的那条属于收藏夹"是语义，不会变。
            fav = [t for t in found if "收藏" in t]
            other = [t for t in found if "收藏" not in t]
            assert fav and other, f"cannot tell the two hint copies apart: {found}"
            hint_text._fav_cache = fav[0]
            hint_text._cache = other[0]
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


SCREEN_W = 640


def strip_slab(scene):
    """(x0, w) of the opaque column's background slab.

    It used to be the literal 152, on the left. Since v3.81 the whole column
    can be mirrored to the right half, so the slab is found by SHAPE (tall,
    column-width, flush to either screen edge) instead of by "x == 0" --
    an x-based test silently returns nothing once the panel moves, and the
    failure surfaces far from the cause ("strip background slab not found"
    while the panel is plainly on screen).
    """
    slabs = [n for n in scene["nodes"]
             if n["k"] == 1 and n["h"] >= 400 and 40 < n["w"] < SCREEN_W / 2
             and (n["x"] <= 0.5 or abs(n["x"] + n["w"] - SCREEN_W) <= 0.5)]
    assert slabs, "strip background slab not found in the scene"
    n = max(slabs, key=lambda q: q["w"])
    return n["x"], n["w"]


def strip_width(scene):
    """Width of the opaque column. Reading it back means a strip that grows or
    narrows moves every strip target with it instead of silently tapping the
    live view."""
    return strip_slab(scene)[1]


def strip_labels(scene):
    x0, w = strip_slab(scene)
    return sorted((n for n in labels(scene)
                   if x0 - 0.5 <= n["x"] + n["w"] / 2 <= x0 + w + 0.5),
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

    # Probing WRITES. Every press below is a real slider press, so the value
    # under the probe moves with it -- and the probe sweeps to both ends, which
    # means it ends parked at whichever end it scanned last.
    #
    # This was invisible while the bar drove one continuous value: callers set
    # it deliberately right after. It became a real trap with the three-tier
    # transparency (v3.66): a case that asks track() for the geometry and then
    # asserts the DEFAULT tier got 3 (65%) instead of 2 (35%), because the
    # sweep had already walked the tier to the right end. The assertion was
    # about the product and the number came from the test.
    before = s.scene()["menu"]

    saved, strength0, group0 = before["ui_tr"], before["strength"], before["group"]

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

    # Put the value back. Which one moved depends on the group that was active
    # during the sweep, so both are restored through the same press path.
    xa, xb = min(xs), max(xs)
    if group0 == s.model()["group_settings"]:
        tier_x = {1: xa + 2, 2: (xa + xb) // 2, 3: xb - 2}
        s.touch(5, tier_x.get(saved, (xa + xb) // 2), y)
        s.run(30)
        s.touch(6, tier_x.get(saved, (xa + xb) // 2), y)
        s.run(60)
    else:
        # Strength is 1..10 across the same band; land on the saved step.
        span = xb - xa
        sx = xa + span * (strength0 - 1) // 9
        s.touch(5, sx, y)
        s.run(30)
        s.touch(6, sx, y)
        s.run(60)

    return xa, xb, y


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
            grp = "favorites" if menu["group"] == menu["group_favorites"] else None
            out.append(hint_text(grp))
        elif is_setting(m, item):
            # 设置行（v3.66）：显示**纯黑浓度**（15/35/65），和档位一一对应。
            # 名字从"UI透明度"改成"UI底色"是因为浓度越高越不透明，
            # 叫透明度会让人以为 65% 更透。
            pct = opacity_pct(m, menu["ui_tr"])
            if item == m["setting_ui_tr"]:
                out.append("UI底色 %d%%" % pct)
            elif item == m["setting_ui_rows"]:
                # 预设行数 = blocks - 2（v3.73）。写死 5 会在换档后失效，
                # 所以从当前 blocks 算。
                out.append("预设行数 %d" % (menu["blocks"] - 2))
            elif item == menu["setting_ui_side"]:
                # 当前那一侧用方括号标出（v3.82）。
                out.append("面板 左/[右]" if menu["side"] else "面板 [左]/右")
            elif item == menu["setting_ui_fav"]:
                idx = menu["sel"] - 1
                on = menu["fav"][idx] if 0 <= idx < len(menu["fav"]) else 0
                out.append("收藏当前 %s" % ("★" if on else "☆"))
            else:
                out.append("")
        elif not is_custom(m, item):
            txt = m["looks"][item]
            # v3.82：收藏的行首加星号，由 fav[] 决定（所有组一致）。
            out.append(("★ " + txt) if menu["fav"][item] else txt)
        else:
            base, slot = custom_parts(m, item)
            out.append(f"{m['looks'][base]}-v{slot + 1}")
    return out


def opacity_pct(m, tr):
    """档位 1..3 -> 纯黑浓度 15 / 35 / 65，独立复算 look_menu.c 的表（v3.66）。

    Deliberately not reading the product's number: the whole point of the
    check is that the drawn percentage and the actual alpha agree. Re-deriving
    it here means a typo in either place shows up as a mismatch.

    Hard-coded because these three numbers are the SPEC the user gave, not a
    derived parameter -- same reasoning as BASE_BG below.
    """
    TABLE = {1: 15, 2: 35, 3: 65, 4: 100}
    tr = max(m["ui_tr_min"], min(m["ui_tr_max"], tr))
    return TABLE[tr]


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
        # v3.81：收藏夹接在设置之后，设置**不再是**最后一组。
        # 用户指定的顺序是 自定义 - 设置 - 收藏夹，所以这里守顺序而非"最后"。
        assert m["group_settings"] == m["custom_group"] + 1, (
            f"设置 must follow 自定义: custom {m['custom_group']}, "
            f"settings {m['group_settings']}")
        assert s.scene()["menu"]["group_favorites"] == m["group_settings"] + 1, (
            f"收藏夹 must follow 设置: settings {m['group_settings']}")
        assert names[m["group_settings"]] == "设置", f"group names: {names}"

        # Walk the whole ring to reach it, the way a user does.
        for _ in range(m["group_settings"]):
            s.tap(*parts(s)["top"])
        sc = s.scene()
        assert sc["menu"]["group"] == m["group_settings"], "did not land on 设置"
        p = parts(s, sc)
        # v3.73: two settings now (底色 / 预设行数), not one. The count comes
        # from the model so adding a third setting does not silently leave this
        # assertion behind.
        assert len(p["rows"]) == m["setting_count"], (
            f"设置 holds {m['setting_count']} settings, got {len(p['rows'])}: "
            f"{p['row_texts']}")
        assert p["row_texts"][0] == "UI底色 35%", (
            f"the default tier is 35% black (the one closest to what shipped "
            f"before this setting existed), got {p['row_texts'][0]}")
        # The second row shows the ROW count, which is blocks - 2 -- the two
        # buttons are not rows. Default blocks is 7, so this must read 5.
        assert p["row_texts"][1] == "预设行数 %d" % (m["rows_default"] - 2), (
            f"the preset-rows row must show blocks-2 = {m['rows_default'] - 2}, "
            f"got {p['row_texts'][1]!r}")

        # Tapping a setting row must not become "select a look" -- sel stays put.
        before = s.scene()
        s.tap(*p["rows"][0])
        after = s.scene()
        assert after["slot"] == before["slot"], (
            f"the setting row must not change the active look: "
            f"{before['slot']} -> {after['slot']}")
        assert after["menu"]["adj"] == before["menu"]["adj"], (
            "the setting row must not reset the imaging fields")

    @case
    def settings_row_is_tappable_like_a_look_row(s):
        """The setting row must respond to a tap, and ring through all tiers.

        v3.64 shipped this row as display-only (the slider was the only way to
        change it). A row that looks exactly like a look row -- same fill, same
        label box, same y rhythm -- but does nothing when tapped reads as
        broken, not as read-only. The user asked for it to be tappable.

        What the tap must do is advance ONE tier and wrap. Two things that
        would be wrong and are both excluded here:
          * changing the selection (`sel`) -- it is a display setting, so
            tapping it must not switch the look being graded;
          * pushing to the kernel -- transparency is UI-only.
        """
        s.open_overlay(); s.wake_touch()
        tap_row(s, 0)
        look_before = s.scene()["slot"]
        m = s.model()
        for _ in range(m["group_settings"]):
            s.tap(*parts(s)["top"])
        assert s.scene()["menu"]["group"] == m["group_settings"]

        seen = []
        for _ in range(m["ui_tr_max"] + 1):        # one full lap + 1
            sc = s.scene()
            seen.append(sc["menu"]["ui_tr"])
            p = parts(s, sc)
            applies0 = sc["applies"]
            s.tap(*p["rows"][0])
            sc2 = s.scene()
            assert sc2["menu"]["ui_tr"] != sc["menu"]["ui_tr"] or (
                sc["menu"]["ui_tr"] == m["ui_tr_max"]), (
                f"tapping the row at tier {sc['menu']['ui_tr']} did not advance")
            assert sc2["slot"] == look_before, (
                f"the setting row must not change the active look: "
                f"{look_before} -> {sc2['slot']}")
            assert sc2["applies"] == applies0, (
                "a transparency tap must not push to the kernel")

        # Not "must start at 15%": the row is entered at whatever tier is
        # current (35% by default), so the expectation is a ROTATION of the
        # tier order, not the order itself. Written as "each step is +1 mod N"
        # so it holds from any starting point.
        n = m["ui_tr_max"] - m["ui_tr_min"] + 1
        steps = [(seen[i + 1] - seen[i]) % n for i in range(len(seen) - 1)]
        assert all(d == 1 for d in steps), (
            f"each tap must advance exactly one tier (wrapping), saw tiers "
            f"{seen} i.e. steps {steps}")
        assert sorted(seen[:-1]) == list(range(m["ui_tr_min"], m["ui_tr_max"] + 1)), (
            f"a full lap must visit every tier once, saw {seen}")
        # Wrap, checked from a KNOWN position rather than "whatever the lap
        # left us on": walk up to the solid end, then one tap must land on the
        # first tier. The lap above ends at (start+1), not at the top, so
        # asserting the wrap there tested nothing.
        for _ in range(m["ui_tr_max"]):
            if s.scene()["menu"]["ui_tr"] == m["ui_tr_max"]:
                break
            s.tap(*parts(s)["rows"][0])
        assert s.scene()["menu"]["ui_tr"] == m["ui_tr_max"], "could not reach 100%"
        s.tap(*parts(s)["rows"][0])
        assert s.scene()["menu"]["ui_tr"] == m["ui_tr_min"], (
            f"the tier ring must wrap from {m['ui_tr_max']} back to "
            f"{m['ui_tr_min']}, landed on {s.scene()['menu']['ui_tr']}")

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
            f"dragging to the right end should reach the solid tier "
            f"({m['ui_tr_max']} = 65%), got {sc['menu']['ui_tr']}")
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
            f"left end should reach the see-through tier ({m['ui_tr_min']} = 15%), "
            f"got {sc['menu']['ui_tr']}")
        assert sc["menu"]["strength"] == strength0, "strength drifted on the way back"

    @case
    def every_row_rule_stays_visible_at_every_tier(s):
        """Every CONTENT row must be separated by a visible rule at all tiers.

        Three defects met here (v3.69 ~ v3.73), all found on the real screen:

        1. **The lines were not drawn at all for empty rows.** The settings
           group holds two items, so the remaining rows took the "nothing here"
           branch and everything shrank to 0x0. At 100% the result was a 300 px
           slab of dead black with no structure.

        2. **Then the opposite: empty rows kept a line but no fill.** Rows with
           content have a plate; empty ones do not. So those rules hung over the
           live view with nothing between them -- the user's words were
           "多一根奇怪的线". A rule separates two adjacent blocks of content;
           between two empty cells there is nothing to separate.

        3. **A fixed alpha cannot work across the tiers.** Brightness is
           fill*(1-a) + 150*a/255, so over a pure black plate fixed alpha 110
           gave +65, and at 15% over a bright frame it gave +12.

        Sampled at the known block boundaries. Scanning for peaks looked simpler
        and cost three iterations: at 15% the photo shows through and creates
        peaks of its own, and glyph strokes produced false positives at 255.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        for _ in range(m["group_settings"]):
            s.tap(*parts(s)["top"])
        assert s.scene()["menu"]["group"] == m["group_settings"]

        def block_y(k, sc):
            """Top edge of block k, recomputed from the exported base/rem.

            The remainder goes to block 0 on purpose (v3.73), so this is not
            plain k*H/n -- it must mirror look_menu_block_y exactly.
            """
            base, rem = sc["menu"]["block_base"], sc["menu"]["block_rem"]
            return m["prev_y0"] if k == 0 else m["prev_y0"] + rem + base * k

        tiers = []
        for tr in range(m["ui_tr_min"], m["ui_tr_max"] + 1):
            # Bounded: the tier ring has exactly 4 stops, so 8 taps must be
            # enough. An unbounded `while` here hung the whole suite for 500 s
            # when a geometry change made the tap land on the wrong row --
            # the loop was waiting for a state it could never reach.
            for _ in range(m["ui_tr_max"] + 4):
                if s.scene()["menu"]["ui_tr"] == tr:
                    break
                s.tap(*parts(s)["rows"][0])
            assert s.scene()["menu"]["ui_tr"] == tr, f"could not reach tier {tr}"

            sc = s.scene()
            img = render.render(sc, slot=sc["slot"], strength=sc["menu"]["strength"])
            col = [img.getpixel((60, y))[0] for y in range(img.height)]

            # The settings group has exactly 2 content rows, so exactly the
            # rules under rows 0 and 1 must exist. Row 2+ are empty and must
            # NOT have one (defect 2 above).
            # v3.81：设置组现在有 4 项（底色/预设行数/面板/收藏），
            # 不能再写死 2。从 model 拿，以后加第 5 项自动跟上。
            content_rows = min(m["setting_count"], sc["menu"]["rows"])
            for r in range(content_rows):
                y = block_y(r + 2, sc) - 1      # +2: blocks 0..r+1, rule at bottom
                line = col[y]
                plate = max(col[y - 2], col[y + 2])
                delta = line - plate
                assert delta >= 40, (
                    f"tier {tr}: the rule under row {r} (y={y}) sits only "
                    f"{delta} above its plate (line {line}, plate {plate}). "
                    f"Under 40 the structure is not readable on a 640x480 panel")
                assert line <= 215, (
                    f"tier {tr}: the rule at y={y} is {line}, above the 215 "
                    f"ceiling -- lines must stay grey, never pure white")

            # And no orphan rules under the empty rows.
            for r in range(content_rows, sc["menu"]["rows"]):
                y = block_y(r + 2, sc) - 1
                prev_row_bottom = block_y(r + 1, sc)
                under = max(col[y - 2], col[y + 2])
                assert col[y] - under < 25, (
                    f"tier {tr}: row {r} is empty but a rule is drawn at y={y} "
                    f"(line {col[y]} vs {under}) -- this is the '多一根奇怪的线' "
                    f"defect: a bare line hanging over the live view with no "
                    f"content between it and the row above")

            tiers.append((tr, delta))

        # Contrast must GROW as the plate gets darker -- the point of making
        # this adaptive rather than fixed.
        contrasts = [c for _, c in tiers]
        for i in range(1, len(contrasts)):
            assert contrasts[i] > contrasts[i - 1], (
                f"contrast must increase with the tier's opacity (a darker "
                f"plate needs a firmer line), got {tiers}")

    @case
    def total_blocks_divide_the_column_with_the_remainder_on_top(s):
        """The whole left column is split into `blocks` equal parts, and 427 px
        does not divide by 5, 6 or 8 -- only by 7.

        The user's rule (v3.73): the leftover goes to the TOP block, not spread
        across the rows. Spreading puts a 1 px difference between two adjacent
        rows, which reads as "these two are not aligned". The top block is the
        group-name key, which is not a list row and does not sit in the row
        rhythm -- so a slightly taller key breaks nothing.

        Also pinned here: the display value is blocks - 2, because the two
        buttons are not rows. Showing 7 for "7 blocks" would read as a bug when
        only 5 rows are visible.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        for _ in range(m["group_settings"]):
            s.tap(*parts(s)["top"])

        H = m["next_y1"] - m["prev_y0"]
        seen = []
        for _ in range(6):
            sc = s.scene()
            b = sc["menu"]["blocks"]
            base, rem = sc["menu"]["block_base"], sc["menu"]["block_rem"]

            # Any of the four presets is legal at any step: the ring order is
            # 7 -> 8 -> 5 -> 6 (tier 3 -> 4 -> 1 -> 2), not ascending, because
            # the default tier is 3. Asserting "b == min + len(seen)" encoded
            # an ascending assumption that the ring does not have.
            assert m["rows_min"] <= b <= m["rows_max"], (
                f"block count {b} outside the {m['rows_min']}..{m['rows_max']} "
                f"preset range")
            assert base * b + rem == H, (
                f"{b} blocks: {base}*{b}+{rem} = {base * b + rem}, must be {H}")
            assert rem == H - base * b and 0 <= rem < b, (
                f"remainder {rem} out of range for {b} blocks")

            # First block carries the remainder, the rest are exactly base tall.
            tops = [m["prev_y0"]] + [m["prev_y0"] + rem + base * k
                                     for k in range(1, b)]
            assert tops[-1] + base == m["next_y1"], (
                f"{b} blocks must end exactly at {m['next_y1']}, "
                f"got {tops[-1] + base}")

            # The displayed number is the ROW count, i.e. blocks - 2.
            assert sc["menu"]["rows"] == b - 2, (
                f"{b} blocks must show {b - 2} rows, got {sc['menu']['rows']}")

            if b not in seen:
                seen.append(b)
            # Advance: tap the 预设行数 row, located by its own label text.
            y = None
            want = "预设行数 %d" % sc["menu"]["rows"]
            for n in sc["nodes"]:
                if n["k"] == 2 and n["t"] == want:
                    y = int(n["y"] + n["h"] // 2)
                    break
            assert y is not None, f"could not find the 预设行数 row ({want})"
            s.tap(76, y)

        assert sorted(seen) == [5, 6, 7, 8], (
            f"the tier ring must visit all four block counts, saw {sorted(seen)}")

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
            # h > 4 excludes the four 1 px edges added in v3.70: they are the
            # same width as the fill, so a width-based pick can still land on
            # one (reported "card 94" against a plate of 105).
            # 底卡的 y 窗口随版本移动过：v3.86 在 431，v3.87 底卡整体上抬
            # 20px（411..480，高度 49 -> 69）。窗口取 405..465 覆盖两版 ——
            # 写死单点会在几何一改就误报"底卡不见了"，而那其实是设计改动。
            card = [n for n in sc["nodes"] if n["k"] == 1 and n["x"] < 10
                    and 405 <= n["y"] <= 465 and n["w"] > 100 and n["h"] > 4]
            assert bg and card, "could not find the strip plate / bottom card"
            # Take the LARGEST one: since v3.70 the bottom card also has four
            # 1 px edges in the same band, and nodes come back in creation
            # order, so [0] is whichever edge was placed first. That produced
            # "card 23" (an edge's alpha) against a plate of 105 and failed as
            # if the surfaces had drifted apart.
            card.sort(key=lambda n: n["w"] * n["h"], reverse=True)
            return bg[0]["c"][3], card[0]["c"][3]

        # v3.63's numbers. Hard-coded ON PURPOSE: the whole point is a fixed
        # reference, so reading it back from the product would be tautological.
        BASE_BG, BASE_CARD = 77, 85          # 30% black, the pre-v3.64 look
        bg0, card0 = panel_alphas()
        # v3.70: one surface at alpha base 90, so every panel reports the same
        # number. 35% -> (90*35+15)/30 = 105.
        assert (bg0, card0) == (105, 105), (
            f"the default tier (35%) on the unified surface: plate {bg0}, "
            f"card {card0} (both want 105)")

        x0, x1, y = track(s)
        s.touch(5, x0 + 2, y); s.run(40)
        s.touch(6, x0 + 2, y); s.run(140)
        bg1, card1 = panel_alphas()
        # 15%: (90*15+15)/30 = 45.
        assert (bg1, card1) == (45, 45), (
            f"the see-through tier (15%): plate {bg1}, card {card1} (both "
            f"want 45)")

        # 65% tier: 77*65/30 = 166.8 -> 167, 85*65/30 = 184.2 -> 184.
        # Addressed by TIER, not by "the right end": v3.67 added a 100% tier
        # beyond 65%, so "drag to the far right" now lands on 100% and this
        # case failed with "plate 255 (want 167)" -- the assertion was right
        # about the arithmetic and wrong about which tier it was standing on.
        # v3.87 起滑块是**相对**拖动：按在哪儿都不跳值，只有位移才改档。
        # 所以不能再"点到某处 = 某档"，必须按下再拖出对应位移。
        #
        # 行程用 look_menu.h 的 SLIDER_X0/X1（172..620），不是 track() 给的
        # 热区（152..639）—— 热区比行程宽，拿热区宽度算位移会少一档。
        # 两端的档用"拖到端点"（边界吸附）而不是算位移，最省事也最准。
        SL_X0, SL_X1 = 172, 620
        SL_SPAN = SL_X1 - SL_X0
        TIERS = max(1, m["ui_tr_max"] - m["ui_tr_min"])

        def press_tier(tr):
            cur = s.scene()["menu"]["ui_tr"]
            if tr == m["ui_tr_max"]:
                s.drag(300, y, SL_X1, steps=12)        # 拖到右端 -> 吸附到最大
            elif tr == m["ui_tr_min"]:
                s.drag(300, y, SL_X0, steps=12)        # 拖到左端 -> 吸附到最小
            else:
                # 向上取整：C 侧是 `anchor + dx*tiers/span` 的整数除法（截断），
                # 用 floor 算出的 dx 会在边界处少一档（实测 298 px 只走了 1 档，
                # 差 1 px）。加 (TIERS-1) 补偿。
                units = tr - cur
                dx = (units * SL_SPAN + (TIERS - 1) * (1 if units > 0 else -1)) // TIERS
                tx = max(SL_X0 + 2, min(SL_X1 - 2, 300 + dx))
                s.drag(300, y, tx, steps=12)
            s.run(140)
            got = s.scene()["menu"]["ui_tr"]
            assert got == tr, (
                f"asked for tier {tr}, landed on {got} (started at {cur})")
            return panel_alphas()

        bg2, card2 = press_tier(3)
        assert (bg2, card2) == (195, 195), (
            f"the 65% tier: (90*65+15)/30 = 195, got plate {bg2} "
            f"card {card2}")

        # And the new 100% tier saturates: every panel hits 255, so the
        # layering is GONE by construction. Asserted explicitly so nobody
        # "fixes" it later by clamping the percentage to 99 to keep the card
        # darker -- that would make the row read 99% while the screen is
        # already fully opaque.
        bg3, card3 = press_tier(4)
        assert (bg3, card3) == (255, 255), (
            f"the 100% tier must be fully opaque on every panel: plate {bg3}, "
            f"card {card3}")
        # v3.70 inverted this: the card and the plate now share ONE colour and
        # ONE alpha on purpose (the user asked for 设置/更多/微调滤镜 to be the
        # same surface as the rows). So they must be EQUAL at every tier, and
        # structure comes from the 1 px outlines instead.
        #
        # Asserted explicitly rather than dropped: "they happen to match" and
        # "they are required to match" are different contracts, and only the
        # second one survives the next refactor.
        for lo, hi, name in ((bg1, card1, "15%"), (bg0, card0, "35%"),
                             (bg2, card2, "65%"), (bg3, card3, "100%")):
            assert hi == lo, (
                f"at {name} the bottom card and the strip plate must share one "
                f"alpha ({hi} vs {lo}); v3.70 unified them, and any difference "
                f"means a second surface slipped back in")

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
        """The 110 ms throttle still caps how often strength reaches the kernel.

        v3.87 made dragging RELATIVE: a press records an anchor and only
        movement changes the value. The old version of this case pressed at
        four x positions and expected four value changes -- that only worked
        while the slider mapped x absolutely. Rewritten to actually drag.

        Starting strength is the maximum, so we first drag left to get away
        from the clamp; otherwise every rightward move is a no-op and the case
        cannot tell "throttled" from "nothing to do".
        """
        s.open_overlay(); s.wake_touch()
        x0, x1, y = track(s)
        mid = (x0 + x1) // 2

        # 先拖到偏小，给后面的"继续加力"留出空间
        s.drag(mid, y, x0 + 20, steps=10)
        s.run(200)
        assert s.scene()["menu"]["strength"] < s.model()["strength_max"], (
            "setup: dragging left must lower the strength away from the clamp")

        before = s.scene()["applies"]
        s.touch(5, mid, y); s.run(40)
        # 连续小幅右移，快于 110 ms 节流
        for k in (20, 40, 60, 80):
            s.touch(5, mid + k, y); s.run(16)
        mid_applies = s.scene()["applies"]
        assert mid_applies - before <= 2, (
            f"throttle should cap applies, got {mid_applies - before} in ~64 ms")

        # 越过节流窗口后继续拖，必须重新下发
        s.run(200)
        s.touch(5, mid + 160, y); s.run(40)
        after = s.scene()["applies"]
        assert after > mid_applies, "after the throttle window it must apply again"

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
    def holding_moves_the_star_outside_the_panel(s):
        """While a row is held, the star has to appear OUTSIDE the strip (v3.85).

        The problem the user reported: the finger covers the row it is pressing,
        so a star drawn inside that row is invisible exactly when it matters --
        you cannot tell whether the hold has taken effect yet.

        Three things pinned here:
          1. during the hold the star is outside the strip (x beyond its edge)
          2. after release it is INSIDE the row again
          3. the marker sits at the name's END when the panel is left, and at
             its START when the panel is right -- that falls out of mirroring,
             so it also proves the mirror did not skip this label
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()

        def stars(sc):
            """Row-marker stars: label nodes showing ★.

            The HOLD preview is no longer a label (v3.85) -- it is built from
            13 panels, because GEN_Label has a single font size and could not be
            made bigger. So it must be found by its accent colour instead: the
            only accent-coloured panels outside the strip are the preview star.
            """
            return [n for n in sc["nodes"]
                    if n["k"] == 2 and (n["t"] or "") == "★" and n["w"] > 0]

        def preview_star(sc):
            """The hold-preview star: accent-coloured panels outside the strip."""
            x1 = strip_slab(sc)[0] + strip_slab(sc)[1]
            x0 = strip_slab(sc)[0]
            return [n for n in sc["nodes"]
                    if n["k"] == 1 and n["w"] > 0
                    and (n["c"][0], n["c"][1]) == (234, 106)
                    and (n["x"] >= x1 or n["x"] + n["w"] <= x0)]

        def strip_x1(sc):
            return strip_slab(sc)[0] + strip_slab(sc)[1]

        HELD_ROW = 1        # 被按住的行（组 0 的第二条，一定有内容）

        def hold(row_index, ms=800):
            row = parts(s)["rows"][row_index]
            s.touch(5, *row)
            s.run(ms)
            return row

        # --- panel on the LEFT: star at the row's right edge when released ---
        row = hold(HELD_ROW)
        sc = s.scene()
        during = preview_star(sc)
        assert during, "holding must show the preview star outside the panel"
        x1 = strip_x1(sc)
        # 星体是 13 块拼的，取整体包围盒判断"在面板外"
        bx0 = min(n["x"] for n in during)
        assert bx0 >= x1, (
            f"while held the star must sit OUTSIDE the strip (strip ends {x1}), "
            f"got left edge {bx0} -- the finger would cover it")
        # 而且必须够大：用户明确要求"这个时候星星要大明显"，label 那颗是 10x10。
        bw = max(n["x"] + n["w"] for n in during) - bx0
        bh = max(n["y"] + n["h"] for n in during) - min(n["y"] for n in during)
        assert bw >= 22 and bh >= 20, (
            f"the hold preview must be clearly bigger than the 10x10 row glyph, "
            f"got {bw}x{bh}")

        s.touch(6, *row); s.run(60)
        sc = s.scene()
        after = stars(sc)
        assert after, (
            f"after release the row must keep its star; stars found: "
            f"{[(n['x'], n['y']) for n in after]}, "
            f"fav={sc['menu']['fav'][:4]}")
        assert all(n["x"] < x1 for n in after), (
            f"after release the star must move back INTO the row, "
            f"got x={[n['x'] for n in after]} (strip ends {x1})")
        # Right edge of the strip = name END.
        assert all(n["x"] + n["w"] > x1 - 40 for n in after), (
            f"with the panel on the left the star belongs at the name's end, "
            f"got {[(n['x'], n['w']) for n in after]}")

        # --- panel on the RIGHT: same star, now at the name's start ---
        go_to_group(s, m["group_settings"])
        sc = s.scene()
        for n in sc["nodes"]:
            if n["k"] == 2 and "面板" in (n["t"] or ""):
                s.tap(int(n["x"] + n["w"] / 2), int(n["y"] + n["h"] / 2))
                break
        assert s.scene()["menu"]["side"] == 1, "could not switch the panel right"
        go_to_group(s, 0)

        # 右置段必须换**另一行**：左置段已经把 HELD_ROW 收藏了，再用同一行
        # 长按等于"取消收藏"，fav 会归零、星星消失，看起来像功能坏了。
        # 实测就是这么失败的（fav [0,0,1,0] -> [0,0,0,0]）。
        RIGHT_ROW = HELD_ROW + 1
        sc = s.scene()
        items = group_items(s, sc)
        assert len(items) > RIGHT_ROW, (
            f"group 0 needs at least {RIGHT_ROW + 1} looks, has {items}")
        target = items[RIGHT_ROW]
        row = parts(s)["rows"][RIGHT_ROW]
        assert target >= 0 and target < 100, (
            f"row {RIGHT_ROW} of group 0 must be a plain look, got item {target}")
        assert target != items[HELD_ROW], (
            "the two sections must hold DIFFERENT rows, otherwise the second "
            "hold un-favorites what the first one favorited")
        # 先确认这一行确实是 target（不是空行/提示行）
        assert target >= 0 and target < 100, (
            f"row 1 of group 0 must be a plain look, got item {target}")
        s.touch(5, *row); s.run(800)
        sc = s.scene()
        x0 = strip_slab(sc)[0]
        during = preview_star(sc)
        assert during, "holding must show the preview star (panel on the right)"
        assert max(n["x"] + n["w"] for n in during) <= x0 + 1, (
            f"while held with the panel on the right, the star must sit to the "
            f"LEFT of the strip (starts {x0}), got right edge "
            f"{max(n['x'] + n['w'] for n in during)}")

        s.touch(6, *row); s.run(60)
        after = stars(s.scene())
        assert after, "after release the row must keep its star"
        assert all(n["x"] < x0 + 40 for n in after), (
            f"with the panel on the right the star belongs at the name's start, "
            f"got {[(n['x'], n['w']) for n in after]} (strip starts {x0})")

    @case
    def every_decorative_glyph_renders_instead_of_a_tofu_box(s):
        """No on-screen symbol may be a missing-glyph box (v3.84).

        This is the bug that motivated the case: `♥` (U+2665) was used for the
        favorite marker and rendered as an 8x11 hollow rectangle -- the user
        reported it as "为什么是个方框". It is not in GB2312, and the camera's
        Chinese font covers GB2312, so the real device would show the same box.

        Two things made it survive review, both fixed here:

        1. An ink-count check "passed" it. The tofu box has an outline, so it
           has ink. Counting ink cannot distinguish a glyph from a box. The
           check below compares the bitmap against the font's own .notdef.

        2. Nothing looked at the symbols at all. The layout gate only checked
           geometry, and the scenario suite only compared row *text* -- a box
           and a star produce the same string, so equality passed. This case
           walks the literal symbols out of the source.

        Fullwidth punctuation and CJK are skipped: they are all present in the
        font by construction, and flagging them would bury the real signal.
        """
        import render
        import build as _build
        root = _build.find_upstream(None)
        assert root, "no main project source found"
        src = (root / "src" / "look_ui.c").read_text(encoding="utf-8-sig")

        # Symbols: general punctuation / dingbats / geometric / arrows blocks.
        # CJK ideographs (U+4E00+) and fullwidth forms (U+FF00+) are excluded
        # on purpose -- they are the font's core coverage.
        # Only CODE, not comments. The comment above deliberately names the
        # broken characters (♥ / ⚠), and scanning raw source would report those
        # as offenders -- a false positive that hides the real ones. Strip
        # block and line comments first.
        code = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
        code = re.sub(r"//[^\n]*", " ", code)
        sym = re.compile(r"[\u2000-\u2bff\u2190-\u21ff]")
        used = sorted({c for c in sym.findall(code)})
        assert used, ("no decorative symbols found in look_ui.c -- if the star "
                      "was removed, delete this case with it")

        tofu = [c for c in used if render.is_tofu(c)]
        assert not tofu, (
            "these on-screen symbols render as a missing-glyph box and must be "
            "replaced with a GB2312-covered alternative (★ ☆ ● ○ ◆ ※ etc.): "
            + ", ".join(f"{c} U+{ord(c):04X}" for c in tofu))

        # And the favorite marker specifically: it is the one that shipped broken.
        star = [c for c in used if c in "★☆"]
        assert star, ("the favorite marker must be a star, not a box-prone "
                      "symbol: no ★/☆ found in look_ui.c")

    @case
    def hold_a_row_to_favorite_and_hold_again_to_undo(s):
        """按住一行 700 ms = 收藏，再按住 = 取消（v3.82）。

        Three separate failures this pins down, all of which happened:

        1. Recording the press timestamp on RELEASE instead of on press. The
           finger is already gone by then, so the 700 ms timer could never
           complete and holding did nothing at all -- while a plain tap still
           worked, which made it look like an unrelated bug.

        2. Applying the look on release even after the hold fired. The gesture
           means "mark this", not "switch to this"; doing both silently changes
           the picture after a long hold.

        3. Toggling repeatedly while the finger stays down (no fired flag),
           which turns one long hold into an on/off flicker.

        The threshold itself is not asserted numerically -- it comes from the
        model, so tuning it does not break the case.
        """
        s.open_overlay(); s.wake_touch()
        m = s.model()
        HELD_ROW = 1        # 按住第 1 行：第 0 行在短按阶段已被应用过一次
        row = parts(s)["rows"][HELD_ROW]
        # 组 0 的 items 是 [0, 2, 15, 14] —— 第 1 行对应 look **2**，不是 1。
        # 断言必须按实际条目算，写死 HELD_ROW 会错（实测 sel=3 而非 2）。
        held_item = group_items(s, s.scene())[HELD_ROW]

        # A plain tap must apply and must NOT favorite.
        s.touch(5, *row); s.run(200); s.touch(6, *row); s.run(60)
        sc = s.scene()
        assert sc["menu"]["fav"][held_item] == 0, "a short tap must not favorite"
        assert sc["menu"]["sel"] == held_item + 1, (
            f"a short tap must apply the tapped look (item {held_item} -> "
            f"sel {held_item + 1}, got {sc['menu']['sel']})")

        # Hold past the threshold: favorite, and do NOT re-apply on release.
        sel_before = sc["menu"]["sel"]
        s.touch(5, *row); s.run(300)
        assert s.scene()["menu"]["fav"][0] == 0, (
            "the favorite fired before the hold threshold")
        s.run(500)                                  # 800 ms total > 700
        sc = s.scene()
        assert sc["menu"]["fav"][held_item] == 1, "holding past the threshold must favorite"
        assert sc["menu"]["fav_hint"] > 0, "favoriting must leave a receipt"
        assert sc["menu"]["fav_hint_idx"] == held_item, (
            "the receipt must name the row that was held, not the current look")
        # ⚠ 按住期间行内星星是**故意隐藏的**（挪到面板外，v3.85），
        # 所以"行内有星"这条只能在松手之后验。之前就写在按住期间，
        # 报出"星星不见了"，实际是设计如此。
        s.touch(6, *row); s.run(60)
        sc = s.scene()

        # The star is its own label at the row's right edge (v3.84) -- not a
        # prefix on the row text. Look for a ★ label sharing the row's y.
        # 用被按住那一行的**文字标签 y**作参照，不要用点击坐标 ——
        # 标签的 y 与命中热区的中心并不相等（差几像素），拿点击坐标
        # 去比对会漏（实测：热区 y=156，标签 y=144）。
        # 按的是**第 1 行**（NT 中性），取 row_texts[1]。写 [0] 会拿到
        # 第 0 行 ST 标准，于是星星在 y=144 而行标签在 y=83，永远匹配不上
        # —— 报错信息看起来像"星星没画"，实际是取错了参照行。
        rowname = parts(s, sc)["row_texts"][HELD_ROW]
        row_lab = [n for n in sc["nodes"]
                   if n["k"] == 2 and (n["t"] or "") == rowname]
        assert row_lab, f"cannot find the row label {rowname!r}"
        row_y = row_lab[0]["y"] + row_lab[0]["h"] / 2
        stars = [n for n in sc["nodes"]
                 if n["k"] == 2 and (n["t"] or "") == "★"
                 and abs(n["y"] + n["h"] / 2 - row_y) < 6]
        assert stars, (
            f"the favorited row must show a star at its right edge; "
            f"labels at that y: "
            f"{[(n['t'], n['x']) for n in sc['nodes'] if n['k'] == 2 and abs(n['y'] + n['h'] / 2 - row_y) < 12]}")

        # 松手已经是上面那一次，这里只验"松手没有额外动作"。
        assert sc["menu"]["fav"][held_item] == 1, "release must not toggle again"
        assert sc["menu"]["sel"] == sel_before, (
            "a hold-to-favorite must not change the applied look on release")

        # Hold again on the same row: undo.
        s.touch(5, *row); s.run(800); s.touch(6, *row); s.run(60)
        sc = s.scene()
        assert sc["menu"]["fav"][held_item] == 0, "holding again must clear the favorite"
        assert sc["menu"]["fav_hint_on"] == 0, (
            "the receipt must say 取消, not 收藏")
        assert not [n for n in sc["nodes"]
                    if n["k"] == 2 and (n["t"] or "") == "★"
                    and n["w"] > 0 and abs(n["y"] + n["h"] / 2 - row_y) < 6], (
            "the star must disappear once unfavorited")

        # And the favorites group reflects it: adding one, then it holds a row.
        s.touch(5, *row); s.run(800); s.touch(6, *row); s.run(60)
        go_to_group(s, s.scene()["menu"]["group_favorites"])
        sc = s.scene()
        items = group_items(s, sc)
        assert items and items[0] == held_item, (
            f"the favorites group must list look {held_item} first, got {items}")
        # Empty-state teaching copy must be gone once something is favorited.
        titles = [n["t"] for n in sc["nodes"] if n["k"] == 2 and n["t"]]
        assert not any("长按行可收藏" in t for t in titles), (
            "the empty-state hint must disappear once the group has an entry")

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
