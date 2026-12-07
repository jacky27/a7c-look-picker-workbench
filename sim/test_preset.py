"""Checks for the preset system (sim/preset.py + grade.apply_preset).

The thing worth guarding here is the *camera contract*: the field ranges and the
packed word must match what look_ui.c actually sends, because a preset that
looks right on the host but packs to a word the kernel would reject is worse
than no preset at all.

Run: python3 sim/test_preset.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import preset          # noqa: E402
import grade           # noqa: E402
from PIL import Image  # noqa: E402

FAIL = []


def check(name, cond, detail=""):
    if cond:
        print(f"[OK   ] {name}")
    else:
        print(f"[FAIL ] {name}" + (f"  -> {detail}" if detail else ""))
        FAIL.append(name)


def main():
    # ---- the packed word must equal the one in look_ui.c -------------------
    # NEUTRAL_WORD in look_ui.c: 9 | 9<<5 | 9<<10 | 9<<15 | 0<<20 | 10<<24
    expect = 9 | (9 << 5) | (9 << 10) | (9 << 15) | (0 << 20) | (10 << 24)
    got = preset.kernel_word({})
    check("中性参数打包 == 源码 NEUTRAL_WORD", got == expect, f"{got:#x} != {expect:#x}")

    # A field at its max must land in its own slot and nowhere else.
    w = preset.kernel_word({"contrast": 9})
    check("对比度 +9 落在 bit 0..4（值 18）", (w & 0x1F) == 18, f"{(w & 0x1F)}")
    w = preset.kernel_word({"saturation": -9})
    check("饱和度 -9 落在 bit 5..9（值 0）", ((w >> 5) & 0x1F) == 0, f"{((w >> 5) & 0x1F)}")
    w = preset.kernel_word({"fade": 9})
    check("褪色 9 落在 bit 20..23", ((w >> 20) & 0x0F) == 9, f"{((w >> 20) & 0x0F)}")
    w = preset.kernel_word({"strength": 10})
    check("强度 10 落在 bit 24..27", ((w >> 24) & 0x0F) == 10, f"{((w >> 24) & 0x0F)}")

    # ---- ranges -----------------------------------------------------------
    check("ADJ 范围是 -9..9", (preset.FIELD_SPEC["contrast"]["min"],
                              preset.FIELD_SPEC["contrast"]["max"]) == (-9, 9))
    check("褪色范围是 0..9", (preset.FIELD_SPEC["fade"]["min"],
                            preset.FIELD_SPEC["fade"]["max"]) == (0, 9))
    check("强度范围是 1..10", (preset.FIELD_SPEC["strength"]["min"],
                            preset.FIELD_SPEC["strength"]["max"]) == (1, 10))
    check("褪色不接受负值", preset._clean({"fade": -5})["fade"] == 0)

    # ---- camera readiness -------------------------------------------------
    values, dropped = preset.to_camera_params({"contrast": 3, "fade": 2})
    check("只动相机字段 -> 无丢弃", dropped == [], str(dropped))
    check("只动相机字段 -> camera_ready", preset.camera_ready({"contrast": 3}))
    # A preset file written before the host fields were removed still names them.
    _v, dropped = preset.to_camera_params({"contrast": 3, "temperature": 50})
    check("旧预设带色温 -> 标为需烘 LUT", dropped == ["temperature"], str(dropped))
    check("旧预设带色温 -> camera_ready 为假", not preset.camera_ready({"temperature": 50}))
    check("面板只暴露 6 个字段", len(preset.FIELDS) == 6, str(len(preset.FIELDS)))
    check("字段名与相机一致", [f[0] for f in preset.FIELDS] ==
          ["contrast", "saturation", "highlight", "shadow", "fade", "strength"])

    # ---- clamping and junk ------------------------------------------------
    check("越界截断", preset._clean({"contrast": 99})["contrast"] == 9)
    check("非法值回落默认", preset._clean({"contrast": "abc"})["contrast"] == 0)
    check("缺失字段补默认", preset._clean({})["strength"] == 10)
    check("identity 认默认", preset.identity({}))
    check("identity 不认已改", not preset.identity({"fade": 3}))

    # ---- rendering --------------------------------------------------------
    img = Image.new("RGB", (40, 40), (180, 120, 100))
    same = grade.apply_preset(img, {})
    check("中性参数不改画面", same.getpixel((20, 20)) == (180, 120, 100))

    darker = grade.apply_preset(img, {"contrast": 5})
    check("对比度 +5 改变了暗部", darker.getpixel((20, 20))[2] < 100,
          str(darker.getpixel((20, 20))))

    sat = grade.apply_preset(img, {"saturation": 6})
    px = sat.getpixel((20, 20))
    check("饱和 +6 拉开通道差", abs(px[0] - px[2]) > abs(180 - 100), str(px))

    faded = grade.apply_preset(img, {"fade": 5})
    check("褪色抬升黑位", faded.getpixel((20, 20))[2] > 100, str(faded.getpixel((20, 20))))

    # strength must NOT change the render here -- see the note in apply_preset
    a = grade.apply_preset(img, {"strength": 1})
    b = grade.apply_preset(img, {"strength": 10})
    check("强度不影响主机渲染（相机才用）", a.getpixel((20, 20)) == b.getpixel((20, 20)))

    # ---- save / load / list / delete --------------------------------------
    name = "__selfcheck_preset__"
    preset.save(name, {"contrast": 4, "fade": 2}, note="selfcheck")
    loaded = preset.load(name)
    check("保存后能读回", loaded is not None and loaded["params"]["contrast"] == 4)
    check("读回的值被清洗过", set(loaded["params"]) == set(preset.DEFAULTS))
    check("出现在列表里", any(p.get("stem") == preset.slug(name) for p in preset.listing()))
    check("能删除", preset.delete(name))
    check("删除后不在列表", not any(p.get("stem") == preset.slug(name)
                                  for p in preset.listing()))

    print()
    if FAIL:
        print(f"FAIL ({len(FAIL)}): " + ", ".join(FAIL))
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
