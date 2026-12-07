"""Look grading for the host simulator.

The camera changes the picture in the kernel (`zvc_fl4.ko` writes LUT curves over
the live view). The simulator cannot run that module, so it approximates the
same 18 looks with plain per-channel curves + saturation. This is a *stand-in
for the成像层*, not a copy of it: the numbers below are chosen so the family
reads the way the names suggest (ClassicNeg crushes and cools, Velvia blows up
the greens, Provia stays neutral...), not measured off the camera.

slot 0      = look off, frame untouched
slot 1..18  = the same slot numbers the overlay pushes into 0x7E5D
strength    = 1..10, blended continuously towards the graded frame
"""
from PIL import Image, ImageEnhance

# per slot: (brightness, contrast, saturation, r_gain, g_gain, b_gain, lift)
PROFILES = {
    0:  None,                                        # look off
    1:  (1.00, 1.03, 1.02, 1.01, 1.00, 1.00, 0),     # ST 标准
    2:  (1.04, 0.98, 1.00, 1.04, 1.00, 0.98, 4),     # PT 人像
    3:  (1.00, 0.97, 0.94, 1.00, 1.00, 1.01, 0),     # NT 中性
    4:  (1.02, 1.06, 1.05, 1.03, 1.01, 0.96, 0),     # FL 胶片
    5:  (1.01, 1.08, 0.96, 1.02, 1.00, 1.00, 0),     # FL2
    6:  (1.00, 1.10, 0.92, 1.01, 1.00, 1.02, 0),     # FL3
    7:  (1.07, 1.00, 1.06, 1.05, 1.02, 0.96, 6),     # IN 即刻
    8:  (1.16, 0.92, 0.94, 1.02, 1.01, 1.02, 16),    # SH 高调
    9:  (1.00, 1.10, 0.78, 0.97, 1.00, 1.06, 2),     # ClassicChrome
    10: (0.96, 1.18, 0.72, 0.96, 1.01, 1.07, -6),    # ClassicNeg
    11: (0.98, 1.08, 0.84, 1.02, 1.00, 0.97, -2),    # NostalgicNeg
    12: (1.03, 1.02, 1.00, 1.03, 1.01, 0.99, 5),     # Astia
    13: (1.02, 1.22, 1.62, 1.03, 1.05, 0.94, 0),     # Velvia
    14: (1.01, 1.05, 1.04, 1.02, 1.01, 0.99, 2),     # ProNegHi
    15: (0.99, 1.04, 0.90, 0.99, 1.00, 1.02, 4),     # ProNegStd
    16: (1.01, 1.03, 1.06, 1.01, 1.00, 0.99, 2),     # Provia
    17: (1.02, 1.07, 1.10, 1.01, 1.02, 0.97, 3),     # GR_Positive
    18: (0.94, 1.20, 0.78, 0.97, 1.01, 1.06, -7),    # GR_Negative
}


def _channel_lut(gain, lift, contrast):
    """Simple S-curve + gain + shadow lift, baked into a 256-entry LUT."""
    out = []
    for v in range(256):
        x = v / 255.0
        x = x * gain
        # pivoted contrast around mid grey
        x = (x - 0.5) * contrast + 0.5
        # shadow lift: raises the toe without touching the shoulder
        if lift:
            x += lift / 255.0 * (1.0 - x) ** 2
        out.append(max(0, min(255, int(round(x * 255)))))
    return out


STRENGTH_FLOOR = 0.25      # see strength_blend()


def strength_blend(strength):
    """Map the on-camera 1..10 to a blend factor.

    1 must NOT be 0: "弱" on the body means "the look is barely there", not
    "the look is off" -- turning a look off is what 原 / slot 0 is for. Mapping
    1 -> 0 made the bottom half of the slider look completely dead, which is
    the single most common "the slider does nothing" report.

    So: 1 -> 25 %, 10 -> 100 %, linear in between.
    """
    s = max(1, min(10, int(strength)))
    return STRENGTH_FLOOR + (1.0 - STRENGTH_FLOOR) * (s - 1) / 9.0


def _tone_lut(contrast, highlight, shadow, fade):
    """One 256-entry curve for the four tonal fields, applied to all channels.

    These are the same five fields the overlay packs into bits 0..23 of the
    kernel word (see look_ui.c apply_now), so the *ranges* are the kernel's:
    contrast/saturation/highlight/shadow are -9..+9 with 0 neutral, fade is
    0..9 with 0 neutral. The strengths per unit are the simulator's own guess --
    the real curve lives in zvc_fl4.ko and is not observable here.

    Each field is weighted so it does most of its work where its name says:
    shadow on the toe, highlight on the shoulder, contrast around mid grey,
    fade across the whole range (raised black point + flattened slope).
    """
    out = []
    c = 1.0 + contrast * 0.040
    for v in range(256):
        x = v / 255.0
        if contrast:
            x = (x - 0.5) * c + 0.5
        if shadow:
            w = max(0.0, 1.0 - 2.0 * x)          # full at black, zero at mid
            x += shadow * 0.013 * w
        if highlight:
            w = max(0.0, 2.0 * x - 1.0)          # zero at mid, full at white
            x += highlight * 0.013 * w
        if fade:
            f = fade / 9.0
            # Lift the black point and pull the slope towards flat. A fade with
            # no black lift just reads as "washed out", which is the wrong look.
            x = x * (1.0 - 0.38 * f) + 0.24 * f
        out.append(max(0, min(255, int(round(x * 255)))))
    return out


