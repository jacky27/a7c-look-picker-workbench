"""直接在 C 层验证浮层功能，不经过浏览器。

专治一种情况：仿真器的 HTML 布局在改（响应式缩放），playwright 里的点击坐标
会失效，于是 check_page.py 报失败 —— 但那不代表浮层代码坏了。
这个脚本只调 simlib（ctypes 直接进 DLL），完全绕开 DOM。

    python tools/sim_probe.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "sim"))     # simlib 在 sim/ 下
import simlib  # noqa: E402


def main() -> int:
    sim = simlib.Sim()
    fails = []

    def state():
        s = sim.scene()
        return s["menu"]

    def scene_group():
        return sim.scene()["menu"].get("group", -1)

    def scene_page():
        return sim.scene()["menu"].get("page", -1)

    def group_pages():
        return sim.scene()["menu"].get("group_pages", 0)

    print(f"attach rc = {sim.boot_rc}")

    # 相机开机时 MENU 是抬起的；长按 2 s 才能唤出浮层
    sim.menu(1)
    sim.run(2400)
    sim.menu(0)
    sim.run(120)
    m = state()
    print(f"长按后 visible = {m['visible']}")
    if not m["visible"]:
        fails.append("长按 MENU 没有唤出浮层")

    # 点第 3 行（PT 人像），行中心 y ≈ STRIP_Y0 + 1*STEP + CELL/2
    if m["visible"]:
        sim.tap(80, 74 + 58 + 28)
        sim.run(200)
        m = state()
        print(f"点第 3 行后 sel = {m['sel']}  strength = {m['strength']}")

        # 先确保在列表模式：微调模式下点轨道改的是 adj，不是 strength，
        # 会让下面的断言拿到"看起来不对"的值（踩过）。
        if state()["mode"] != 0:
            sim.tap(76, 455); sim.run(250)
        # 弱 / 强 已在 v3.48 删除。改为验证"底栏两端都能点到"：
        # 这是删掉它们之后必须成立的替代保证 —— 以前左右各 56 px 给了按钮，
        # 现在整条底栏都是滑块，点最左得 1、点最右得 10。
        sim.tap(160, 446); sim.run(250)
        s_left = state()["strength"]
        sim.tap(632, 446); sim.run(250)
        s_right = state()["strength"]
        print(f"点底栏最左 -> {s_left}（应 1）；最右 -> {s_right}（应 10）")
        if s_left != 1:
            fails.append(f"点底栏最左应得 1，实得 {s_left}")
        if s_right != 10:
            fails.append(f"点底栏最右应得 10，实得 {s_right}")

        # ---- 切组（顶部键 = 组名，点一次切下一个，循环）----
        g0 = scene_group()
        sim.tap(76, 39)
        sim.run(250)
        g1 = scene_group()
        print(f"点组名：group {g0} -> {g1}")
        if g1 == g0:
            fails.append("点组名没有切组")
        # 连点 6 次应正好绕回原组（6 组）
        for _ in range(6):
            sim.tap(76, 39); sim.run(150)
        gw = scene_group()
        print(f"再点 6 次 -> group {gw}（应回到 {g1}）")
        if gw != g1:
            fails.append(f"切组不是 6 步循环：{g1} -> {gw}")

        # ---- 「更多」翻页：只有一页的组点它不该动，多页的要能翻 ----
        pages_now = group_pages()
        sim.tap(76, 397); sim.run(200)
        p_after = scene_page()
        print(f"当前组 {pages_now} 页；点「更多」 -> page {p_after}")
        if pages_now <= 1 and p_after != 0:
            fails.append("单页组点「更多」不该翻页")
        if pages_now > 1 and p_after == 0:
            fails.append(f"多页组点「更多」应翻到第 2 页，实得 {p_after}")

        # ---- 微调 + 保存自定义 ----
        # 先回到母体所在的组（切组测试把组移动过了）。sel=3 是 NT 中性，在组 0。
        for _ in range(6):
            if scene_group() == 0: break
            sim.tap(76, 39); sim.run(150)
        sim.tap(80, 160); sim.run(250)      # 重选 NT 中性
        print(f"回到组 {scene_group()}，重选 sel={state()['sel']}")
        sim.tap(76, 455)
        sim.run(200)
        print(f"点底卡后 mode = {state()['mode']} (1 = 微调)")
        if state()["mode"] != 1:
            fails.append("点底卡没有进入微调模式")
        else:
            # 在微调模式里改一个值（点轨道左侧）
            sim.tap(300, 446)
            sim.run(200)
            adj = state()["adj"]
            print(f"微调后 adj = {adj}")
            # 点「完成」-> 保存到母体自己的槽，不切组
            g_before_save = scene_group()
            sim.tap(76, 455)
            sim.run(300)
            m2 = state()
            print(f"完成后 mode = {m2['mode']}, group = {scene_group()}")
            if m2["mode"] != 0:
                fails.append("点完成没有回到列表")
            # v3.46 起保存**不切组**：v1 就挂在当前组里母体下方，原地就能看到。
            g_after = scene_group()
            if g_after != g_before_save:
                fails.append(f"保存后不该切组（应为 {g_before_save}），实得 {g_after}")
            # 而且母体下面应该多出一行 v1
            rows_now = [n["t"] for n in sim.scene()["nodes"]
                        if n["k"] == 2 and n["x"] < 160 and 70 < n["y"] < 360]
            print(f"  保存后本组行: {rows_now}")
            if not any("-v1" in r for r in rows_now):
                fails.append("保存后母体下方没有出现 -v1")

    print()
    if fails:
        for f in fails:
            print("[FAIL]", f)
        print("\nPROBE FAIL")
        return 1
    print("PROBE PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
