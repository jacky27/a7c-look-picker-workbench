# 参与贡献

> 本仓库服务于 [a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)。
> 想改**浮层行为**请去那边；想改**仿真器**才在这里。

先读 [`RISKS.md`](RISKS.md)。上游欠了谁，见 [ACKNOWLEDGEMENTS.md](ACKNOWLEDGEMENTS.md)。这个项目的**价值边界**很清楚：
它证明界面与逻辑，不证明颜色与硬件。改动如果越过这条线，会被拒。

---

## 先搞清楚仓库边界

`overlay/` 是**主项目**（[a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)）
的副本，只读。

```bash
python tools/sync_overlay.py --check        # 有漂移 exit 1
python tools/sync_overlay.py --from ../A7C滤镜
```

**不要在这里给 `overlay/` 打补丁。** 要改浮层就去主项目改，再同步 ——
否则副本和真机就分叉了，而分叉没有任何东西会提醒你。详见 [UPSTREAM.md](UPSTREAM.md)。

## 最重要的一条

**`overlay/` 里的代码是相机上真实运行的。**

它不是「仿真器的一部分」，而是被仿真器消费的对象。所以：

- 不要为了「让仿真器看起来更好」去改 `overlay/`
- 仿真器要迁就源码，不是反过来
- 提交前请确认 ARM 出货构建仍然通过（见下）

---

## 环境

```bash
python -m pip install pillow
python -m pip install ziglang          # 编译仿真 DLL 需要 C 编译器
python -m pip install playwright       # 只有浏览器自检需要，可选
```

跑一遍全部检查：

```bash
python sim/scenarios.py
python sim/check_grade.py
python sim/check_slider.py
python sim/check_lut.py
python tools/check_ui_layout.py

# 需要服务时（浏览器自检会自动起，这里只是手跑）
python sim/server.py 8899 &
python sim/check_page.py 8899
```

**任何一条红了都不要提交。**

---

## 出货构建不能坏

`overlay/` 的代码还要用 ARM 交叉工具链编译成相机上的 `.so`。
仿真用的分支全部包在 `#ifdef A7C_SIM` 里，不加这个宏时必须**零改动地**通过严格编译：

```bash
arm-none-linux-gnueabihf-gcc -c -O2 -Wall -Wextra -Werror -fPIC \
    -I overlay -o /tmp/check.o overlay/look_ui.c
```

提交前跑这条。加了 `-Werror`，任何新警告都算失败。

更好的是跑这个 —— 它不只是「能编译」，而是要求**编出来的字节与主项目完全一致**：

```bash
python tools/check_ship_parity.py --from ../A7C滤镜
```

比对 `.text` / `.rodata` / `.data`，跳过符号与调试表（那些带文件名和行号，
`#ifdef` 会让它们合法地不同）。**如果你在这里给 `overlay/` 打了补丁，这条必红。**

---

## 写测试的约定

### 坐标不要写死

版式会变（这个项目里已经变过很多次）。所有点击坐标必须：

- 从场景 JSON 里的控件几何回读（`overlay/sim_sony.c` 序列化了每个控件的位置尺寸）
- 或者探测 C 侧状态（例如「按下后 `dragging == 1` 才算命中滑块」）

反面教材：用「标签宽度 + 内边距」推算滑块区间。
`弱`/`强` 是 44 px 热区的步进按钮且**判定在滑块之前**，
按标签算出来的端点会偏一格，测试就假绿/假红。

### 别把断言绑在文案上

真实教训：角键从 `关`/`原` 改成 `离开`/`原色` 之后，三条测试立刻红了 ——
它们当时按**文字**找按钮。

修法不是把字符串改成新文案（下次改文案还会红），而是按**位置**找：

```python
def corner_keys(s):
    """两个顶栏键，按位置定位。文案是 copy，会变；位置是契约。"""
    nodes = [n for n in labels(s.scene()) if 0 < n["y"] < 70 and n["x"] > 150]
    ...
```

同理：不要断言行高、按钮宽度的具体数字，除非那正是被测的东西。

### 断言要能反向验证

新加一条断言后，**把修复去掉，确认它会红**。
不能红的断言等于注释。

现有例子：
- `check_lut.py` 用身份 LUT 断言逐像素还原（误差必须 ≤ 1 级）
- `tools/check_ui_layout.py` 的 5d 会在末页出现可见空槽时失败
- `sim/check_slider.py` 断言「强度 1 不是 0%」

### 状态要隔离

服务端状态跨页面/跨进程保留。测试开头先 `POST /event {"type":"reset"}`，
否则上一轮留下的 `visible=1` 会让你按「长按」变成「关闭」。

`sim/build.py` 的退出码**不可信**（编译器失败也可能返回 0），
判断成功请看输出里有没有 `built`。

---

## 前端约定

- **没有外部资源。** 不加 CDN、不加远程字体、不加统计脚本。
  这个工具的前提是「不联网」
- **不要用 `innerHTML` 拼接服务端数据。** 文字走 `fillText` 或 `textContent`
- 事件必须**串行发送**（`sendChain`）。轮询与点击响应并发会让 down/up 乱序，
  一次点按被吞掉
- 服务端响应带虚拟时钟 `clock`，比已渲染的旧响应要丢弃（`lastClock`）

---

## 不要动的东西

| 别动 | 原因 |
|---|---|
| `HOST = "127.0.0.1"` | 服务端无鉴权，改成 `0.0.0.0` 等于对外开放 |
| 上传大小上限（24 MB） | 再大就是 DoS 面 |
| `assets/` 里加私人照片 | 那是随仓库分发的内容 |
| `.gitignore` 里对 `*.jpg`/`*.png` 的默认忽略 | 防止误传私人素材 |

---

## 提交信息

用现在时、说清「为什么」：

```
fix(last page): collapse the unused rows instead of drawing empty slots

两个同尺寸的空槽在真机屏上读起来像点不动的格子（客户截图确认）。
docs/07-ui-spec.md 本来就写着「收成 0×0」，代码和文档早就背离。
5d 断言同步改成硬断言，反向验证通过。
```

---

## 许可

提交即表示你同意以 **PolyForm Noncommercial 1.0.0** 授权你的贡献。
不要提交你无权授权的内容（尤其是别人的照片、固件、LUT 包）。
