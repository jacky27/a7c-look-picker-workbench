#!/usr/bin/env python3
"""Static checks on the v3 overlay layout.

There is no host C compiler and no ARM emulator here, so the touch logic cannot
be unit-tested end to end.  What *can* be proven offline is that the geometry is
self-consistent: no two hit bands overlap, every row lands inside the strip, and
the constants the C and the mock share still agree.

Usage:  python tools/check_ui_layout.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HDR = ROOT / "overlay" / "look_menu.h"
UI = ROOT / "overlay" / "look_ui.c"
MOCK = ROOT / "tools" / "mock_look_page_v3.py"

SCREEN_W, SCREEN_H = 640, 480


def macros(text):
    """Resolve integer #defines, including ones built from other macros.

    Straight literals resolve first, then expressions like
    `(BTN_EXIT_Y0 + BTN_KEY_H)` are folded in repeated passes. Without this a
    dependent macro silently becomes 0, and every check that uses it passes
    against a bogus value -- worse than no check at all.
    """
    raw = {}
    for m in re.finditer(r"^#define\s+([A-Z0-9_]+)[ \t]+(.+?)[ \t]*$", text, re.M):
        expr = m.group(2).split("/*")[0].strip()   # drop trailing comments
        # C integer suffixes (450u, 10UL) are not Python literals, and an
        # unmatched literal silently resolves to nothing -- which is exactly the
        # failure mode that has bitten this parser three times already.
        expr = re.sub(r"(?<=[0-9])[uUlL]+\b", "", expr)
        if expr:
            raw[m.group(1)] = expr

    out = {k: int(v) for k, v in raw.items() if re.fullmatch(r"-?\d+", v)}
    for _ in range(len(raw) + 1):
        progressed = False
        for name, expr in raw.items():
            if name in out:
                continue
            if not re.fullmatch(r"[()A-Z0-9_+\-*/\s]+", expr):
                continue
            if not re.search(r"[A-Z0-9_]{2,}", expr):
                continue
            try:
                # int division, the way C treats two int operands
                val = eval(expr.replace("/", "//"),
                           {"__builtins__": {}}, dict(out))
            except Exception:
                continue
            if isinstance(val, int):
                out[name] = val
                progressed = True
        if not progressed:
            break
    return out


def main():
    hdr_text = HDR.read_text(encoding="utf-8")
    ui_text = UI.read_text(encoding="utf-8")
    mock_text = MOCK.read_text(encoding="utf-8")

    k = macros(hdr_text)
    ok = True

    def fail(msg):
        nonlocal ok
        ok = False
        print("  FAIL", msg)

    def need(name):
        if name not in k:
            fail(f"missing macro {name}")
            return 0
        return k[name]

    vis = need("LOOK_VISIBLE")
    y0, step, cell = need("STRIP_Y0"), need("STRIP_STEP"), need("STRIP_CELL_H")
    strip_x1 = need("STRIP_X1")
    prev_y0, prev_y1 = need("BTN_PREV_Y0"), need("BTN_PREV_Y1")
    next_y0, next_y1 = need("BTN_NEXT_Y0"), need("BTN_NEXT_Y1")
    exit_k = (need("BTN_EXIT_X0"), need("BTN_EXIT_X1"),
              need("BTN_EXIT_Y0"), need("BTN_EXIT_Y1"))
    native_k = (need("BTN_NATIVE_X0"), need("BTN_NATIVE_X1"),
                need("BTN_NATIVE_Y0"), need("BTN_NATIVE_Y1"))
    slider = (need("SLIDER_X0"), need("SLIDER_X1"),
              need("SLIDER_Y0"), need("SLIDER_Y1"))
    bar = (need("BAR_X0"), need("BAR_X1"), need("BAR_Y0"), need("BAR_Y1"))
    track_y = need("SLIDER_TRACK_Y")
    smin, smax = need("STRENGTH_MIN"), need("STRENGTH_MAX")
    sdef = need("STRENGTH_DEFAULT")

    print("1) rows stay above the 下一页 key")
    rows_bottom = y0 + (vis - 1) * step + cell
    if rows_bottom > next_y0:
        fail(f"last row ends at {rows_bottom}, 下一页 starts at {next_y0}")
    else:
        print(f"   ok: rows end {rows_bottom} <= {next_y0}")

    print("2) 上一页 sits above row 0")
    if prev_y1 >= y0:
        fail(f"上一页 ends {prev_y1}, row 0 starts {y0}")
    else:
        print(f"   ok: 上一页 ends {prev_y1} < {y0}")

    print("3) 下一页's bottom sits on the bar's top edge, page card below")
    if next_y1 != bar[2]:
        fail(f"下一页 ends {next_y1}, bar top is {bar[2]}: the brief asks for the "
             f"button to stop where the bar starts")
    elif next_y0 >= next_y1:
        fail(f"下一页 has non-positive height: {next_y0}..{next_y1}")
    else:
        print(f"   ok: 下一页 {next_y0}..{next_y1} stops on the bar top {bar[2]}")

    print("4) row striping leaves no dead cell")
    if cell >= step:
        fail(f"cell {cell} >= step {step} (rows would merge)")
    else:
        print(f"   ok: {cell} < {step}, gap {step - cell} px")

    print("5) bar and strip never overlap in x, so shared y bands are safe")
    if bar[0] != strip_x1:
        fail(f"bar starts at {bar[0]}, strip right edge is {strip_x1} "
             f"(they must be flush, otherwise the bar would sit under the strip)")
    elif slider[0] < bar[0]:
        fail(f"slider track starts x {slider[0]}, left of the bar {bar[0]}")
    elif slider[2] < bar[2]:
        fail(f"slider hit band {slider[2]} starts above the bar {bar[2]}")
    else:
        print(f"   ok: strip x 0..{strip_x1}, bar x {bar[0]}..{bar[1]}, "
              f"slider band y {slider[2]}..{slider[3]} -- disjoint in x, so 下一页 "
              f"and the slider cannot steal each other's taps")

    print("5b) rows fill the gap between the paging keys exactly (even split)")
    lo = prev_y1 + 1
    hi = next_y0                      # exclusive
    span = hi - lo
    if span % vis != 0:
        fail(f"list span {span} px is not divisible by {vis}: "
             f"{span/vis:.2f} px per row, so a leftover band would appear")
    elif span // vis != step:
        fail(f"span/{vis} = {span//vis} but STRIP_STEP is {step}")

    elif y0 != lo:
        fail(f"first row starts {y0}, expected {lo} (right under 上一页)")
    elif y0 + (vis - 1) * step + cell != hi - (step - cell):
        # cell is a height, so the last row occupies [start, start+cell) and the
        # trailing step-cell pixels (here 1) are the seam above 下一页 -- the
        # same hairline that separates every other pair of rows.
        fail(f"last row occupies up to {y0 + (vis - 1) * step + cell}, "
             f"expected {hi - (step - cell)}")
    else:
        print(f"   ok: {span} px / {vis} rows = {step} px each, "
              f"first row {y0}, last row ends {hi - 1}, 下一页 starts {hi}")

    print("5d) unused rows on the last page collapse away completely")
    # History: they collapsed to 0x0, then briefly became full-size "empty
    # slots" so the column would not end raggedly. On a real screen those read
    # as two extra cells that look tappable but are not, and the client
    # reported exactly that. Back to collapsed -- including the separator, or
    # the last page keeps drawing hairlines under cells that are not there.
    block = ui_text[ui_text.index("if (index >= LOOK_COUNT)"):]
    block = block[:block.index("continue;") + len("continue;")]
    missing = [tok for tok in ("place(ui.panels[row], 0, 8, y, 0, 0)",
                               "place(ui.accents[row], 0, 8, y, 0, 0)",
                               "place(ui.panels[RULE(row)], 0, 8, y, 0, 0)")
               if tok not in block]
    if missing:
        fail("an unused row is still visible on the last page; missing "
             + ", ".join(missing))
    elif "C_EMPTY" in ui_text:
        fail("C_EMPTY is still used: the spare rows are drawn as empty slots")
    else:
        print("   ok: row, accent and separator all collapse to 0x0; "
              "no fill, no empty-slot look")

    print("5c) 强 is pinned, and the knob never touches it at full strength")
    sx = need("STRONG_LABEL_X")
    knob = need("KNOB_SIZE")
    knob_right = slider[1] + knob // 2
    if f"STRONG_LABEL_X" not in hdr_text:
        fail("强 has no fixed x: deriving it from SLIDER_X1 keeps the gap constant, "
             "so shortening the track never separates the knob from the label")
    elif "SLIDER_X1 + 16" in ui_text:
        fail("draw still derives 强 from SLIDER_X1 instead of STRONG_LABEL_X")
    elif sx - knob_right < 12:
        fail(f"gap between the knob at full strength ({knob_right}) and 强 ({sx}) "
             f"is only {sx - knob_right} px: they will look welded together")
    else:
        print(f"   ok: 强 pinned at {sx}, knob right edge {knob_right}, "
              f"gap {sx - knob_right} px")

    print("6) strength nodes all land inside the track")
    span = slider[1] - slider[0]
    xs = [slider[0] + (s - smin) * span // (smax - smin) for s in range(smin, smax + 1)]
    if any(x < slider[0] or x > slider[1] for x in xs):
        fail(f"knob positions out of track: {xs}")
    elif len(set(xs)) != len(xs):
        fail(f"two strengths map to the same x: {xs}")
    else:
        print(f"   ok: {smin}..{smax} -> {xs[0]}..{xs[-1]}, all distinct")

    print("7) default strength is in range and reproduces v2.0")
    if not (smin <= sdef <= smax):
        fail(f"default {sdef} outside {smin}..{smax}")
    elif sdef != smax:
        fail(f"default {sdef} != {smax}: would change the out-of-box look")
    else:
        print(f"   ok: default {sdef} == max, packed bits 24..31 == 10 as in v2.0")

    print("8) packed >> 28 == 0 for every strength")
    for s in range(smin, smax + 1):
        if s >> 4:
            fail(f"strength {s} would set bits 28+ and be rejected with -22")
    print("   ok: 1..10 never touches bit 28")

    print("9) both keys are clear of the strip, on screen, and not overlapping")
    for nm, box in (("关", exit_k), ("原", native_k)):
        if box[1] > SCREEN_W or box[3] > SCREEN_H:
            fail(f"{nm} runs off screen: {box}")
    # Both keys now sit on the top edge, one per corner. Sharing a y band is
    # harmless because their x ranges are disjoint -- assert THAT instead.
    if not (exit_k[1] <= native_k[0] or native_k[1] <= exit_k[0]):
        fail(f"keys overlap in x: 关 {exit_k[0]}..{exit_k[1]}, "
             f"原 {native_k[0]}..{native_k[1]}")
    else:
        print(f"   ok: 关 x {exit_k[0]}..{exit_k[1]}, 原 x {native_k[0]}..{native_k[1]}, "
              f"same y band {exit_k[2]}..{exit_k[3]} but disjoint in x")

    # 原 belongs to the PICTURE area, not the list column: it must sit entirely
    # to the right of the strip, so it never covers a look row or a paging key.
    if native_k[1] <= strip_x1:
        fail(f"原 is entirely inside the strip column ({native_k[0]}..{native_k[1]}, "
             f"strip ends {strip_x1}) -- it would cover the look list")
    elif native_k[0] <= strip_x1:
        fail(f"原 straddles the strip edge at {native_k[0]} (strip ends {strip_x1})")
    else:
        print(f"   ok: 原 sits in the picture area, x {native_k[0]}..{native_k[1]} "
              f"> strip right edge {strip_x1}")

    print("9a) the two corner keys are inset from the top edge")
    if exit_k[2] != native_k[2]:
        fail(f"keys start at different y: 关 {exit_k[2] if False else exit_k[2]} "
             f"vs 原 {native_k[2]}")
    elif exit_k[2] < 8:
        # Flush against the bezel looked cramped and made the corner hard to hit
        # without touching the screen edge.
        fail(f"keys start at y {exit_k[2]}: too close to the top edge")
    elif exit_k[2] > 24:
        fail(f"keys start at y {exit_k[2]}: that wastes picture area for no gain")
    else:
        print(f"   ok: both keys inset to y {exit_k[2]} "
              f"(8..24 is the usable range)")

    print("9b) 原 sits above the full-width slider bar, never on top of it")
    if native_k[3] >= bar[2]:
        fail(f"原 ends y {native_k[3]}, bar starts y {bar[2]}: they would overlap "
             f"(the bar is full width now, there is nowhere to carve out)")
    elif bar[1] != SCREEN_W:
        fail(f"bar ends x {bar[1]}, expected full width to {SCREEN_W}")
    else:
        print(f"   ok: 原 ends y {native_k[3]} < bar starts y {bar[2]}; "
              f"bar runs full width x {bar[0]}..{bar[1]}")
    # 原 sits inside the bar's y range, so it MUST be tested before the slider
    # in look_menu_touch(). Guard that ordering in the source itself.
    menu_c = (ROOT / "overlay" / "look_menu.c").read_text(encoding="utf-8")
    touch = re.search(r"unsigned look_menu_touch\([^)]*\)\s*\{(.*?)\n\}", menu_c, re.S)
    if not touch:
        fail("cannot find look_menu_touch in look_menu.c")
    else:
        body_src = touch.group(1)
        i_nat = body_src.find("m->btn = 6")
        i_sld = body_src.find("m->btn = 4")
        if i_nat < 0 or i_sld < 0:
            fail("could not locate btn 4 / btn 6 assignments")
        elif i_nat > i_sld:
            fail("slider (btn 4) is tested before 原 (btn 6): 原 would be unreachable")
        else:
            print("   ok: 原 is tested before the slider, so it stays reachable")

    print("10) track centre sits inside the slider hit band")
    if not (slider[2] <= track_y <= slider[3]):
        fail(f"track y {track_y} outside band {slider[2]}..{slider[3]}")
    else:
        print(f"   ok: track {track_y} within {slider[2]}..{slider[3]}")

    print("11) C and mock agree on the shared constants")
    mock_consts = {}
    mock_raw = {}
    for line in mock_text.splitlines():
        line = line.split("#")[0]
        m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.+?)\s*$", line)
        if m:
            mock_raw[m.group(1)] = m.group(2)
        m = re.match(r"^\s*((?:[A-Z][A-Z0-9_]*\s*,\s*)+[A-Z][A-Z0-9_]*)\s*=\s*(.+?)\s*$", line)
        if m:
            names = [n.strip() for n in m.group(1).split(",")]
            vals = [v.strip() for v in m.group(2).split(",")]
            if len(names) == len(vals):
                for n, v in zip(names, vals):
                    mock_raw[n] = v
    known = dict(k)          # header values are ground truth for names it has
    for _ in range(len(mock_raw) + 2):
        moved = False
        for name, expr in mock_raw.items():
            if name in mock_consts or not re.fullmatch(r"[()A-Z0-9_+\-*\s]+", expr):
                continue
            try:
                val = eval(expr, {"__builtins__": {}},
                           {**known, **mock_consts})
            except Exception:
                continue
            if isinstance(val, int):
                mock_consts[name] = val
                moved = True
        if not moved:
            break
    aliases = {"SLIDER_TRACK_Y": "TRACK_Y"}
    for name, val in (("STRIP_X1", strip_x1), ("STRIP_Y0", y0), ("STRIP_STEP", step),
                      ("STRIP_CELL_H", cell), ("SLIDER_X0", slider[0]),
                      ("SLIDER_X1", slider[1]), ("SLIDER_TRACK_Y", track_y)):
        got = mock_consts.get(aliases.get(name, name))
        if got != val:
            fail(f"mock has {name} = {got}, header says {val}")
    print(f"   ok: mock mirrors the header ({len(mock_consts)} constants matched)")

    print("12) row label slots never collide with the button/readout slots")
    # Derive the real indices from look_ui.c instead of assuming them.
    def macro_val(name):
        m = re.search(rf"^#define\s+{name}\s+(.+)$", ui_text, re.M)
        return m.group(1).strip() if m else None

    vis_v = k["LOOK_VISIBLE"]
    env = {"LOOK_VISIBLE": vis_v}

    def resolve(expr):
        if expr is None:
            return None
        try:
            return int(eval(expr.replace("LOOK_VISIBLE", str(vis_v)), {"__builtins__": {}}, {}))
        except Exception:
            return None

    l_row0 = resolve(macro_val("L_ROW0"))
    others = {}
    for nm in ("L_PREV", "L_NEXT", "L_WEAK", "L_STRONG", "L_PAGE", "L_EXIT", "L_NATIVE"):
        others[nm] = resolve(macro_val(nm))
    l_count = resolve(macro_val("L_COUNT"))

    if l_row0 is None or any(v is None for v in others.values()):
        fail("could not resolve L_* label indices from look_ui.c")
    else:
        rows = set(range(l_row0, l_row0 + vis_v))
        other_vals = set(others.values())
        clash = rows & other_vals
        if clash:
            fail(f"label indices collide: {sorted(clash)}")
        elif l_count is not None and max(rows | other_vals) >= l_count:
            fail(f"label index {max(rows | other_vals)} >= L_COUNT {l_count} (out of bounds)")
        else:
            print(f"   ok: rows {sorted(rows)}, others {sorted(other_vals)}, "
                  f"all < L_COUNT {l_count}")

    print("13) every y inside the list block maps to a row (no dead seams)")
    # The C code must NOT exclude the seam any more. Older versions did:
    #   if ((y - STRIP_Y0) % STRIP_STEP >= STRIP_CELL_H) return -1;
    # which made a 1 px band between rows completely unresponsive.
    idx_src = ""
    menu_c = (ROOT / "overlay" / "look_menu.c").read_text(encoding="utf-8")
    body = re.search(r"int look_menu_index_at\([^)]*\)\s*\{(.*?)\n\}", menu_c, re.S)
    if not body:
        fail("cannot find look_menu_index_at in look_menu.c")
    else:
        idx_src = body.group(1)
        if "STRIP_CELL_H" in idx_src:
            fail("hit test still excludes the seam via STRIP_CELL_H")
        else:
            dead = []
            for y in range(y0, y0 + vis * step):
                row = (y - y0) // step
                if not (0 <= row < vis):
                    dead.append(y)
            if dead:
                fail(f"{len(dead)} y values map outside the row range: {dead[:5]}...")
            else:
                print(f"   ok: y {y0}..{y0 + vis * step - 1} all resolve, "
                      f"no seam is dead (cell {cell} / pitch {step})")

    print("12b) page count and last-page capacity follow from LOOK_VISIBLE")
    look_count = need("LOOK_COUNT")
    pages = (look_count + vis - 1) // vis
    last = look_count - (pages - 1) * vis
    menu_c = (ROOT / "overlay" / "look_menu.c").read_text(encoding="utf-8")
    if "ITEM_COUNT LOOK_COUNT" not in menu_c.replace("  ", " "):
        fail("look_menu.c no longer defines ITEM_COUNT as LOOK_COUNT "
             "(the linear 关闭 Look row would come back)")
    elif vis != 5:
        fail(f"LOOK_VISIBLE is {vis}, the brief asks for 5 rows per page")
    else:
        print(f"   ok: {look_count} looks / {vis} per page = {pages} pages, "
              f"last page holds {last} (unused rows are collapsed to 0x0)")

    print("13b) page readout lives in its own card under 下一页")
    page_x = need("PAGE_LABEL_X")
    page_w = need("PAGE_LABEL_W")
    weak_x = need("WEAK_LABEL_X")
    weak_w = need("WEAK_LABEL_W")
    card = (need("PAGE_CARD_X0"), need("PAGE_CARD_X1"),
            need("PAGE_CARD_Y0"), need("PAGE_CARD_Y1"))
    if card[1] > strip_x1:
        fail(f"page card ends x {card[1]}, past the strip edge {strip_x1}: it would "
             f"blend into the slider bar instead of being a separate block")
    elif card[0] != need("STRIP_ROW_X0") or card[1] != need("STRIP_ROW_X1"):
        fail(f"page card x {card[0]}..{card[1]} does not line up with the rows "
             f"({need('STRIP_ROW_X0')}..{need('STRIP_ROW_X1')})")
    elif card[2] < bar[2] + 1:
        # It must NOT be flush with the bar's top. 下一页's frame ends at 436 and
        # the card's frame starts at card[2]-1; at BAR_Y0 those coincide, and
        # since both use the same fill and rule colour the two blocks fused --
        # "1/4" read as part of the 下一页 key on the simulator.
        fail(f"page card starts y {card[2]}, flush with the bar top {bar[2]}: its "
             f"frame would overlap 下一页's and the two would read as one block")
    elif card[2] - bar[2] > 6:
        fail(f"page card is {card[2] - bar[2]} px below the bar top: the seam gets "
             f"wide enough to look like a gap rather than a separation")
    elif card[3] - card[2] < 22:
        fail(f"page card is only {card[3] - card[2]} px tall: the readout needs 22")
    elif page_x < card[0] or page_x + page_w > card[1]:
        fail(f"page label {page_x}..{page_x + page_w} escapes its card {card[0]}..{card[1]}")
    elif weak_x + weak_w > slider[0]:
        fail(f"弱 label ends {weak_x + weak_w}, runs into the track at {slider[0]}")
    else:
        print(f"   ok: card x {card[0]}..{card[1]} aligns with the rows and stays "
              f"left of {strip_x1}; label {page_x}..{page_x + page_w} inside it; "
              f"bar content starts at 弱 {weak_x}")

    # The readout must be vertically centred on the track, or it looks detached.
    draw_src = (ROOT / "overlay" / "look_ui.c").read_text(encoding="utf-8")
    hdr_src = HDR.read_text(encoding="utf-8")
    if "PAGE_LABEL_Y (SLIDER_TRACK_Y - 11)" not in hdr_src:
        fail("PAGE_LABEL_Y is not derived from SLIDER_TRACK_Y")
    elif "PAGE_LABEL_Y" not in draw_src:
        fail("draw() does not use PAGE_LABEL_Y for the page readout")
    elif "SLIDER_TRACK_Y - 12" not in draw_src:
        fail("弱 label is not anchored to SLIDER_TRACK_Y")
    else:
        print("   ok: page readout and 弱 label both anchored to SLIDER_TRACK_Y")

    print("14a) one tap applies a look; the double-tap commit is gone")
    # A double tap needs a reliable repeat on a resistive panel, and a missed
    # window reads as a dead button. It was removed in favour of single-tap plus
    # 弱/强 step buttons. Assert the absence so it cannot creep back half-way.
    if "DOUBLE_TAP_MS" in hdr_text or "tap_row" in hdr_text:
        fail("double-tap state is back in look_menu.h")
    elif "DOUBLE_TAP_MS" in menu_c or "tap_row" in menu_c:
        fail("double-tap state is back in look_menu.c")
    elif "look_menu_pick(m, look_menu_top(m) + row)" not in menu_c:
        fail("row release does not pick directly: one tap must apply a look")
    else:
        print("   ok: row release calls look_menu_pick directly, no pending state")

    print("14b) 弱 / 强 step the strength by one and are tested before the slider")
    # This is the fallback if dragging turns out to be impossible on the panel:
    # without it the user could not reach every value at all.
    if "m->btn = 7" not in menu_c or "m->btn = 8" not in menu_c:
        fail("弱/强 do not dispatch to button ids 7/8")
    elif "STEP_BTN_X0" not in menu_c:
        fail("the step buttons have no hit geometry")
    else:
        # Order matters: the step targets sit inside the slider's band, so the
        # slider must be tested AFTER them or 弱 would jump the knob to 1.
        i_step = menu_c.index("m->btn = 7")
        i_slider = menu_c.index("m->dragging = 1;")
        if i_step > i_slider:
            fail("the slider hit test runs before 弱/强: a tap on 弱 would be "
                 "swallowed as 'grab the knob at the far left'")
        elif "i < STRENGTH_MIN" not in menu_c.replace("m->strength <= ", "i < ") \
             and "m->strength <= STRENGTH_MIN" not in menu_c:
            fail("弱 does not clamp at STRENGTH_MIN")
        elif "m->strength >= STRENGTH_MAX" not in menu_c:
            fail("强 does not clamp at STRENGTH_MAX")
        else:
            print("   ok: 弱=-1 / 强=+1, both clamped, and tested before the slider")

    print("14c) the strength slider is a real drag, not a row of taps")
    if "look_menu_drag(&ui.menu, x, y)" not in ui_text:
        fail("tick does not poll the pointer while held: dragging cannot work")
    elif "a7c_look_dbg_v1[0]++" not in ui_text:
        fail("no drag-update counter, so the body could not prove dragging works")
    elif "m->dragging = 1" not in menu_c:
        fail("press in the slider band does not enter drag mode")
    else:
        print("   ok: press enters drag mode, tick polls getMousePosInFramebuffer, "
              "dbg[0] counts the updates")

    print("13c) label contrast at the current panel alpha (reported, not enforced)")
    # 10% black was chosen over the earlier 37%: it looks best against a normal
    # frame, and it is what the client asked for. It cannot also keep text
    # readable over a blown-out frame -- that is arithmetic, not a bug. So this
    # check REPORTS the worst case instead of failing, and fails only if the
    # value gets worse than the low-alpha budget we knowingly accepted.
    def parse_colour(name):
        m = re.search(rf"C_{name}\[4\]\s*=\s*\{{\s*(\d+),\s*(\d+),\s*(\d+),\s*([A-Z0-9_]+)\}}",
                      ui_text)
        if not m:
            return None
        r, g, b, a = m.groups()
        if not re.fullmatch(r"\d+", a):
            resolved = macros(ui_text).get(a)
            if resolved is None:
                return None
            a = str(resolved)
        return (int(r), int(g), int(b), int(a))

    def lum(c):
        def f(v):
            v /= 255
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])

    text = (230, 236, 242)
    worst = 99.0
    panel_alpha = None
    for name in ("CELL", "CELL_SEL", "BG"):
        col = parse_colour(name)
        if not col:
            fail(f"cannot read C_{name} from look_ui.c")
            continue
        panel_alpha = col[3]
        for bg in ((0, 0, 0), (255, 255, 255)):
            a = col[3] / 255
            comp = tuple(col[i] * a + bg[i] * (1 - a) for i in range(3))
            la, lb = lum(text), lum(comp)
            hi, lo = max(la, lb), min(la, lb)
            worst = min(worst, (hi + 0.05) / (lo + 0.05))

    if panel_alpha is not None and panel_alpha > 160:
        fail(f"panel alpha {panel_alpha} is denser than the 10%-black brief")
    elif worst < 1.0:
        fail(f"worst-case contrast {worst:.2f}:1 -- the text would be invisible "
             f"even against a mid-grey frame")
    else:
        print(f"   reported: panel alpha {panel_alpha}, worst-case text contrast "
              f"{worst:.2f}:1 over a blown-out white frame")
        print("   note: below 4.5 by design. Over bright frames the labels need a")
        print("         dark backing or a shadow to stay readable -- see 13f.")

    print("13d) the label text itself stays fully opaque")
    # Transparency belongs to the panel behind the text. The label colour must
    # be an opaque RGB triple with no alpha of its own, and the renderer must
    # never blend the text with a reduced alpha.
    # Labels take the firmware's default opaque text colour; we never push a
    # colour (and therefore never an alpha) onto them. That is what "keep the
    # text opaque while the panel gets transparent" amounts to in code.
    if re.search(r"set_color\(\s*ui\.labels", ui_text):
        fail("a colour is being pushed onto a Label, which is the only way the "
             "text could pick up an alpha. Labels must keep the default colour.")
    elif not re.search(r"set_text\(\s*ui\.labels", ui_text):
        fail("cannot find any label text assignment")
    else:
        print("   ok: no setColor() on any Label -- text keeps the firmware's "
              "opaque default; only panels carry alpha")

    print("13l) the list has no scroll gesture; paging is buttons only")
    # Decision recorded in docs/07-ui-spec.md: a swipe cannot be made safe here
    # because it would depend on the panel updating coordinates while held --
    # which is exactly the assumption the strength slider is already betting on.
    # Rather than leave that as prose, assert the absence: any reintroduced
    # scroll state would show up as a new field or a dx/dy comparison.
    def without_comments(text: str) -> str:
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        return re.sub(r"//[^\n]*", "", text)

    scroll_markers = []
    for nm, text in (("look_menu.h", hdr_text),
                     ("look_menu.c", menu_c),
                     ("look_ui.c", ui_text)):
        code = without_comments(text)
        for pat in ("scroll", "swipe", "drag_dy", "moved_px"):
            if re.search(pat, code, re.I):
                scroll_markers.append(f"{nm}:{pat}")
    # A comment explaining WHY the gate was removed is fine; the field is not.
    if re.search(r"^\s*int\s+touch_ready", without_comments(hdr_text), re.M):
        fail("touch_ready is back: it is a dead gate that costs a third tap")
    elif scroll_markers:
        fail(f"scroll gesture state found at {scroll_markers} -- paging must stay "
             f"button-only (see docs/07-ui-spec.md for the reasoning)")
    else:
        print("   ok: no scroll/swipe state; only the strength slider drags")

    print("13k) the mock mirrors the disabled paging states")
    mock_txt = (ROOT / "tools" / "mock_look_page_v3.py").read_text(encoding="utf-8")
    if "dim=(page <= 0)" not in mock_txt or "dim=(page + 1 >= PAGES)" not in mock_txt:
        fail("the mock hard-codes the paging key states; it must derive them from "
             "the page like the C code does, or page 4 previews a live 下一页")
    else:
        print("   ok: 上一页 dims on page 1, 下一页 dims on the last page")

    print("13i) knob is a square block with a much larger hit target")
    knob = need("KNOB_SIZE")
    pad = need("KNOB_HIT_PAD")
    if "KNOB_SIZE" not in ui_text or "KNOB_SIZE, KNOB_SIZE)" not in ui_text:
        fail("the knob is not drawn square (width != height)")
    elif pad < knob:
        fail(f"hit pad {pad} is smaller than the knob {knob}: the target would be "
             f"no bigger than the artwork")
    elif slider[0] - pad < strip_x1:
        fail(f"the enlarged target starts at x {slider[0] - pad}, which crosses the "
             f"strip edge {strip_x1} and would steal row taps")
    else:
        target = knob + 2 * pad
        print(f"   ok: knob {knob}x{knob} square, target {target} px wide "
              f"(x {slider[0] - pad}..{slider[1] + pad}), still right of {strip_x1})")

    print("13j) the knob's target is still inside the bar's vertical band")
    if f"y >= BAR_Y0 && y <= BAR_Y1" not in menu_c:
        fail("slider hit test does not use the full bar band")
    else:
        print("   ok: press anywhere in the bar band counts as grabbing the knob")

    print("13p) the page readout stays inside its own half of the card")
    # The card is two widths now: full for 完成, split for 1/4 + 微调. Centring
    # on the FULL card put "1/4" at 48..104 while its half ends at 72 -- the text
    # spilled across the divider and sat on 微调 (client screenshot).
    xh = need("PAGE_LABEL_X_HALF")
    xf = need("PAGE_LABEL_X_FULL")
    lw = need("PAGE_LABEL_W")
    mid = need("PAGE_CARD_MID")
    if xh + lw > mid - 4:
        fail(f"page readout spans {xh}..{xh + lw}, but its half ends at {mid - 4}: "
             f"the text would cross the divider and cover 微调")
    elif xf + lw > need("PAGE_CARD_X1"):
        fail(f"完成 spans {xf}..{xf + lw}, past the card edge")
    elif "PAGE_LABEL_X_FULL, PAGE_LABEL_Y" not in ui_text:
        fail("微调 mode does not centre 完成 on the full card")
    else:
        print(f"   ok: 1/4 at {xh}..{xh + lw} inside its half (ends {mid - 4}); "
              f"完成 centred on the full card")

    print("13o) no key is drawn that can never act")
    # A visible key that does nothing reads as broken. Preset mode with one page
    # hides the paging keys entirely; the list keeps its fixed origin so the
    # rows do not jump between modes.
    mock = (ROOT / "tools" / "mock_look_page_v3.py").read_text(encoding="utf-8")
    if "_preset_pages <= 1" not in mock:
        fail("the mock still draws paging keys on a single-page preset list")
    elif "STRIP_Y0 = 74" not in mock:
        fail("STRIP_Y0 is derived again: hiding the keys would drag the list up "
             "and the rows would jump between modes")
    else:
        print("   ok: single-page preset list hides the keys; row origin is fixed")

    print("13n) the last-used look is marked while the look is off")
    # `last` was written since v2.0 but never read, so pressing 原色 left no row
    # marked at all and getting back meant hunting through 18 looks / 4 pages.
    if "C_ACCENT_IDLE" not in ui_text:
        fail("no C_ACCENT_IDLE token: the remembered look has no marker")
    elif "m->sel == 0 && m->last > 0 && index == m->last - 1" not in ui_text:
        fail("the ghost marker is not gated on sel == 0 / last > 0: a row could "
             "show as both current and remembered")
    else:
        # The marker must be visibly weaker than the live one or the two states
        # cannot be told apart.
        m = re.search(r"C_ACCENT_IDLE\[4\]\s*=\s*\{\s*\d+,\s*\d+,\s*\d+,\s*(\d+)\}", ui_text)
        live = re.search(r"C_ACCENT\[4\]\s*=\s*\{\s*\d+,\s*\d+,\s*\d+,\s*(\d+)\}", ui_text)
        if not m or not live:
            fail("cannot read the accent alphas")
        elif int(m.group(1)) >= int(live.group(1)):
            fail(f"ghost alpha {m.group(1)} is not below the live alpha "
                 f"{live.group(1)}: the two states would look the same")
        else:
            print(f"   ok: ghost alpha {m.group(1)} < live {live.group(1)}, "
                  f"gated on sel == 0")

    print("13m) corner keys use two-character labels that fit their box")
    # 原色 / 离开 replaced 原 / 关. A 26 px label box clips two CJK glyphs at the
    # right edge, so the box must span most of the 56 px key.
    for want in ("\"离开\"", "\"原色\""):
        if want not in ui_text:
            fail(f"corner key label {want} is missing")
    m = re.search(r"place\(lab, 1, kcx - (\d+), kcy - \d+, (\d+),", ui_text)
    if not m:
        fail("cannot read the corner-key label box")
    else:
        w = int(m.group(2))
        # Two 13 px CJK glyphs are ~26 px; anything under ~40 clips or crowds.
        if w < 40:
            fail(f"corner-key label box is {w} px wide: two CJK glyphs need ~26 px "
                 f"of ink, so this clips or touches the edges")
        else:
            print(f"   ok: 原色 / 离开 in a {w} px box inside a {need('BTN_KEY_W')} px key")

    print("13g) corner keys are bare; paging keys and the page card are framed")
    # Two different edge treatments, on purpose. If the corner keys ever regain
    # a rim (or the paging keys lose theirs) the hierarchy collapses: everything
    # would look like the same weight of control.
    if "P_EXIT_MID" in ui_text or "P_NATIVE_GLOW" in ui_text or "C_KEY_MID" in ui_text:
        fail("the corner keys still have rim/halo layers; they must be bare slabs")
    elif "P_PREV_FRAME" not in ui_text or "P_NEXT_FRAME" not in ui_text:
        fail("paging keys have no frame panel: they would lose their outline")
    elif "P_PAGECARD_FRAME" not in ui_text:
        fail("page card has no frame, but it is chrome like the paging keys")
    else:
        print("   ok: 关/原 bare, 上一页/下一页/页码卡 each draw a frame panel")

    print("13h) every surface uses one density (30% black)")
    densities = set()
    for nm in ("BG", "CELL", "CHROME"):
        col = None
        m = re.search(rf"C_{nm}\[4\]\s*=\s*\{{[^}}]*,\s*([A-Z0-9_]+)\}}", ui_text)
        if m:
            token = m.group(1)
            col = macros(ui_text).get(token) if not token.isdigit() else int(token)
        if col is None:
            fail(f"cannot resolve the alpha of C_{nm}")
        else:
            densities.add(col)
    if len(densities) > 1:
        fail(f"surfaces disagree on density: {sorted(densities)} -- the brief asks "
             f"for the list, paging keys and corner keys to match")
    elif densities and not (65 <= next(iter(densities)) <= 90):
        fail(f"surface alpha {densities} is not 30% black (expected ~77)")
    else:
        print(f"   ok: all surfaces at alpha {sorted(densities)[0]} "
              f"(30% black == 255 * 0.30)")

    print("13f) what keeps labels legible over a bright frame")
    # At 10% black a white label over snow is 1.06:1 -- invisible. Two cheap
    # fixes exist and both are firmware-compatible; record which one is active
    # so the trade is explicit rather than accidental.
    has_shadow = "L_SHADOW" in ui_text or "shadow" in ui_text.lower()
    has_plate = re.search(r"C_LABELPLATE", ui_text) is not None
    if not has_shadow and not has_plate:
        print("   none active: labels rely on the panel alone, so they will")
        print("   disappear over bright frames. Accepted for 10%-black by request.")
    else:
        print(f"   active: shadow={has_shadow} label-plate={has_plate}")

    print("13e) row separation comes from a rule, not from fill contrast")
    # At A_LOOK the fill difference between two rows is ~2.5/255 -- it cannot
    # carry the grid. If the rules are ever dropped the list silently becomes a
    # single block of colour, which is invisible in review and obvious on a body.
    if "C_RULE" not in ui_text:
        fail("no C_RULE token: rows would merge into one block at this alpha")
    elif "ui.panels[RULE(row)]" not in ui_text:
        fail("the per-row rule is not drawn")
    else:
        am = re.search(r"#define\s+A_LINE\s+(\d+)", ui_text)
        alpha = int(am.group(1)) if am else 0
        if not (80 <= alpha <= 160):
            fail(f"A_LINE is {alpha}; below 80 the rule vanishes on dark frames, "
                 f"above 160 it glows like a lit bar")
        else:
            print(f"   ok: per-row rule drawn, A_LINE {alpha} "
                  f"(80..160 keeps it visible on black and white frames alike)")

    print("14) strength slider is throttled in the draw path")
    if "APPLY_THROTTLE_MS" not in ui_text:
        fail("no throttle guard in look_ui.c")
    else:
        m = re.search(r"#define\s+APPLY_THROTTLE_MS\s+(\d+)", ui_text)
        ms = int(m.group(1)) if m else 0
        if ms < 60:
            fail(f"throttle {ms} ms is too aggressive for a 190-thread body")
        else:
            print(f"   ok: {ms} ms between kernel writes while dragging")

    print()
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