def adjust(img, adj):
    """Apply the five imaging fields on top of a graded frame.

    `adj` is [contrast, saturation, highlight, shadow, fade]. All zero returns
    the image untouched -- not a copy passed through a no-op curve, since
    check_slider asserts slot 0 / neutral settings change nothing.

    Order matters: grade() runs first (that is the look), then these offsets,
    because the kernel receives one packed word carrying both and applies the
    look's curves before the per-field offsets.
    """
    if not adj or not any(adj):
        return img
    contrast, sat, hi, sh, fade = (list(adj) + [0] * 5)[:5]
    # 阴影取反，镜像 look_ui.c 打包处那一次取反（v3.49）。
    #
    # 这里拿到的 adj 是**UI 值**，而 _tone_lut 的 shadow 参数是**内核语义**
    # （正值提亮暗部）。真机上 UI 值会先被取反再交给内核，所以仿真器必须在
    # 同一处做同样的翻转，否则仿真器显示的效果与真机正好相反 —— 那就失去
    # 了验证价值，而且会误导下一个改这块的人。
    sh = -sh
    out = img.convert("RGB")
    if sat:
        out = ImageEnhance.Color(out).enhance(max(0.0, 1.0 + sat * 0.055))
    if contrast or hi or sh or fade:
        lut = _tone_lut(contrast, hi, sh, fade)
        out = out.point(lut * 3)         # RGB: the same curve on all three
    return out


def grade(img, slot, strength=10, adj=None):
    """Apply look `slot` at `strength` (1..10), then the imaging fields."""
    prof = PROFILES.get(slot)
    if not prof:
        return adjust(img.convert("RGB"), adj)
    bright, contrast, sat, rg, gg, bg, lift = prof

    out = img.convert("RGB")
    if bright != 1.0:
        out = ImageEnhance.Brightness(out).enhance(bright)
    if sat != 1.0:
        out = ImageEnhance.Color(out).enhance(sat)

    r_lut = _channel_lut(rg, lift, contrast)
    g_lut = _channel_lut(gg, lift, contrast)
    b_lut = _channel_lut(bg, lift, contrast)
    r, g, b = out.split()
    out = Image.merge("RGB", (r.point(r_lut), g.point(g_lut), b.point(b_lut)))

    # The fields sit outside the strength blend on purpose: strength is how
    # much of the *look* to mix in, the fields are separate numbers the kernel
    # reads from their own bits. Blending them would make 微调 at strength 1
    # look broken, which is the exact class of bug this file keeps warning about.
    out = adjust(out, adj)

    k = strength_blend(strength)
    if k < 1.0:
        out = Image.blend(img.convert("RGB"), out, k)
    return out


def describe(slot):
    names = {
        0: "look off（原厂成像）", 1: "ST 标准", 2: "PT 人像", 3: "NT 中性", 4: "FL 胶片",
        5: "FL2", 6: "FL3", 7: "IN 即刻", 8: "SH 高调", 9: "ClassicChrome",
        10: "ClassicNeg", 11: "NostalgicNeg", 12: "Astia", 13: "Velvia",
        14: "ProNegHi", 15: "ProNegStd", 16: "Provia", 17: "GR_Positive",
        18: "GR_Negative",
    }
    return names.get(slot, f"slot {slot}")


# ---------------------------------------------------------------------------
# User presets: a LUT plus a parameter set, applied on the host.
#
# This is a separate entry point rather than another argument to grade()
# because it is a different thing: grade() stands in for the camera kernel's
# look curve, while a preset is the user's own colour work. Keeping them apart
# means the existing checks (check_grade.py asserts grade()'s behaviour) stay
# meaningful, and a preset bug cannot look like a kernel-emulation bug.
#
# Order: LUT first, then the fields. That is what Resolve and Lightroom do --
# the LUT is the creative transform, the sliders adjust its result. Doing it
# the other way round would make a slider feel different depending on whether
# a LUT happened to be loaded.
# ---------------------------------------------------------------------------

def apply_preset(img, params=None, lut=None):
    """Apply a user preset. `lut` is a CubeLUT or None; `params` a dict."""
    import preset as preset_mod

    out = img.convert("RGB")
    if lut is not None:
        out = lut.apply(out)

    p = preset_mod._clean(params)
    if preset_mod.identity(p):
        return out

    # The five fields, applied in the same order and with the same maths as
    # adjust() above, so a preset set to contrast +3 renders identically to
    # 微调 contrast +3 with no look loaded. That equivalence is worth keeping:
    # it means the panel and the overlay can be trusted to show the same thing.
    if p["saturation"]:
        out = ImageEnhance.Color(out).enhance(max(0.0, 1.0 + p["saturation"] * 0.055))

    if p["contrast"] or p["highlight"] or p["shadow"] or p["fade"]:
        # Same four-field curve grade.py's adjust() uses, so a preset set to
        # contrast +3 looks identical to 微调 contrast +3 with no look loaded.
        lut_t = _tone_lut(p["contrast"], p["highlight"], -p["shadow"], p["fade"])
        out = out.point(lut_t * 3)

    # `strength` is carried in the preset because the camera takes it, but it
    # has no effect here: on the body it is the mix factor between the original
    # frame and the look's curves, and this function is already working on a
    # frame the look has been applied to. Rendering it again would fold the
    # mix into the preset, and then the preset could not be re-applied at a
    # different strength.
    return out


