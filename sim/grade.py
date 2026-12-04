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


def grade(img, slot, strength=10):
    """Apply look `slot` at `strength` (1..10). Returns a new RGB image."""
    prof = PROFILES.get(slot)
    if not prof:
        return img.convert("RGB")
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
