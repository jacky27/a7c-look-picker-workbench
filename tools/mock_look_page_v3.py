"""Render a 640x480 pixel mock of the v3 LOOK page (for review / README).

Geometry mirrors src/look_menu.h exactly; if you change a macro there, change
it here too or the mock stops being evidence (tools/check_ui_layout.py enforces
the shared constants).
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 640, 480
STRIP_X1 = 152
STRIP_ROW_H, BTN_PAGE_H, VIS = 59, 67, 5
# Pinned, NOT derived from the paging key. When the keys are hidden (preset mode
# with a single page) a derived origin dragged the whole list up ~60 px, which
# made the rows jump between modes. The rows sit in the same place always; the
# keys simply are not drawn.
STRIP_Y0 = 74
STRIP_STEP = STRIP_ROW_H
STRIP_CELL_H = STRIP_ROW_H - 1
STRIP_ROW_X0, STRIP_ROW_X1, ACCENT_W = 4, 148, 4
BAR_Y0, BAR_Y1 = 436, 480
NATIVE_Y1 = 6 + 52
BTN_PREV_Y0, BTN_PREV_Y1 = 6, 6 + BTN_PAGE_H
BTN_NEXT_Y1 = BAR_Y0
BTN_NEXT_Y0 = BTN_NEXT_Y1 - BTN_PAGE_H
BTN_KEY_TOP = 14
EXIT_X0, EXIT_X1, EXIT_Y0, EXIT_Y1 = 566, 622, BTN_KEY_TOP, BTN_KEY_TOP + 52
NATIVE_X0, NATIVE_X1, NATIVE_Y0 = STRIP_X1 + 16, STRIP_X1 + 16 + 56, BTN_KEY_TOP
NATIVE_Y1 = NATIVE_Y0 + 52
BAR_X0, BAR_X1 = 152, 640
PAGE_LABEL_W = 56
PAGE_LABEL_X = (STRIP_X1 - PAGE_LABEL_W) // 2
WEAK_LABEL_X, WEAK_LABEL_W = 168, 28
PAGE_CARD_X0, PAGE_CARD_X1 = 4, STRIP_X1 - 4
SLIDER_X0, SLIDER_X1, TRACK_Y = 206, 566, 458
STRONG_LABEL_X = 596
SEGS, SEG_GAP = 10, 2
KNOB_SIZE, KNOB_HIT_PAD = 18, 44
STEP_W = 44   # matches STEP_BTN_W in look_menu.h

FONT = r"C:\Windows\Fonts\msyh.ttc"

C_BG = (0, 0, 0)
C_BORDER = (150, 160, 175)
C_CELL = (0, 0, 0)
C_CELL_SEL = (26, 12, 4)
C_ACCENT = (234, 106, 28)
C_MUTED = (150, 160, 175)
C_SEG_OFF = (34, 39, 48)
C_TEXT = (230, 236, 242)
C_RULE = (150, 160, 175)
C_RULE_HOT = (234, 106, 28)

names = ["ST 标准", "PT 人像", "NT 中性", "FL 胶片", "FL2",
         "FL3", "IN 即刻", "SH 高调", "ClassicChrome",
         "ClassicNeg", "NostalgicNeg", "Astia", "Velvia", "ProNegHi",
         "ProNegStd", "Provia", "GR_Positive", "GR_Negative"]

A_PANEL = 77        # 30% black, matches src/look_ui.c
A_LINE = 110        # row rule alpha, tuned in src/look_ui.c
A_CURRENT = 110     # current-row fill, one step denser than the rest
C_CHROME = (0, 0, 0)
A_CHROME = A_PANEL   # every surface has the same density now

img = Image.new("RGB", (W, H), (44, 52, 60))
# PIL quirk that silently faked every earlier preview: an RGBA fill drawn onto
# an **RGBA** canvas WRITES the alpha instead of blending it, and the later
# convert("RGB") throws that alpha away -- so a 10%-black panel rendered as
# solid black. On an **RGB** canvas the same call blends correctly, and repeated
# fills accumulate. The canvas must therefore stay RGB.
d = ImageDraw.Draw(img, "RGBA")


def rgba(rgb, alpha=A_PANEL):
    """Premultiply-free overlay tuple; PIL blends RGBA draws onto the base."""
    return (rgb[0], rgb[1], rgb[2], alpha)

# Real viewfinder stand-in: a gaussian-blurred frame, so the panels' 37%
# transparency is shown against something photographic rather than a gradient.
import os
VF = Path(os.environ.get("VF_BG",
    str(Path(__file__).resolve().parent.parent / "docs" / "images" / "viewfinder-blur.png")))
if VF.exists():
    img.paste(Image.open(VF).convert("RGB").resize((W, H)), (0, 0))
else:
    for y in range(H):
        v = int(58 + 38 * (y / H))
        d.line([(0, y), (W, y)], fill=(v, v + 11, v + 21, 255))

f_small = ImageFont.truetype(FONT, 13)
f_name = ImageFont.truetype(FONT, 15)

# Demo state, overridable so a single page can be rendered on demand.
#   sel 0 means "nothing selected" (page 4 has no current look in this demo)
sel = int(os.environ.get("VF_SEL", "4"))      # index+1, 0 = none
page = int(os.environ.get("VF_PAGE", "0"))    # 0-based
strength = int(os.environ.get("VF_STR", "10"))
# 1 = the 微调 screen: the five rows become the imaging fields, the bottom
# slider drives the selected one. Rendered so the interaction can be reviewed
# before any C is written.
adjust_mode = int(os.environ.get("VF_MODE", "0"))
# Representative values, not all zero: a positive, a negative, a neutral and
# the one-way 褪色, so the mock exercises every visual state at once.
ADJ = [("对比度", 3), ("饱和度", 5), ("高光", -2), ("阴影", 0), ("褪色", 1)]
ADJ_SEL = int(os.environ.get("VF_ADJ_SEL", "0"))
# Preset list mode: the same five-row window shows saved presets instead of
# looks or fields. Three modes share one window, so no extra widget budget.
PRESETS = [("Velvia-1", 13), ("Astia-2", 12), ("GR_Neg-1", 18)]
# A second, longer set for checking the multi-page layout (paging keys appear,
# page readout appears in the picture area).
if os.environ.get("VF_PRESET_MANY"):
    PRESETS = [(f"P{i}", (i % 18) + 1) for i in range(1, 8)]
preset_mode = int(os.environ.get("VF_PRESET", "0"))
# The remembered look (1-based kernel slot), shown with a dim orange bar while
# the look is OFF. 0 = nothing remembered.
last_look = int(os.environ.get("VF_LAST", "0"))
ADJ_MIN, ADJ_MAX = -9, 9
top = page * VIS


def full_button(y0, y1, text, dim=False):
    # 1 px outline drawn as a slightly larger frame, same trick as the C code.
    d.rectangle([3, y0 - 1, STRIP_X1 - 3, y1 + 1], fill=rgba(C_RULE, A_LINE))
    d.rectangle([4, y0, STRIP_X1 - 4, y1], fill=rgba((26, 30, 37) if dim else C_CHROME,
                                                    70 if dim else A_CHROME))
    tw = d.textlength(text, font=f_small)
    d.text((4 + (STRIP_X1 - 8 - tw) / 2, y0 + (y1 - y0 - 16) / 2),
           text, font=f_small, fill=C_TEXT)


# Left strip plate: 37% transparent, so the live view reads through it.
d.rectangle([0, 0, STRIP_X1 - 1, H], fill=rgba(C_BG))
d.rectangle([STRIP_X1 - 2, 0, STRIP_X1 - 1, H], fill=rgba(C_BORDER, 90))

# Rows first, then the paging keys on top: the keys must win any overlap,
# same z-order the C code gets by painting keys after the list.
for row in range(VIS):
    idx = top + row
    y = STRIP_Y0 + row * STRIP_STEP
    # The last page holds 18 - 15 = 3 looks. The spare rows are drawn as EMPTY
    # SLOTS: same outline, much fainter fill, no accent bar, no text. They are
    # inert (the hit test ignores them), but visible -- collapsing them left a
    # ragged end that read as a rendering bug.
    if preset_mode:
        if idx >= len(PRESETS):
            if row < VIS - 1:
                d.rectangle([STRIP_ROW_X0, y + STRIP_CELL_H, STRIP_ROW_X1, y + STRIP_CELL_H],
                            fill=rgba(C_RULE, A_LINE))
            d.rectangle([STRIP_ROW_X0, y, STRIP_ROW_X1, y + STRIP_CELL_H - 1],
                        fill=rgba((0, 0, 0), 20))
            continue
        pname, pslot = PRESETS[idx]
        is_cur = idx == 0
        d.rectangle([STRIP_ROW_X0, y + STRIP_CELL_H, STRIP_ROW_X1, y + STRIP_CELL_H],
                    fill=rgba(C_RULE_HOT if is_cur else C_RULE, A_LINE))
        d.rectangle([STRIP_ROW_X0, y, STRIP_ROW_X1, y + STRIP_CELL_H - 1],
                    fill=rgba(C_CELL_SEL if is_cur else C_CELL,
                              A_CURRENT if is_cur else A_PANEL))
        d.rectangle([STRIP_ROW_X0, y, STRIP_ROW_X0 + ACCENT_W, y + STRIP_CELL_H - 1],
                    fill=rgba(C_ACCENT if is_cur else C_MUTED, 255 if is_cur else 90))
        # A preset shows its own name plus the look it came from -- the whole
        # point of a preset is that the name alone does not tell you the look.
        d.text((STRIP_ROW_X0 + 14, y + (STRIP_CELL_H - 17) // 2), pname,
               font=f_small, fill=C_TEXT)
        tag = names[pslot - 1][:6]
        tw = d.textlength(tag, font=f_small)
        d.text((STRIP_ROW_X1 - 10 - tw, y + (STRIP_CELL_H - 17) // 2), tag,
               font=f_small, fill=C_MUTED)
        continue

    if adjust_mode:
        name, val = ADJ[idx]
        is_cur = idx == ADJ_SEL
        d.rectangle([STRIP_ROW_X0, y + STRIP_CELL_H, STRIP_ROW_X1, y + STRIP_CELL_H],
                    fill=rgba(C_RULE_HOT if is_cur else C_RULE, A_LINE))
        d.rectangle([STRIP_ROW_X0, y, STRIP_ROW_X1, y + STRIP_CELL_H - 1],
                    fill=rgba(C_CELL_SEL if is_cur else C_CELL,
                              A_CURRENT if is_cur else A_PANEL))
        d.rectangle([STRIP_ROW_X0, y, STRIP_ROW_X0 + ACCENT_W, y + STRIP_CELL_H - 1],
                    fill=rgba(C_ACCENT if is_cur else C_MUTED, 255 if is_cur else 90))
        # The value is right-aligned and signed, so a row can be read without
        # looking at the slider: this is the precise readout, the slider is the
        # coarse one. 褪色 is one-way (0..9), so it never shows a minus and its
        # neutral reads "0" rather than "+0".
        txt = f"{val:+d}" if val else " 0"
        d.text((STRIP_ROW_X0 + 14, y + (STRIP_CELL_H - 17) // 2), name,
               font=f_small, fill=C_TEXT)
        tw = d.textlength(txt, font=f_small)
        d.text((STRIP_ROW_X1 - 10 - tw, y + (STRIP_CELL_H - 17) // 2), txt,
               font=f_small, fill=(C_ACCENT if val else C_TEXT))
        continue

    if idx >= len(names):
        # Skip the last slot's rule: it lands at y 368, one pixel above 下一页's
        # frame at 369, and the pair reads as a thick bar rather than a divider.
        if row < VIS - 1:
            d.rectangle([STRIP_ROW_X0, y + STRIP_CELL_H, STRIP_ROW_X1, y + STRIP_CELL_H],
                        fill=rgba(C_RULE, A_LINE))
        d.rectangle([STRIP_ROW_X0, y, STRIP_ROW_X1, y + STRIP_CELL_H - 1],
                    fill=rgba((0, 0, 0), 20))
        continue
    is_cur = idx == sel - 1
    # "You were using this one" -- only while the look is off, so a row can
    # never be both current and remembered.
    is_last = sel == 0 and last_look > 0 and idx == last_look - 1
    cell = C_CELL_SEL if is_cur else C_CELL
    # The rule is the only thing that separates rows: at this alpha the fills
    # are indistinguishable from the plate and from each other.
    d.rectangle([STRIP_ROW_X0, y + STRIP_CELL_H, STRIP_ROW_X1, y + STRIP_CELL_H],
                fill=rgba(C_RULE_HOT if is_cur else C_RULE, A_LINE))
    # PIL rectangles are inclusive on both ends, while the C code sizes panels
    # exclusively. Subtract 1 or the 1 px seam disappears and the mock lies.
    d.rectangle([STRIP_ROW_X0, y, STRIP_ROW_X1, y + STRIP_CELL_H - 1],
                fill=rgba(cell, A_CURRENT if is_cur else A_PANEL))
    if is_cur:
        accent = (234, 106, 28, 255)
    elif is_last:
        accent = (234, 106, 28, 90)      # dim: a memory, not a selection
    else:
        accent = (150, 160, 175, 90)
    d.rectangle([STRIP_ROW_X0, y, STRIP_ROW_X0 + ACCENT_W, y + STRIP_CELL_H - 1],
                fill=accent)
    # Text is drawn with a fully opaque colour: the transparency is on the
    # panel behind it only, matching the C code where GEN_Label never gets an
    # alpha of its own.
    d.text((STRIP_ROW_X0 + 14, y + (STRIP_CELL_H - 17) // 2), names[idx],
           font=f_small, fill=C_TEXT)
# Same disabled states as the C code: 上一页 dims on the first page, 下一页 on
# the last. The mock used to hard-code 上一页 as dim, which quietly hid the fact
# that page 4 must dim 下一页 instead.
PAGES = (len(names) + VIS - 1) // VIS
# In preset mode with only one page, the paging keys are not drawn at all.
# A key that can never do anything is worse than no key: pressed, it does
# nothing, and "does nothing" reads as broken. Once there are two or more pages
# they appear and take the normal dim-at-the-ends treatment.
_preset_pages = -(-len(PRESETS) // VIS)
_paging = not (preset_mode and _preset_pages <= 1)
if _paging:
    full_button(BTN_PREV_Y0, BTN_PREV_Y1, "上一项" if adjust_mode else "上一页",
                dim=(page <= 0) and not adjust_mode)
    full_button(BTN_NEXT_Y0, BTN_NEXT_Y1, "下一项" if adjust_mode else "下一页",
                dim=(page + 1 >= PAGES) and not adjust_mode)
# Two global keys in opposite corners: 离开 top right, 原色 top left.
# Each is three concentric layers so the edge reads as rounded.
for (x0, x1, y0, y1, glyph, dim) in ((EXIT_X0, EXIT_X1, EXIT_Y0, EXIT_Y1, "离开", False),
                                     (NATIVE_X0, NATIVE_X1, NATIVE_Y0, NATIVE_Y1, "原色", False)):
    kw, kh = x1 - x0, y1 - y0
    kcx, kcy = x0 + kw // 2, y0 + kh // 2
    # Bare slab: no rim and no halo, per the brief.
    d.rectangle([x0, y0, x1, y1], fill=rgba((26, 30, 37) if dim else C_CELL))
    tw = d.textlength(glyph, font=f_name)
    d.text((kcx - tw / 2, kcy - 10), glyph, font=f_name, fill=C_TEXT)

# Bottom bar hosts the slider (was the hint-text slab in v2.0)
d.rectangle([BAR_X0, BAR_Y0, BAR_X1, BAR_Y1], fill=(10, 13, 18))
d.line([(BAR_X0, BAR_Y0), (BAR_X1, BAR_Y0)], fill=(46, 53, 64))
# 强度 uses 10 discrete segments (the lit count IS the value). 微调 cannot:
# -9..+9 is 19 values, and 19 over 10 segments makes the step uneven (some
# segments would move the value by 1, others by 2). So adjust mode draws a
# CONTINUOUS rail with a tick at the neutral centre, and the fill starts at the
# centre and runs toward the knob -- that way "how far from neutral" and "which
# direction" are both visible at a glance.
if preset_mode:
    # Nothing to slide here. Leaving the strength segments visible would invite
    # the user to drag them and wonder why nothing changes, so the track is an
    # inert groove: present (an empty bar would look broken) but obviously dead.
    d.rectangle([SLIDER_X0, TRACK_Y - 2, SLIDER_X1, TRACK_Y + 2],
                fill=(40, 46, 56))
elif adjust_mode:
    # Unfilled rail needs to be visibly a track, not a shadow: the segment
    # version gets away with C_SEG_OFF because ten blocks read as a scale, but
    # a bare 6 px line at that value disappears into the bar.
    d.rectangle([SLIDER_X0, TRACK_Y - 3, SLIDER_X1, TRACK_Y + 3],
                fill=(58, 66, 78))
    mid = (SLIDER_X0 + SLIDER_X1) // 2
    av = ADJ[ADJ_SEL][1]
    cx0 = SLIDER_X0 + (av - ADJ_MIN) * (SLIDER_X1 - SLIDER_X0) // (ADJ_MAX - ADJ_MIN)
    if av:
        lo, hi = (mid, cx0) if cx0 > mid else (cx0, mid)
        d.rectangle([lo, TRACK_Y - 3, hi, TRACK_Y + 3], fill=C_ACCENT)
    # Neutral tick: taller than the rail so it reads as a reference mark, and
    # always visible even when the value is at an extreme.
    d.rectangle([mid - 1, TRACK_Y - 9, mid + 1, TRACK_Y + 9], fill=C_RULE)
else:
    for i in range(SEGS):
        x0 = SLIDER_X0 + i * (SLIDER_X1 - SLIDER_X0) // SEGS
        x1 = SLIDER_X0 + (i + 1) * (SLIDER_X1 - SLIDER_X0) // SEGS
        d.rounded_rectangle([x0, TRACK_Y - 4, x1 - SEG_GAP, TRACK_Y + 4], 2,
                            fill=C_ACCENT if i < strength else C_SEG_OFF)
if adjust_mode:
    av = ADJ[ADJ_SEL][1]
    cx = SLIDER_X0 + (av - ADJ_MIN) * (SLIDER_X1 - SLIDER_X0) // (ADJ_MAX - ADJ_MIN)
else:
    cx = SLIDER_X0 + (strength - 1) * (SLIDER_X1 - SLIDER_X0) // 9
if not preset_mode:
    # Square knob, same shape family as the segments. Three layers soften the
    # corners the way the C code does (GEN_Panel has no corner radius).
    k = KNOB_SIZE
    d.rounded_rectangle([cx - k // 2 - 4, TRACK_Y - k // 2 - 4,
                         cx + k // 2 + 4, TRACK_Y + k // 2 + 4], 6,
                        fill=(234, 106, 28, 70))
    d.rounded_rectangle([cx - k // 2 - 2, TRACK_Y - k // 2 - 2,
                         cx + k // 2 + 2, TRACK_Y + k // 2 + 2], 4,
                        fill=(234, 106, 28, 150))
    d.rounded_rectangle([cx - k // 2, TRACK_Y - k // 2,
                         cx + k // 2, TRACK_Y + k // 2], 3, fill=C_ACCENT)
# Two keys share the card's slot at 4..148: the page readout and the 微调 / 完成
# toggle. In adjust mode the readout is irrelevant, so it collapses and 完成
# takes the full width -- the exit key gets bigger exactly when you need it.
ADJ_BTN_X0, ADJ_BTN_X1 = 76, PAGE_CARD_X1
if preset_mode:
    # Two halves, nothing else. The page readout lives in the picture area now,
    # so the card can give 返回 and 删除 the full width each -- which matters
    # because 删除 is the one key you must never hit by accident.
    mid = (PAGE_CARD_X0 + PAGE_CARD_X1) // 2
    pcard = [(PAGE_CARD_X0, mid - 2, "返回", C_TEXT),
             (mid + 2, PAGE_CARD_X1, "删除", C_TEXT)]
elif adjust_mode:
    # 完成 takes the whole card now. The look name moved OUT of here: squeezed
    # into a 52 px segment it was unreadable, and it is a title, not a key.
    pcard = [(PAGE_CARD_X0, PAGE_CARD_X1, "完成", C_ACCENT)]
else:
    # Three segments: page | 微调 | 预设. 保存 is NOT in the adjust screen any
    # more -- it sat next to 完成 and the two read as "two ways to finish",
    # which they are not. Saving is a separate destination, so it gets a
    # separate key in the list mode where nothing is mid-edit.
    pcard = [(PAGE_CARD_X0, 48, f"{page + 1}/4", C_TEXT),
             (52, 96, "微调", C_TEXT),
             (100, PAGE_CARD_X1, "预设", C_TEXT)]
for x0, x1, txt, col in pcard:
    # 完成 keeps the SAME frame as every other chrome key -- only its glyph is
    # orange. An orange frame turned it into a glowing bar that out-shouted the
    # slider and looked like an error state.
    d.rectangle([x0 - 1, BAR_Y0 - 1, x1 + 1, 479], fill=rgba(C_RULE, A_LINE))
    d.rectangle([x0, BAR_Y0, x1, 479], fill=rgba(C_CHROME, A_CHROME))
    w = d.textlength(txt, font=f_small)
    d.text((x0 + (x1 - x0 - w) / 2, TRACK_Y - 11), txt, font=f_small, fill=col)
if adjust_mode:
    # Drawn as GRAPHIC bars, not text. GEN_Label exposes exactly one font size,
    # so a glyph could never be made bigger than any other label -- but a minus
    # is just one thin panel and a plus is two, which is completely achievable.
    # That also makes them unmistakably buttons rather than stray punctuation.
    cy = TRACK_Y
    mx = WEAK_LABEL_X + STEP_W // 2
    d.rectangle([mx - 9, cy - 2, mx + 9, cy + 1], fill=C_TEXT)
    px = STRONG_LABEL_X + STEP_W // 2
    d.rectangle([px - 9, cy - 2, px + 9, cy + 1], fill=C_TEXT)
    d.rectangle([px - 2, cy - 9, px + 1, cy + 9], fill=C_TEXT)
elif preset_mode:
    # Nothing. A count here was redundant with the page number and read as
    # clutter next to a dead track -- "3个" tells you nothing you cannot see.
    pass
else:
    d.text((WEAK_LABEL_X, TRACK_Y - 12), "弱", font=f_small, fill=C_TEXT)
# A single information line in the picture area, left-aligned just right of the
# 下一页 / 下一项 key. It is where the eye already is (next to the key you just
# pressed) and it keeps the bottom card free for real keys.
TITLE_X = STRIP_X1 + 16
TITLE_Y = 402
if adjust_mode:
    # "Velvia 编辑中" -- answers "what am I changing?" continuously. It is a
    # title, not a key: putting it in the bottom card made it look pressable
    # and clipped the name.
    cur_name = names[sel - 1] if sel > 0 else "原色"
    d.text((TITLE_X, TITLE_Y), f"{cur_name} 编辑中", font=f_name, fill=C_TEXT)
elif preset_mode:
    # Same slot, page readout. Only shown when there IS more than one page:
    # "1/1" is noise, "1/2" is information. The bottom card no longer carries
    # the page number -- 返回 / 删除 each take half of it instead.
    pages = -(-len(PRESETS) // VIS)
    if pages > 1:
        d.text((TITLE_X, TITLE_Y), f"{page + 1}/{pages}", font=f_name, fill=C_TEXT)

if not adjust_mode and not preset_mode:
    d.text((STRONG_LABEL_X, TRACK_Y - 12), "强", font=f_small, fill=C_TEXT)

out = Path(os.environ.get("VF_OUT",
    str(Path(__file__).resolve().parent.parent / "docs" / "images" / "look-page-3.0-mock.png")))
out.parent.mkdir(parents=True, exist_ok=True)
img.save(out)
print("wrote", out)
