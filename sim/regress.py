"""端到端回归：只用 simlib（不依赖浏览器/playwright）。

覆盖用户实际会走的路径，以及几条"任何时候都必须成立"的不变量。
跑法：python sim/regress.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import simlib

FAIL = []
def chk(cond, msg):
    if not cond:
        FAIL.append(msg)
    return cond

ROWY = [83, 136, 189, 242, 295]
def rowy(i, rows=5):
    # 行块从 block_y(1) 起等分；用场景里的实际坐标更稳，这里只在 5 行时用
    return ROWY[i]

def rules(sc):
    return sorted(round(n["y"]) for n in sc["nodes"]
                  if n["k"] == 1 and n["h"] <= 1.5 and n["w"] > 100
                  and 55 <= n["y"] <= 435)

def labels(sc, x_max=160):
    return [(round(n["y"]), n["t"]) for n in sc["nodes"]
            if n["t"] and n["x"] < x_max and 55 < n["y"] < 440]

def texts(sc):
    return [n["t"] for n in sc["nodes"] if n["t"]]

def st(s):
    sc = s.scene(); m = sc["menu"]
    return dict(visible=m["visible"], collapsed=m["collapsed"], mode=m["mode"],
                group=m["group"], sel=m["sel"], slot=sc["slot"],
                ab=m["ab_orig"], page=m["page"], rows=m["rows"], ui_rows=m["ui_rows"],
                strength=m["strength"], field=m["field"])

def hold_row(s, y, ms=850):
    s.touch(5, 76, y); s.run(ms); s.touch(6, 76, y); s.run(80)

def goto_settings(s, taps=6):
    for _ in range(taps):
        s.tap(76, 30); s.run(60)

def to_choose(s):
    # 拖动的位移必须够一档：编辑模式 segs=18，每档 ≈ 412/18 ≈ 23 px。
    # 原来一轮只拖 20 px，首轮不产生变化 -> 不落盘 -> 攒不满 3 个槽。
    # 多跑几轮并放大位移，避免依赖"刚好够"的巧合。
    for i in range(7):
        s.tap(76, 83); s.run(80)
        s.tap(76, 400); s.run(160)
        s.drag(300, 423, 300 + 60 + i * 25, steps=5); s.run(140)
        s.tap(76, 404); s.run(340)
        if s.scene()["menu"]["mode"] == 2:
            return True
    return False

# 原色键的坐标**从场景里读**，不写死（v3.110）。
#
# 原来这段写死三处：tap(196, 46)、abs(x-168)<3、以及 160<x<230 的范围。
# 左栏从 152 加宽到 202 之后，原色键从 168..224 变成 218..274 ——
# 于是 tap(196,46) 点在键外、按钮 x 也对不上 168，E 段直接全红。
#
# 那次不是产品坏了，是**测试基线漂移**。但如果当时改的是数字而不是读取，
# 下次再调左栏宽就会再红一次。所以改成查场景：先找文字为「原色/滤镜」
# 的 label，用它所在按钮的几何去点，宽度变化完全不影响。
def find_btn(s):
    """返回 (文字, 底板x, 底板y, 中心x, 中心y)。

    v3.111：展开态两个角落键**没有底框**了（用户要求"完全不要底框，保留字体"），
    所以中心直接取文字盒的中心 —— 热区本来就以字体居中，两者重合。
    底板字段（bx/by）在没有框时返回 None，btn_state 会据此返回底色 None。

    这正是"测试跟着实现走"的好处：如果热区哪天不再以字居中，
    这里点字中心就会点偏，E 段立刻红，不会静默通过。
    """
    sc = s.scene()
    lab = next((n for n in sc["nodes"]
                if n["t"] in ("原色", "滤镜") and n["y"] < 80), None)
    if not lab:
        return None, None, None, None, None
    return (lab["t"], None, None,
            lab["x"] + lab["w"] / 2, lab["y"] + lab["h"] / 2)

def btn_state(s):
    """(文字, 底色)。底色：展开态已无底框 -> None；收起态取底板的颜色。"""
    t0, bx, by, cx, cy = find_btn(s)
    sc = s.scene()
    pad = next((n for n in sc["nodes"]
                if n["k"] == 1 and n["y"] < 80 and abs(n["y"] - 22) < 6
                and n["w"] >= 40), None)
    return t0, (pad["c"] if pad else None)

def tap_native(s):
    """点原色/滤镜按钮的**实际中心**（= 文字盒中心 = 热区中心）。"""
    t0, bx, by, cx, cy = find_btn(s)
    if cx is None:
        raise RuntimeError(f"找不到原色/滤镜按钮（文字={t0}）")
    s.tap(int(cx), int(cy)); s.run(200)
# v3.117：8 -> 7。
#
# 原来数到 8 条，其中一条是**底卡底线**（画在 y=430，左栏与底栏的衔接缝）——
# 用户要求删掉它（"表单栏最下方的一根"），所以少一条。
# 保留的 7 条 = 6 条行分隔线 + 1 条「更多/编辑」块底线（y=377，它下面还有
# 底卡那一格，是有意义的分隔，不能一起删）。
#
# 这条不变量的价值在于"四种模式线数一致"（防止某个分支漏画），
# 数字随需求变，但四者必须相等 —— 所以下面三处各自独立断言。
N_RULES = 7
print(f"=== A 不变量：四种模式左栏都有 {N_RULES} 条分隔线 ===")
s = simlib.Sim(); s.reset(); s.open_overlay()
if chk(len(rules(s.scene())) == N_RULES,
       f"列表模式分隔线 {len(rules(s.scene()))} 条，应为 {N_RULES}"):
    print("   列表 OK")
s.tap(76, 83); s.run(90)
s.tap(76, 400); s.run(180)
if chk(st(s)["mode"] == 1, "进编辑失败"):
    if chk(len(rules(s.scene())) == N_RULES,
           f"编辑模式分隔线 {len(rules(s.scene()))} 条"):
        print("   编辑 OK")
    # v3.99：编辑模式底部**不再有**常驻的「下一项」——
    # 用户要求它和「更多」用同一条规则（内容超屏才出现），而 5 个字段正好一屏。
    # 同时必须确认"换字段"仍有点行的入口。
    nxt = [n for n in s.scene()["nodes"] if n["t"] in ("下一项", "更多...")]
    if chk(not nxt, f"编辑模式底部不该有常驻按钮，却发现：{[n['t'] for n in nxt]}"):
        s.tap(76, 136); s.run(150)          # 点第 2 行（饱和度）
        if chk(s.scene()["menu"]["field"] == 1, "点行换不了字段（连点行入口也没了）"):
            print("   编辑模式无底键、点行可换字段 OK")

s = simlib.Sim(); s.reset(); s.open_overlay()
goto_settings(s)
if chk(st(s)["group"] == 6, "没切到设置组"):
    chk(len(rules(s.scene())) == N_RULES, f"设置组分隔线 {len(rules(s.scene()))} 条")
    lay = [t for _, t in labels(s.scene())]
    # v3.124：文案从「退出浮窗」改成「浮窗关机」（用户要求）。
    # 断言的**语义**没变：设置组必须有一行"关闭整个浮层"的动作行。
    # 只改字面量，因为文案是需求的一部分、本来就是会变的。
    if chk("浮窗关机" in lay, "设置组缺「浮窗关机」行（关闭浮层那个动作）"):
        print("   设置组 OK（含浮窗关机）")

print("=== B 设置组缩小行数后，第 2 页仍可访问 ===")
s = simlib.Sim(); s.reset(); s.open_overlay()
goto_settings(s)
for _ in range(4):
    s.tap(76, 127); s.run(130)          # 点「预设行数」
    if st(s)["ui_rows"] == 5:
        break
if chk(st(s)["ui_rows"] == 5, f"没能把行数调到 5（实际 {st(s)['ui_rows']}）"):
    more = [n for n in s.scene()["nodes"] if n["t"] and n["t"].startswith("更多")]
    if chk(bool(more), "行数=5 时「更多」不出现（第 2 页不可达）"):
        y = int(more[0]["y"] + more[0]["h"] / 2)
        s.tap(76, y); s.run(160)
        lay = [t for _, t in labels(s.scene())]
        if chk(st(s)["page"] == 1, f"点更多没翻页（page={st(s)['page']}）"):
            # v3.124：文案「退出浮窗」-> 「浮窗关机」。断言语义不变
            # （第 2 页必须能看到那个关闭动作行），只跟字面量。
            chk("浮窗关机" in lay, f"第 2 页看不到「浮窗关机」：{lay}")
            print(f"   第 2 页 OK：{lay}")

print("=== C 浮窗关机 ===")
s = simlib.Sim(); s.reset(); s.open_overlay()
goto_settings(s)
s.tap(76, 240); s.run(300)
chk(st(s)["visible"] == 0, f"点退出浮窗后 visible={st(s)['visible']}，应为 0")
chk(st(s)["mode"] == 0, "退出后 mode 没复位")
print(f"   visible={st(s)['visible']} mode={st(s)['mode']}")

print("=== D 全屏/浮窗（右上角）===")
s = simlib.Sim(); s.reset(); s.open_overlay()
s.tap(76, 83); s.run(90)
s.tap(588, 46); s.run(250)
if chk(st(s)["collapsed"] == 1, "右上角的键没有收起浮层"):
    tv = texts(s.scene())
    if chk("浮窗" in tv, f"收起后文字不是「浮窗」：{tv}"):
        print("   收起 OK，文字=浮窗")
    s.tap(588, 46); s.run(250)
    if chk(st(s)["collapsed"] == 0, "叫回失败"):
        chk("全屏" in texts(s.scene()), "叫回后文字不是「全屏」")
        print("   叫回 OK，文字=全屏")
# 原片状态经收起往返不丢
tap_native(s)
if chk(st(s)["ab"] == 1, "没切到原片"):
    a0 = s.scene()["applies"]
    s.tap(588, 46); s.run(250)
    s.tap(588, 46); s.run(250)
    if chk(st(s)["ab"] == 1 and st(s)["slot"] == 0, "原片状态经收起往返丢了"):
        chk(s.scene()["applies"] == a0, "收起/展开多做了 apply（画面会闪）")
        print("   原片往返 OK，无多余 apply")

print("=== E 原色/滤镜文字与底色 ===")
s = simlib.Sim(); s.reset(); s.open_overlay()

t, c = btn_state(s)
chk(t == "原色", f"未选滤镜时文字={t}，应为原色")
s.tap(76, 83); s.run(90)
t, c = btn_state(s)
chk(t == "滤镜", f"选了滤镜后文字={t}，应为滤镜")
tap_native(s)
t, c = btn_state(s)
if chk(t == "原色", f"切到原片后文字={t}，应为原色"):
    # v3.111：用户要求「原色 全屏按钮完全不要底框，保留字体」。
    # 所以这里从"必须有橙底"反转成"必须没有底色" —— 状态改由**文字**承载
    # （原片态「原色」/ 滤镜态「滤镜」）。GEN_Label 没有 setColor 接口，
    # 文字颜色也改不了，所以橙色高亮这个信号确实是丢掉的，不是遗漏。
    chk(c is None, f"原片态仍有底色 {c}：展开态应完全无底框")
    print("   原片：文字=原色，无底框（状态靠文字）")
tap_native(s)
t, c = btn_state(s)
chk(t == "滤镜", f"切回滤镜后文字={t}，应为滤镜")
if not FAIL or not any("文字" in x for x in FAIL):
    print("   滤镜：文字=滤镜 且暗底")

print("=== F CHOOSE：全屏可收起且保留待存 ===")
s = simlib.Sim(); s.reset(); s.open_overlay()
if chk(to_choose(s), "没能进入 CHOOSE"):
    s.tap(588, 46); s.run(250)
    if chk(st(s)["collapsed"] == 1, "CHOOSE 里点全屏没反应（幽灵按钮）"):
        chk(st(s)["mode"] == 2, "CHOOSE 收起时把 mode 改了（待存会丢）")
        s.tap(588, 46); s.run(250)
        if chk(st(s)["mode"] == 2, "叫回后不在 CHOOSE 了（待存丢了）"):
            print("   CHOOSE 收起/叫回 OK，仍是覆盖选择")

print("=== G 滑块显隐同源 ===")
s = simlib.Sim(); s.reset(); s.open_overlay()
def nticks(sc):
    return len([n for n in sc["nodes"] if n["k"] == 1 and n["h"] > 10
                and 185 <= n["x"] <= 530 and n["y"] >= 390])
chk(nticks(s.scene()) == 0, f"未选滤镜时仍有 {nticks(s.scene())} 根刻度（幽灵滑块）")
s.tap(76, 83); s.run(90)
chk(nticks(s.scene()) > 0, "选了滤镜后滑块没出现")
s = simlib.Sim(); s.reset(); s.open_overlay()
goto_settings(s)
chk(nticks(s.scene()) == 0, "设置组未点行时滑块就已出现")
s.tap(76, 83); s.run(130)
chk(nticks(s.scene()) > 0, "设置组点行后滑块没出现")
print(f"   列表未选=0 / 已选>0 / 设置未点=0 / 点后>0  OK")

print("=== H 编辑界面第 6 项=强度，与首页滑块同源 ===")
s = simlib.Sim(); s.reset(); s.open_overlay()
s.tap(76, 83); s.run(120)                      # 选第 1 条
s.drag(500, 423, 300, steps=6); s.run(160)     # 首页滑块拖到 ~6
low = st(s)["strength"]
s.tap(76, 400); s.run(200)                     # 进编辑
rows = sorted([(round(n["y"]), n["t"]) for n in s.scene()["nodes"]
               if n["t"] and n["x"] < 160 and 60 < n["y"] < 340])
chk(len(rows) == 6, f"编辑界面不是 6 行，而是 {len(rows)} 行：{[r[1] for r in rows]}")
chk(rows and rows[-1][1].startswith("强度"), f"第 6 行不是强度：{rows[-1][1] if rows else '-'}")
chk(f"强度  {low}" == rows[-1][1] or f"强度 {low}" == rows[-1][1],
    f"编辑里的强度（{rows[-1][1] if rows else '-'}）与首页滑块（{low}）不一致：两者必须同源")
s.tap(76, rows[-1][0]); s.run(160)
chk(st(s)["field"] == 5, f"点强度行没把 field 切到 5，而是 {st(s)['field']}")
print(f"   6 行齐全、第 6 行是强度 {low}、点行可选中 OK")

print("=== I 切换滤镜，强度按 look 记住（本次开机内）===")
s = simlib.Sim(); s.reset(); s.open_overlay()
L = [83, 136, 189]
s.tap(76, L[0]); s.run(120)
s.drag(500, 423, 300, steps=6); s.run(160)
a = st(s)["strength"]
s.tap(76, L[1]); s.run(140)
b0 = st(s)["strength"]
s.drag(500, 423, 430, steps=4); s.run(160)
b = st(s)["strength"]
s.tap(76, L[2]); s.run(140)
c = st(s)["strength"]
chk(b0 == 10, f"没调过的第 2 条不是默认 10，而是 {b0}")
chk(c == 10, f"没调过的第 3 条不是默认 10，而是 {c}")
s.tap(76, L[0]); s.run(140)
chk(st(s)["strength"] == a, f"回到第 1 条没恢复（{a} -> {st(s)['strength']}）")
s.tap(76, L[1]); s.run(140)
chk(st(s)["strength"] == b, f"回到第 2 条没恢复（{b} -> {st(s)['strength']}）")
print(f"   第1条={a} 第2条={b} 第3条(未调)={c}，来回切换各自恢复 OK")

print("=== J 渲染规范：字号单一来源 / 裁剪区真的下发 ===")
# 这两条守的是"仿真器能不能看见真机缺陷"，不是 UI 行为 ——
# 但它们同样是回归项：一旦有人把 clip/字号改回去，预览就又开始骗人了。
#
# 2026-12-06 用户原话：「仿真器和真实 a7c 像素还是显示效果规范完全不同，
# 预览天差地别，仿真器里面字体被遮一次也看不到」。成因有三，全在这里守着：
#
#   ① 字号写死 15 px（真机 ≈ 18），字永远够宽 -> 碰不到盒子边界
#   ② 渲染器不裁剪              -> 越界也照样完整显示
#   ③ clip_w/clip_h 不序列化    -> 探针 changeClipSize 在画面上零反应
s = simlib.Sim(); s.reset(); s.open_overlay()
sc = s.scene()
lab = [n for n in sc["nodes"] if n["k"] == 2 and n.get("t")]
chk(lab, "浮层里一个文字节点都没有")
if lab:
    # 字号不在 scene 里：它是**渲染规范**，由 render.label_font_size() 给出
    # （HTTP 层的 /scene 会补发 fs 给页面，simlib 读的是 DLL 原始 JSON）。
    # 所以在回归里直接问规范本身，而不是问一条可能没经过 HTTP 的数据。
    import render
    sizes = {render.label_font_size(n["h"]) for n in lab}
    chk(sizes == {render.LABEL_FS},
        f"字号不是统一的 {render.LABEL_FS} px：{sorted(sizes)}（真机全套标签同字号）")
    chk(all("cw" in n for n in lab),
        "节点缺 cw 字段 —— clip_w 没序列化，探针在画面上会零反应")
    chk(all(n["cw"] == 0 for n in lab),
        f"主路径不该调用 changeClipSize，但 cw 非 0："
        f"{[(n['t'], n['cw']) for n in lab if n['cw']]}")
    print(f"   {len(lab)} 个文字节点：字号统一 {sizes.pop() if len(sizes)==1 else sizes} px，"
          f"cw 全为 0（未调裁剪区）OK")

print()
if FAIL:
    print(f"FAIL {len(FAIL)} 项：")
    for f in FAIL:
        print("  -", f)
    sys.exit(1)
print("全部通过")
