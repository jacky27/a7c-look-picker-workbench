"""The renderer must be able to SHOW a clipped label, not just measure one.

    python sim/check_text_clip.py

Why this file exists (2026-12-06, user report):

    「仿真器和真实 a7c 像素还是显示效果规范完全不同，预览天差地别，
      仿真器里面字体被遮一次也看不到」

The second half is the damning part. 首字被切 shipped SEVEN times, and this
simulator never showed it once -- because it drew the whole string regardless of
the box, at a font three tenths too small. Layout was exact; the one defect we
kept shipping was structurally invisible.

So this is a guard on the guard: it builds scenes with a known-too-narrow box and
asserts the renderer (a) reports it and (b) actually removes pixels. If someone
later "simplifies" the clip mask away, every scene renders perfectly, every
layout test passes, and the preview goes back to lying -- which is precisely the
state this file was written to leave behind.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import render  # noqa: E402

BG = (24, 27, 31)          # render() 返回 RGB —— 比较时不能带 alpha
WHITE = (230, 236, 242, 255)   # scene 里的颜色是 RGBA（C 侧 CColor）


def scene_of(labels):
    """labels: [(text, x, y, w, h)] -> a scene dict the renderer accepts."""
    return {"nodes": [
        {"k": 2, "x": x, "y": y, "w": w, "h": h, "c": list(WHITE), "t": t}
        for (t, x, y, w, h) in labels
    ]}


def ink_pixels(img, box=None):
    """How many pixels differ from the flat background inside `box`.

    ⚠ `box` 必须给。不给就会统计全图，而 render() 现在会画原生底栏黑带
    （y 431..480，纯黑，见 render.native_bar）—— 那是 640*49 ≈ 31000 个
    "非背景"像素，会把 172 px 的真实字形差异淹成噪声底。
    2026-12-06 加上黑带后，这里从 365 跳到 31725，断言虽然还 PASS，
    但已经钝了：任何背景改动都会让"像素减少"这条判据失去分辨力。
    所以测试一律带 box，只数文字所在的那一块。
    """
    px = img.load()
    x0, y0, x1, y1 = box or (0, 0, img.width, img.height)
    n = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            if px[x, y] != BG:
                n += 1
    return n


# 文字所在的统计窗口：所有用例都画在 (40,40)，盒宽最大 120、高 24。
TEXT_BOX = (30, 26, 200, 76)


def main():
    fails = []

    # ── 1. 窄盒必须被报告 ─────────────────────────────────────────────
    #
    # 「标准」 at the real font size measures ~36 px. A 20 px box cannot hold it.
    rep = []
    render.render(scene_of([("标准", 40, 40, 20, 24)]), live=False,
                  base=None, report=rep)
    if not rep:
        fails.append("一个 20 px 的盒装「标准」居然没被报告 —— report 是死的")
    else:
        got = rep[0]
        if got["severity"] != "clip":
            fails.append(f"超宽 16 px 却只判 {got['severity']}（应判 clip）")
        want_align = "center" if 20 < render.LABEL_CENTER_MAX else "left"
        if got["align"] != want_align:
            fails.append(f"对齐档判错：盒宽 20 应走 {want_align}，得到 {got['align']}")
        print(f"窄盒 20 px：报告 clipped_px={got['clipped_px']} "
              f"severity={got['severity']} align={got['align']}")

    # ── 2. 宽盒不报，且像素上确实有字 ───────────────────────────────
    rep2 = []
    wide = render.render(scene_of([("标准", 40, 40, 120, 24)]), live=False,
                         base=None, report=rep2)
    if rep2:
        fails.append(f"120 px 的盒装「标准」被判切字：{rep2[0]}")
    wide_ink = ink_pixels(wide, TEXT_BOX)
    if wide_ink < 30:
        fails.append(f"宽盒里几乎没有像素（{wide_ink}）—— 渲染本身坏了")
    print(f"宽盒 120 px：报告 {len(rep2)} 条，墨迹像素 {wide_ink}")

    # ── 3. 同一段文字，盒子收窄后**可见像素必须减少** ──────────────
    #
    # 这是"能不能看见"的核心断言。「标准」在 18 px 下宽约 36 px，所以盒子
    # 必须窄到 20 才真装不下（用 40 做这个用例是不成立的 —— 40 > 36 装得下，
    # 像素不变才是对的，我第一版就写错在这里）。
    narrow = render.render(scene_of([("标准", 40, 40, 20, 24)]), live=False,
                          base=None, report=[])
    narrow_ink = ink_pixels(narrow, TEXT_BOX)
    print(f"窄盒 20 px：墨迹像素 {narrow_ink}（宽盒 {wide_ink}）")
    if narrow_ink >= wide_ink:
        fails.append(
            f"盒子从 120 收到 20，墨迹像素却没减少（{wide_ink} -> {narrow_ink}）"
            f" —— 裁剪没生效，切字在预览里依然不可见")
    elif narrow_ink == 0:
        fails.append("窄盒里一个像素都没有 —— 裁剪把整行吃掉了，过头了")

    # ── 4. 盒外不得有像素 ───────────────────────────────────────────
    #
    # 盒子右缘 = 40 + 20 = 60。60 之后必须干净，否则就是把字画出了盒子
    # （旧的 getlength/无裁剪行为）。
    px = narrow.load()
    stray = [(x, y) for y in range(36, 66) for x in range(61, 140)
             if px[x, y] != BG]
    if stray:
        fails.append(f"盒子右缘外仍有 {len(stray)} 个墨迹像素，例如 {stray[:3]}")
    else:
        print("盒外右侧干净：没有笔画越界")

    # ── 5. 字号是常量，不随盒高缩放 ─────────────────────────────────
    #
    # 第一版按盒高推字号，于是角键（h=26）比行文字（h=24）大一号 ——
    # 真机是统一字号。这条守着"别再按 h 反算"。
    if not (render.label_font_size(24) == render.label_font_size(26)
            == render.label_font_size(22)):
        fails.append(
            "label_font_size 随盒高变了："
            f"22->{render.label_font_size(22)} "
            f"24->{render.label_font_size(24)} "
            f"26->{render.label_font_size(26)}（真机是统一字号）")
    else:
        print(f"统一字号：h 22/24/26 都是 {render.label_font_size(24)} px")

    # ── 6. changeClipSize 必须真的影响画面（探针判读的前提）─────────
    #
    # 这是本文件最要紧的一条，因为它是**探针能不能读到东西**的前提。
    #
    # C 侧 sx_change_clip() 早就把实参记进了 node_t.clip_w/clip_h，但
    # 序列化 JSON 时从来没输出过 —— 于是探针第 5 行调 changeClipSize(盒宽+16)
    # 之后，仿真器画面**一个像素都不变**。用户说的"字体被切一次也看不到"，
    # 一半是这个原因：不是没切，是工具对裁剪这件事完全无感。
    #
    # 断言写法：同一个窄盒、同一段文字，唯一差别是 cw。
    #   cw = 0（未调用，裁剪区=盒子）-> 有像素被切掉
    #   cw = 盒宽+16      -> 文字完整，墨迹像素显著增加
    base_node = ("标准", 40, 40, 20, 24)
    no_clip = render.render(scene_of([base_node]), live=False, base=None, report=[])
    wide_clip_node = base_node + (36.0, 24.0)
    with_clip = render.render(
        {"nodes": [{"k": 2, "x": 40, "y": 40, "w": 20, "h": 24,
                    "c": list(WHITE), "t": "标准", "cw": 36.0, "ch": 24.0}]},
        live=False, base=None, report=[])
    a, b = ink_pixels(no_clip, TEXT_BOX), ink_pixels(with_clip, TEXT_BOX)
    print(f"changeClipSize 生效性：cw=0 墨迹 {a} px -> cw=36 墨迹 {b} px")
    if b <= a:
        fails.append(
            f"把裁剪区从盒子(20)加宽到 36，画面没变（{a} -> {b} 像素）"
            f" —— changeClipSize 在仿真器里仍然不可见，探针白跑")
    else:
        # 完整字的像素应当接近"盒子给足"的水平
        ref = ink_pixels(render.render(scene_of([("标准", 40, 40, 60, 24)]),
                                       live=False, base=None, report=[]),
                         TEXT_BOX)
        if b < ref * 0.95:
            fails.append(
                f"加宽裁剪区后墨迹 {b} px，仍明显少于盒子给足时的 {ref} px"
                f" —— 裁剪区没按 cw 算")
        else:
            print(f"  完整字参考值 {ref} px：加宽后已达标")

    # ── 7. 原生底栏黑带：展开态必须有，收起/关闭态必须没有 ───────────
    #
    # 用户 2026-12-06：「你可以模拟原生底部框黑色的在底部」。
    #
    # 真机机制（docs/27 §〇）：展开态的层是 setActive(1) + setClear(1)，
    # 整层清成不透明黑；底栏 431..480 浮层什么都没画，露出来的就是清屏黑。
    # 仿真器原来把浮层直接叠在照片上，于是同一个 30% 黑面板：真机叠在黑底上
    # （发实），仿真器叠在照片上（发亮）—— 这是"预览天差地别"的一大来源。
    #
    # 但**收起态必须没有这条黑带**：那时层被停用（setActive(0)），原生 OSD
    # （光圈/快门/ISO）全部回来。无脑画会把真机没有的黑条盖在那个我们最想
    # 让用户看见的信息栏上 —— 第一版就是这么错的，门禁现在守着。
    if render.NATIVE_BAR_Y0 is None:
        print("原生底栏黑带：已关闭（NATIVE_BAR_Y0=None），跳过")
    else:
        def bar_solid(scene):
            img = render.render(scene, live=True, base=None, report=[])
            p = img.load()
            y0, y1 = render.NATIVE_BAR_Y0, render.NATIVE_BAR_Y1
            body = all(p[x, y] == (0, 0, 0)
                       for y in range(max(0, y0 + 2), min(img.height, y1 - 2))
                       for x in range(4, img.width - 4, 13))
            # 上沿之上 8 px 必须还有画面（黑带不能蔓延到滑块/列表栏地盘）
            above = [p[x, max(0, y0 - 8)] for x in range(20, img.width - 20, 17)]
            return body, all(v == (0, 0, 0) for v in above), img

        open_sc = {"menu": {"visible": 1, "collapsed": 0}, "nodes": []}
        body, leak, bar = bar_solid(open_sc)
        if not body:
            fails.append(f"展开态底栏 {render.NATIVE_BAR_Y0}..{render.NATIVE_BAR_Y1} "
                         f"不是纯黑 —— 黑带没画出来")
        if leak:
            fails.append(f"黑带蔓延到 y={render.NATIVE_BAR_Y0 - 8} 以上 —— "
                         f"把列表栏/滑块的地盘也盖了")

        for name, menu in (("收起态", {"visible": 1, "collapsed": 1}),
                           ("关闭态", {"visible": 0, "collapsed": 0})):
            body2, _leak2, img2 = bar_solid({"menu": menu, "nodes": []})
            if body2:
                fails.append(
                    f"{name}不该有黑带（层已停用，原生 OSD 应回来），"
                    f"但底栏仍被涂黑 —— 会盖住光圈/快门/ISO 信息栏")
        print(f"原生底栏黑带：展开态 {render.NATIVE_BAR_Y0}..{render.NATIVE_BAR_Y1} "
              f"纯黑 OK、上沿以上仍有画面 OK；收起态/关闭态均不画 OK")

    for f in fails:
        print("[FAIL]", f)
    print("\nTEXT-CLIP", "PASS" if not fails else "FAIL")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
