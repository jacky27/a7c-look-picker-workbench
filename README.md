# α7C LOOK Picker · 主机仿真器

> 不插相机，在电脑上点这款索尼 α7C 的机内 LOOK 选择器浮层。
> 绘制代码、命中判定、状态机都是**相机上跑的那份源码原样编译**，只有索尼 SDK 被替换成替身。

**这是 [`a7c-look-picker`](https://github.com/harrisonzhenghanyu-web/a7c-look-picker) 的配套开发工具，不是独立产品。**

主项目负责把浮层装进相机；本仓库负责在电脑上先看到它、先点它、先把它测一遍。
两边共用三份源码，方向单向：主项目 → 本仓库，靠 `tools/sync_overlay.py` 同步。

| 我想… | 去 |
|---|---|
| 把浮层装到相机上 | [主项目](https://github.com/harrisonzhenghanyu-web/a7c-look-picker) |
| 在电脑上预览/评审/回归 | **本仓库**（继续往下读） |
| 搞清楚两边怎么衔接、怎么同步 | [UPSTREAM.md](UPSTREAM.md) |

<p align="center">
  <img src="assets/screenshots/02-look-picked.png" width="640" alt="浮层：左栏 LOOK 列表、右上离开键、底栏强弱滑块">
</p>

这是一个**桌面端开发/评审工具**，不是模拟器游戏，也不是固件逆向工程。
它存在的理由：每次改一行版式都要「打包 → 推相机 → 拔电池 → 拍一张 → 看效果」，
一轮十几分钟。有了它，改完直接点，一轮十秒。

---

## 它是什么、不是什么

| | |
|---|---|
| ✅ 是 | 真实 `look_ui.c` / `look_menu.c` 的 host 编译，跑在你电脑上 |
| ✅ 是 | 可交互的版式与手感评审台，带自动化回归 |
| ✅ 是 | 任意 `.cube` 3D LUT 的实时预览台 |
| ❌ 不是 | 相机固件模拟器（不跑固件、不碰 `im.elf`） |
| ❌ 不是 | 相机连接工具（**从不连接任何相机**，见下文「安全」） |
| ❌ 不是 | 成像层的还原（LUT 是近似或外部文件，不等于机身直出） |

---

## 快速开始

需要 **Python 3.10+**，Windows / macOS / Linux 均可（Windows 是一等公民）。

```bash
python -m pip install pillow
```

### Windows：双击 `run_sim.cmd`

会自动检查并编译仿真 DLL（缺工具链时提示怎么装），然后开浏览器。

> **那个控制台窗口就是服务器本身，关掉它页面就打不开了。**

### 手动

```bash
python sim/build.py            # 编译仿真 DLL（首次需要 C 编译器，见下）
python sim/server.py 8899 --open
```

编译需要一个能出 x86-64 目标文件的 C 编译器。最省事的是 zig：

```bash
python -m pip install ziglang
```

脚本会自动找 `zig`；也可以用环境变量 `A7C_ZIG` 指定路径。没装 zig 时，
如果你有 MSVC / clang / gcc，把它们加进 `PATH` 一般也能被找到。

> 打不开页面时：先看控制台窗口还在不在；端口被占就 `python sim/server.py 8900 --open`。

---

## 界面怎么操作

页面右侧是操作台，左侧是「相机屏幕」。**必须按真机的顺序走**，这不是故弄玄虚：

1. **等开机走完**（进度条约 3 秒，压缩自真机的 37 秒）
   —— 这期间按 MENU 会**冻屏**，这是 A7C-006 的真实故障复现
2. **半按快门** → 触摸面板才醒（固件行为）
3. **轻触屏幕一次** → 触发 `dlopen`，浮层才挂得上（固件行为）
4. **长按 MENU 2 秒** → 浮层打开；再长按关闭

浮层里：

- **点左栏行 = 单击即选中**（v3.22 起，双击确认已移除）
- `上一页` / `下一页` 翻页；末页只有 3 档
- 右上 **`关`** = 收起浮层；左上 **`原`** = 只关 look、浮层留着
- 底栏轨道点哪儿跳哪儿，按住拖动跟手，松手落盘（110 ms 节流）
- `弱` / `强` 同时是 **-1 / +1 档按钮**（44 px 热区，拖动失效时的退路）

<p align="center">
  <img src="assets/screenshots/03-last-page.png" width="480" alt="末页只显示 3 档，未用的行收成 0×0">
</p>

### 换成自己的图片

右侧「取景图片」→ **＋ 加载自己的图片**，任意 JPG / PNG。
按 4:3 居中裁切到 640×480，18 档全部按你的照片重新出图，滑块实时混合。

底图用 JPEG 而非 PNG：实测 640×480 一帧 PNG 编码 65 ms / 185 KB，
JPEG 只要 1.5 ms / 29 KB —— **快 43 倍、小 6 倍**，而屏显宽度只有 840 px。

### 用真正的 .cube 3D LUT

`grade.py` 里的 18 套色阶是**手调的近似**，不是相机曲线。
把真正的 `.cube` 丢进 `lut/`，按槽号命名即可精确套用（三线性插值）：

```
lut/13.cube   ->  Velvia
lut/10.cube   ->  ClassicNeg
```

然后 `POST /lut/reload` 或重启服务。选中该档时面板「成像来源」会变绿显示
**真 .cube 3D LUT**；没有文件的档位显示灰色「近似色阶」，真假一眼可辨。

<p align="center">
  <img src="assets/screenshots/04-strength.png" width="720" alt="同一张照片在强度 1 / 5 / 10 下的饱和度递进">
</p>

---

## 和主项目的关系

```
主项目 a7c-look-picker  ──复制 3 个文件──▶  本仓库
  src/look_ui.c                              overlay/look_ui.c
  src/look_menu.c                            overlay/look_menu.c
  src/look_menu.h        tools/sync_overlay.py  overlay/look_menu.h
```

- **`overlay/` 是只读副本。** 要改浮层，去主项目改，再同步回来
- 同步会写 `overlay/PROVENANCE.txt`（来源 commit + 每个文件的摘要），可溯源
- `python tools/sync_overlay.py --check` 检测漂移，退出码可用于 CI
- 仿真器**不复制**注入器、内核模块、出货 `.so` —— 那些与桌面预览无关

完整说明、工作流、以及「为什么改标签文案会让测试变红」这个真实教训，
见 **[UPSTREAM.md](UPSTREAM.md)**。

## 它是怎么做到「跑真代码」的

```
overlay/look_ui.c  ─┐
overlay/look_menu.c ─┼─→ zig cc -DA7C_SIM → a7c_sim.dll ← ctypes ← server.py ← 浏览器
sim/sim_sony.c     ─┘         ↑
                     替换掉 21 个索尼 SDK 符号
```

| 相机上真实存在 | 仿真器里的替身 | 位置 |
|---|---|---|
| Sony SDK 的 21 个 `_ZN…` 符号 | 真实现：每个控件记住自己的几何/颜色/文字 | `sim/sim_sony.c` |
| `write(0x7E5D, …)` 进内核 | 只记录槽位 + 强度字，不执行 | `sim_kernel_apply()` |
| `dlopen` 桩触发的 tick | 按虚拟时钟调 `onAnimate` 槽位 | `sim_tick()` |
| 实体 MENU 键 / 触摸面板 | 可注入的开关与坐标 | `sim_set_menu()` / `sim_set_touch()` |
| 实时取景画面 | 程序生成的静物 或 你上传的照片 | `sim/render.py` |
| `zvc_fl4.ko` 的成像 | 近似色阶 或 真的 `.cube` | `sim/grade.py` / `sim/cube.py` |

对 `overlay/look_ui.c` 的改动**只有三处 `#ifdef A7C_SIM`**
（`dlsym` / `svc #0` / 时钟）加文件末尾两个只读导出。
不带 `-DA7C_SIM` 编译时它们全部消失 —— 也就是说，**这里是相机上跑的那份代码**。

---

## 自动化回归

```bash
python sim/scenarios.py      # 16 条：版式、命中判定、时序（长按 2s / 110ms 节流）
python sim/check_grade.py    # 13 条：18 档真的改了画面、强度单调、slot 0 零改动
python sim/check_slider.py   # 端到端：自起服务 + 真实样片 + 量饱和度
python sim/check_lut.py      # .cube 正确性：身份 LUT 必须逐像素还原（实测误差 0 级）
python sim/check_page.py     # 浏览器冒烟：开机门禁→快门→点火→长按→点选→拖滑块
python tools/check_ui_layout.py   # 静态：布局常量自洽、命中区不重叠
```

点击坐标**不写死**：行、翻页键、滑块范围都从场景 JSON 或 C 侧状态探测出来
（滑块用「按下是否进入拖动模式」判定，因为 `弱`/`强` 是热区更大的步进按钮，
按标签宽度算会差一格）。

### 它能证明什么、不能证明什么

**能**（错了会红）：版式自洽 / 命中优先级 / 交互时序 / 下发槽位与强度位 / 图层可见性。

**不能**：相机屏上的真实观感、内核是否接受打包字（`dbg[4]` 是否为 0）、
拖动是否跟手、`im.elf` 注入与开机时序、索尼字体宽度、18 档颜色与机身 LUT 的一致性。

一句话：**替代的是「插上相机点一下看反应」，不替代上机验收。**

---

## 安全说明

这个工具在设计上刻意做窄，以下是可核查的事实，不是承诺：

### 它不碰相机

- **永不连接任何相机。** 没有 USB 通信、没有 PMCA、没有固件读写代码
- 没有相机读写、刷写、注入、`/etc` 钩子相关的一切
- 仓库里**不含任何索尼固件、二进制、证书**或其副本
- 对你的相机而言，跑这个工具和跑一个画图程序没有区别

### 它不联网

- 服务器**只监听 `127.0.0.1`**（`sim/server.py` 里硬编码），不对局域网暴露
- 页面**没有任何外部资源**：无 CDN、无字体 CDN、无统计脚本、无远程接口
- 上传的图片**只在内存和本机 `sim/build/` 里**，不出本机

### 已知的安全边界

| 项目 | 说明 |
|---|---|
| 上传图片 | 走 base64 JSON 进 Python，经 PIL 重新编码后落盘。PIL 解析不可信图片**存在历史 CVE**，建议只加载你自己拍的图 |
| 端口 | 默认 8899。若被占用会提示换端口；**不要把 `HOST` 改成 `0.0.0.0`**，那等于把服务暴露给同网段 |
| `sim/build/` | 构建产物与本机图片，已 `.gitignore`，别提交 |
| 依赖 | 只依赖 Pillow（+ 可选的 zig / playwright）。`check_page.py` 需要 playwright 与本机 Chromium |

### 如果你要改它

- 服务端没有任何鉴权，因为它假设「只有本机、只有你」。**这个假设一旦破坏，一切都不安全**
- 页面的 `paint()` 会把 C 侧返回的字符串画到 canvas 上，但**没有一处 `innerHTML` 拼接外部输入**
- 把 `sim_sony.c` 的替身当成「Sony SDK 文档」是危险的：它只保证仿真器能跑，
  **不保证与真机行为一致**

---

## 风险与免责

### ⚠️ 这不是能装进相机的程序

本仓库**不能、也不应该**被部署到相机上。它没有 `vendor/zvc_fl4.ko`、
没有 `zvc_all_sel1.elf`、没有 payload、没有注入器。
拿它去刷机不会有任何效果，只会浪费时间。

### ⚠️ 它预览的颜色不是机身直出

`grade.py` 的 18 套色阶是**按名字语义手调的近似值**，没有对着相机曲线标定。
你会看到「Velvia 更艳、ClassicNeg 更淡更冷」这类**方向正确但数值不精确**的结果。

需要可信颜色时，请用真的 `.cube`（见上）。即便如此，`.cube` 反映的是那个 LUT，
**不是 α7C 的 BIONZ XR 管线**。

### ⚠️ 装机相关的风险不在本仓库范围内

如果你拿它配套的**另一个项目**（机内浮层本体）去动真机，那些风险与本仓库无关，
也远比本仓库大：固件注入、内核模块、loader 交换都可能让相机变砖。
**本仓库只负责让你在电脑上看界面。**

### ⚠️ 相机内核对强度的解释未知

滑块下发的是 `packed` 字的 `bit 24..31`（仿真器已用断言验过：
强度 1/5/10 → `0x01…` / `0x05…` / `0x0a…`）。
但**相机内核对这个值的解释由 `zvc_fl4.ko` 决定**，仿真器看不到。
所以界面上显示的 25% / 58% / 100% 混合比例是**仿真器的呈现映射**，
用途是让画面真的动起来，不代表机身的实际曲线响应。

---

## 目录

```
overlay/            相机上真实运行的浮层源码（原样，仅三处 #ifdef）
sim/build.py        编 DLL（zig cc，host 构建，不是出货产物）
sim/sim_hal.h       仿真边界：syscall / 时钟 / dlsym / 0x7E5D 的替身声明
sim/sim_sony.c      假 Sony SDK + 假内核通道 + 场景序列化
sim/simlib.py       ctypes 驱动：长按、点按、拖动、读场景
sim/render.py       静物底图 + 场景 JSON → PNG
sim/grade.py        18 档近似色阶
sim/cube.py         .cube 解析 + 三线性插值
sim/server.py       本地 HTTP 服务（127.0.0.1）
sim/sim.html        相机外框 + 三张 canvas + 事件源
sim/scenarios.py    16 条版式/状态机断言
sim/check_*.py      成像层、滑块、LUT、浏览器的端到端自检
lut/                放 <槽号>.cube 即启用真滤镜
tools/              sync_overlay.py（从主项目同步）+ 静态布局校验
overlay/PROVENANCE.txt  副本的溯源记录（自动生成）
assets/             程序生成的样片与截图（无第三方素材）
```

---

## 许可证

**PolyForm Noncommercial License 1.0.0** —— 个人非商业使用免费，
**禁止任何形式的商业倒卖、打包收费、代刷牟利**。详见 `LICENSE`。

本项目的**新增代码**依此许可提供。Sony、α7C、BIONZ 是索尼公司的商标，
本项目与索尼公司**没有任何关联**，也未获其授权或认可。
浮层源码中出现的 `GEN_Panel` 等符号名来自对公开固件 ABI 的引用，
所有权归原厂；这里只用于互操作。

---

## 一句话总结

**它让你十秒看到改动的效果，代价是颜色只是近似。**
想验颜色请上真机；想验界面，用它。
