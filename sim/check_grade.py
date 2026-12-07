"""Regression for the 成像层 stand-in (sim/grade.py).

The overlay tests in scenarios.py cover the UI and the state machine; this file
covers the other half of "像真机一样": does picking a look actually change the
picture, and does the strength slider move it continuously?

Not covered: whether these numbers match the camera's LUT curves. They do not --
see sim/NAME in README. This only guards against the stand-in silently
degenerating (all looks identical, strength doing nothing, black output).
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from PIL import Image, ImageChops, ImageStat   # noqa: E402

import grade as g                              # noqa: E402
import render                                  # noqa: E402

SLOTS = range(1, 19)


def mean_abs_diff(a, b):
    d = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
    return sum(ImageStat.Stat(d).mean) / 3.0


def saturation(img):
    """Mean chroma proxy: max(r,g,b) - min(r,g,b) per pixel, averaged."""
    r, g, b = img.convert("RGB").split()
    mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mn = ImageChops.darker(ImageChops.darker(r, g), b)
    return ImageStat.Stat(ImageChops.difference(mx, mn)).mean[0]


def main():
    base = render.live_view()
    fails = 0

    def check(label, ok, detail=""):
        nonlocal fails
        print(f"[{'OK   ' if ok else 'FAIL '}] {label}" + (f"  -> {detail}" if detail and not ok else ""))
        if not ok:
            fails += 1

    # the base plate must be a usable photograph, not a black or flat frame
    st = ImageStat.Stat(base)
    check("底图有正常曝光与色彩", all(20 < m < 200 for m in st.mean) and saturation(base) > 8,
          f"mean={[round(m) for m in st.mean]} chroma={saturation(base):.1f}")

    # The overlay's list column and bottom bar are ~30% opaque black. A
    # saturated base image underneath shows through and reads as coloured
    # rectangles *behind the menu* -- it looks like the overlay failed to
    # repaint. This happened twice (a blue cloth in the lower left, then again
    # when it was moved lower right), so it is asserted now.
    def cool_patch(box, label):
        r, gg, b = base.crop(box).split()
        from PIL import ImageChops as _IC
        excess = _IC.subtract(b, r).getextrema()[1]
        check(f"{label} 无强冷色（蓝-红 {excess}）", excess < 45, f"excess={excess}")

    W0, H0 = base.size
    cool_patch((0, int(H0 * 0.55), int(W0 * 0.31), H0), "左栏（列表列）")
    cool_patch((0, int(H0 * 0.90), W0, H0), "底栏")

    # every look must visibly change the picture, and none may go black
    diffs, sats = {}, {}
    for slot in SLOTS:
        out = g.grade(base, slot, 10)
        diffs[slot] = mean_abs_diff(base, out)
        sats[slot] = saturation(out)
        st = ImageStat.Stat(out)
        if not all(5 < m < 250 for m in st.mean):
            check(f"slot {slot} 输出曝光正常", False, [round(m) for m in st.mean])
    # Provia / ProNegStd are the neutral references in the real family; they are
    # allowed to be the subtlest, but must still be distinguishable (>=0.8).
    weak = [s for s, d in diffs.items() if d < 0.8]
    check(f"18 档都改变了画面（最小 Δ={min(diffs.values()):.1f}）",
          not weak, f"too subtle: {weak}")
    flat = [s for s, d in diffs.items() if d < 1.5 and s not in (15, 16)]
    check("除两档中性基准外，其余档位差异明显", not flat, f"too subtle: {flat}")

    # the family has to be spread out, not 18 near-identical grades
    lo, hi = min(sats.values()), max(sats.values())
    check(f"饱和度跨度足够（{lo:.0f} … {hi:.0f}）", hi - lo > 15, "family too flat")

    # named expectations: these three are what the client looks at
    check("Velvia 比原图更艳", sats[13] > saturation(base) * 1.25,
          f"{sats[13]:.1f} vs {saturation(base):.1f}")
    for slot, name in ((10, "ClassicNeg"), (9, "ClassicChrome"), (18, "GR_Negative")):
        check(f"{name} 比原图更淡", sats[slot] < saturation(base) * 0.92,
              f"{sats[slot]:.1f} vs {saturation(base):.1f}")
    check("SH 高调更亮", ImageStat.Stat(g.grade(base, 8, 10)).mean[0]
          > st.mean[0], "")

    # strength must be monotonic: 1 % -> 100 % walks towards the graded frame
    full = g.grade(base, 13, 10)
    prev = 0.0
    mono = True
    for s in range(1, 11):
        d = mean_abs_diff(base, g.grade(base, 13, s))
        if d < prev - 0.05:
            mono = False
            break
        prev = d
    check("强度 1→10 单调逼近目标", mono, "strength blend is not monotonic")
    # 1 is "barely there", NOT "off" (off is slot 0 / 原). It must already be
    # visible, otherwise the lower half of the slider reads as dead -- that was
    # the actual "slider does nothing" report.
    d1 = mean_abs_diff(base, g.grade(base, 13, 1))
    check(f"强度 1 已经有可见效果（Δ={d1:.2f}）", d1 > 2.0, "too weak to notice")
    check("强度 1 明显弱于强度 10",
          d1 < mean_abs_diff(base, full) * 0.55,
          f"{d1:.2f} vs {mean_abs_diff(base, full):.2f}")
    check("强度 10 等于满档", mean_abs_diff(full, g.grade(base, 13, 10)) == 0)
    check("混合比例按 1→25% 映射", abs(g.strength_blend(1) - 0.25) < 1e-9
          and abs(g.strength_blend(10) - 1.0) < 1e-9)

    # slot 0 is the bypass: must be byte-identical to the untouched frame
    check("slot 0 = look off，画面零改动", mean_abs_diff(base, g.grade(base, 0, 10)) == 0)

    print(f"\n{'PASS' if not fails else f'{fails} FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
