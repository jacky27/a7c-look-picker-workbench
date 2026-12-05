# α7C一代 LOOK Picker 开发工作台

适用机型：索尼 ILCE-7C（α7C 一代）
适用固件：不绑定 —— 这是电脑上的仿真器，不读取也不写入任何相机
性质：**浏览器里的主机仿真器**，直接编译主项目浮层源码，在电脑上点真机界面
许可：**PolyForm Noncommercial 1.0.0，禁止任何商用**（见文末）

> **这个仓库装不进相机。**
>
> 里面没有 `.ko`、没有 payload、没有注入器、没有固件补丁。拿它刷机不会有任何效果，
> 也不可能变砖 —— 因为它从不与相机通信。同系列的其他项目是机内插件，这个不是。
>
> **它要解决的问题是**：改浮层版式的时候，每次都要装机、半按快门、长按 MENU、
> 拔电池才能看一眼效果。这个仓库把那一圈压缩成一次页面刷新。

> **风险提示**：本仓库仅在本机 `127.0.0.1` 上运行一个无鉴权的 HTTP 服务，
> 不联网、不写相机。真正的风险在**主项目**（固件注入、内核模块），
> 与本仓库无关，需自行承担。详见 [RISKS.md](RISKS.md) / [SECURITY.md](SECURITY.md)。

> **致谢**：浮层绘制代码、命中判定与状态机全部来自
> [harrisonzhenghanyu-web/a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)（PolyForm NC 1.0.0）。
> 本仓库只换了个运行环境。

<p align="center">
  <img src="assets/screenshots/04-picked.png" width="100%" alt="模拟器整页：左边相机屏幕，右边操作台">
  <br>
  <sub>这就是模拟器本身 —— 左边是相机屏幕（连外框、扫描线、眩光都画了），右边是操作台。
  此刻正在用第 13 档 Velvia，橙条是当前选中，右侧状态栏读的是 C 侧真值</sub>
</p>

---

## 一、为什么它算"仿真"而不是"重画"

**同一份浮层源码，两条编译路径。** 一条进相机，一条留在电脑上。

<p align="center">
  <img src="assets/pipeline.png" width="900" alt="链路图：同一份源码，一条进相机，一条留在电脑上">
</p>

关键在下面那条：`sim/sim_sony.c` 把 21 个索尼 SDK 符号和 `write(0x7E5D,…)`
内核通道换成替身，于是 `look_ui.c` 原样编出来照常跑 —— **浮层不知道自己不在相机上**。

替身不是"什么都不做"的桩，是**真实现**：每个控件记住自己的几何、颜色、文字，
`sim_scene()` 把它们序列化成 JSON 交给前端画。所以：

- 你在页面上点到的版式、命中判定、交互时序，都是真机的
- 布局不是前端照着截图摆的，改一行 C 常量，画面立刻跟着变
- 前端只是画布，它没有第二套"自己的"布局

```
触摸屏幕 → 前端坐标 → sim_set_touch() → 真状态机 look_menu_touch()
        → LOOK_APPLIED → apply_now() → packed 字 → sim_kernel_apply() 只记录
        → draw() → 控件几何 → JSON → canvas
```

---

## 二、核心特性

| 能力 | 说明 |
|---|---|
| **点真的** | 单击选 look、翻页、拖强度、按 `原色` / `离开` / `微调`，走 C 侧真逻辑 |
| **看真的** | 控件几何/颜色/文字由 C 代码序列化成 JSON，前端照着画 |
| **换底图** | 内置人物/风景/景物三张 SONY 原片，点机身右上「底图 N/3」循环，一次一张 |
| **换自己的图** | 加载任意 JPG/PNG，18 档全部按你的照片重新出图 |
| **用真 LUT** | `.cube` 按槽号丢进 `lut/`，那一档就用真正的 3D LUT（三线性插值） |
| **微调看得见** | 对比度/饱和度/高光/阴影/淡出五条真的改画面，不只下发数字 |
| **跑回归** | 7 套自检，版式/时序/成像/字节一致性都能断言 |

---

## 三、快速开始

```bash
python -m pip install pillow      # 必需
python -m pip install ziglang     # 编 DLL 用，只需一次
python sim/build.py               # 出 sim/build/a7c_sim.dll
python sim/server.py 8900 --open  # 打开 http://127.0.0.1:8900
```

Windows 双击 `run_sim.cmd` 也行，它会检查依赖并自动重建。

macOS / Linux 同理，`build.py` 按本机平台选 target 与后缀（`.dylib` / `.so`），
`server.py` 自动加载对应的库 —— 三条命令不用改。

> **那个控制台窗口就是服务器本身**，关掉它页面就打不开了。

### 源码从哪来（这一步会卡住所有人）

本仓库**不存浮层源码**。`sim/build.py` 读主项目 `src/`：

```bash
python sim/build.py --from ../A7C滤镜     # 或设 A7C_UPSTREAM
python sim/build.py                        # 自动找同级目录
```

找不到就报错退出，不会退回某份复制版 —— 静默回退正是"改了一份、编了另一份"的成因。
每次都会打印实际来源（`source: main project …`）。

**为什么不再存副本**：以前 `overlay/` 存着三个文件的副本，配一套同步工具与字节比对。
这套机制的唯一目的是**发现副本过期**，而它在一天之内过期了三次。比对确实每次都抓到了，
但"能发现副本坏了"不如"不存在副本"。代价是本仓库不自包含 —— 见 [UPSTREAM.md](UPSTREAM.md)。

### 操作顺序不能跳

1. **等开机走完** —— 这期间按 MENU 会冻屏，是 A7C-006 的真实故障
2. **半按快门** —— 触摸面板才醒
3. **轻触屏幕一次** —— 触发 `dlopen`，浮层才挂得上
4. **长按 MENU 2 秒** —— 浮层打开

后两条是固件行为，不是浮层的毛病。页面右侧有提示条告诉你现在该点哪儿。

<p align="center">
  <img src="assets/screenshots/01-ready.png" width="100%" alt="未点火：右侧提示条要求先半按快门">
  <br>
  <sub>还没点火时的样子：浮层还没挂上，清单停在第 2 步，<code>长按 MENU</code> 按了也没用</sub>
</p>

---

## 四、界面与几种状态

界面分三块：左边相机屏幕（看得见也点得动，**调试读数在它正下方**）、右上「操作」四键与顺序清单、右下取景图。

<p align="center">
  <img src="assets/screenshots/03-no-look.png" width="820" alt="界面分三块">
</p>

底栏整条都是强度滑块（v3.48 去掉了「弱 / 强」两个字，热区从底栏左缘一直到右缘，不用瞄准）。
槽位是 0 时拖滑块没反应是**正常的** —— 下发的是"槽位 0 + 强度"，本来就没有可调的东西。
**先点左边列表里的一行，再拖滑块。**

列表按**组**分（标准 / 人像 / 胶片 / 浓郁 / 清淡 / 自定义），顶部键是「`< 组名 >`」，
点它循环切组；底部键「更多...」在组内翻页。组内条目不够一屏时**留空**，
不把行首尾相接（v3.43）—— 留空是正确的信息表达：这一页就这么多。
「自定义」组目前是预留位，只有一行「（预留）」，不可点。

<table>
<tr>
<td width="50%"><img src="assets/screenshots/04-picked.png" alt="选中一档"><br><sub>选中一档：橙条标记当前，底栏显示强度</sub></td>
<td width="50%"><img src="assets/screenshots/05-lastpage.png" alt="条目不够一屏"><br><sub>条目不够一屏时留空，不把行首尾相接</sub></td>
</tr>
<tr>
<td colspan="2"><img src="assets/screenshots/06-adjust.png" alt="微调模式五项"><br><sub>点「微调」：五条成像字段，滑条变成连续轨道，右侧标题显示「Velvia 编辑中」</sub></td>
</tr>
</table>

### 自定义槽：每条 look 自带 3 个（v3.46）

在微调里改过参数后点「完成」，会存成**该 look 自己的一个版本**，
直接挂在母体下面 —— `ST 标准` 下面多出一行 `ST 标准-v1`：

- **不存的情况**：5 个微调值全 0 且强度满档 = 什么都没改，直接退出，不占槽。
- **去重**：参数完全相同的已经存在时只刷新它的时间，不占新槽
  （否则连存两次会得到两条一模一样的 `NT 中性-v1`，并列显示纯属噪音）。
- **封顶 3 个**：存第 4 个时按 LRU 覆盖最久没碰的那个。
- **母体不存第二份**：槽里只记强度 + 5 个微调值，母体 look 由条目 id 的数组下标反解
  —— 存两份必然会有一天不同步。

强度 1 / 5 / 10 的对比（同一档 Velvia，同一次开机）：

<table>
<tr>
<td width="33%"><img src="assets/screenshots/07-strength-1.png" alt="强度 1"><br><sub>1 / 10 · 25%</sub></td>
<td width="33%"><img src="assets/screenshots/08-strength-5.png" alt="强度 5"><br><sub>5 / 10 · 58%</sub></td>
<td width="33%"><img src="assets/screenshots/09-strength-10.png" alt="强度 10"><br><sub>10 / 10 · 100%</sub></td>
</tr>
</table>

---

## 五、微调五项：范围是真的，幅度是编的

`微调` 模式下拖的五条 —— 对比度 / 饱和度 / 高光 / 阴影 / 淡出 —— 不只进 packed 字，
也真的作用在预览上：页面按 `adj=c,s,h,sh,f` 重新取图，服务端用 `grade.adjust()` 套曲线。

| | 可信度 |
|---|---|
| 每项**取值范围**（前四项 -9..+9，淡出 0..9） | 反汇编 `zvc_adjust_valid` 得到，可信 |
| 每格**改多少画面** | 按名字语义手调，**不是量出来的** |

所以它能告诉你"高光拉到底确实压住了高光"，不会告诉你"机身压的和这里一样多"。
真机这一层由 `zvc_fl4.ko` 做。

---

## 六、自检

```bash
python sim/scenarios.py            # 33 条：版式、命中、时序、状态机
python sim/check_grade.py          # 18 档成像
python sim/check_slider.py         # 端到端：强度真的改画面
python sim/check_lut.py            # .cube 正确性
python sim/check_page.py           # 浏览器冒烟（需先起服务端）
python tools/check_ui_layout.py    # 布局常量自洽（跑主项目的检查器）
python tools/check_ship_parity.py  # 出货字节一致性
```

`check_page.py` 要先起服务端，并**确认那个端口是这份代码在服务**：

```bash
python sim/server.py 8902 &
python sim/check_page.py 8902
```

同一端口上跑两份 checkout 时，第二个会静默连到第一个 —— 宁可换端口，别复用。

### 最后一条值得单独说

它防的是一个很隐蔽的状态：改了主项目 `src/` 却没重跑 `build_look_ui.py`。
这时 `build/*.o` 是旧的、源码树是新的，**装进相机就是旧浮层**，没有别的东西会发现。

做法是用主项目 `build_look_ui.py` 的编译参数编**当前 `src/`**，
再跟 `build/*.o` —— 真正被打进 `.so` 的目标文件 —— 逐字节比对：

```
[OK   ] look_ui.c       16172 B object identical to the shipped one
[OK   ] look_menu.c      5192 B object identical to the shipped one
CURRENT: build/ matches the current src/ -- the .so is safe to install.
```

不一致时会指名到段和偏移（字节数随源码变化，关键是 `identical`）：

```
[STALE] look_ui.c: 1 section(s) differ
  .rodata.C_ACCENT: first difference at byte 2 (0x2):
      built    ea 6a 1c ff
      current  ea 6a 1d ff
```

---

## 七、兼容性与已知限制

**它能回答的**：版式有没有重叠越界、点某处命中哪个控件、长按 2 秒与 110 ms 节流的时序、
下发的槽位与强度对不对、微调有没有真的送到画面、末页空行会不会留空格子。

**它答不了的**：

| 看不到 | 后果 |
|---|---|
| 真机观感 | 用系统字替代索尼字体，中文标签宽度会差几像素；亮度、反光、可视角度不在范围内 |
| 内核是否接受 | 仿真器只"记录" `write(0x7E5D,…)`，返回 0 是替身编的。真机要看 `dbg[4]` |
| 拖动是否跟手 | 坐标是注入的，所以"拖动可用"在这里永远成立 |
| 注入与开机时序 | `im.elf` 注入、190 个线程的冻结恢复，全不在本仓库范围 |
| 18 档颜色一致性 | 色阶按名字手调，方向对、数值不精确。要准就自己给 `.cube` |
| 长时间资源表现 | 真机是持续 60fps 的合成器，内存与掉帧看不出来 |

完整说明见 [RISKS.md](RISKS.md)。

**一句话**：界面类判断放心交给它，颜色和硬件的判断一律上机。

---

## 八、目录结构

```
.
├── README.md                    # 项目总览（本文件）
├── UPSTREAM.md                  # 与主项目怎么衔接：为什么不存副本
├── CONTRIBUTING.md              # 贡献规则、提交前必须全绿
├── RISKS.md                     # 它答不了什么（重要）
├── SECURITY.md                  # 不碰相机、不联网，可 grep 核查
├── NOTICE.md                    # 许可、代码来源、第三方依赖
├── ACKNOWLEDGEMENTS.md          # 致谢全文
├── LICENSE                      # PolyForm Noncommercial 1.0.0
├── run_sim.cmd                  # Windows 一键启动
├── sim/                         # 仿真层（本仓库原创）→ sim/README.md
│   ├── sim_sony.c               # 21 个索尼符号的真实现，把绘制调用记成 JSON
│   ├── server.py                # 本地 HTTP 服务，唯一监听 127.0.0.1
│   ├── sim.html                 # 画布与操作台，零外部资源
│   ├── grade.py                 # 18 档色阶 + 五项微调曲线（近似）
│   ├── render.py                # 取景合成与底图（内置三张真实照片）
│   ├── plates/                  # 内置底图：人物 / 风景 / 景物，均 SONY 原片
│   ├── build.py                 # 编译 DLL（读主项目 src/）
│   └── check_*.py               # 成像 / 强度 / LUT / 浏览器自检
├── tools/
│   ├── check_ship_parity.py     # build/*.o 是否还是当前源码的产物
│   └── check_ui_layout.py       # 委托主项目的布局检查器
├── lut/                         # .cube 放这里，按槽号生效
└── assets/                      # 截图与链路图（程序生成）
```

**浮层源码不在这里。** 它从主项目 `src/` 直接读，本仓库没有副本可改错。

> `assets/` 里的样片与截图全部由 `sim/render.py` 用 PIL 程序生成，
> 不含任何第三方素材或个人照片。`lut/` 里的 `.cube` 同理。

---

## 九、相关但不同

| 你想要什么 | 去哪里 |
|---|---|
| 装进相机、真的用起来 | [harrisonzhenghanyu-web/a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)（FW 2.00） |
| 2.02 的机内移植 | [edwardvon/a7c_custom_lut](https://github.com/edwardvon/a7c_custom_lut)（GPL-3.0） |
| 2.03 的机内套装与完整指南 | [huannanfeng/a7c-203-look-kit](https://github.com/huannanfeng/a7c-203-look-kit) |
| 更完整的 α7C 开放插件工程 | [waisiwei17/sony-a7c-open-plugin](https://github.com/waisiwei17/sony-a7c-open-plugin) |
| **不装机先看界面长什么样** | **本仓库** |

本仓库与上述项目**没有代码往来**（除主项目外），列出它们是因为读者经常会找错仓库。
三套机内项目的地址表各自锁死固件版本，互不通用。

---

## 十、致谢

本项目站在这些项目上，谨致谢意（完整说明见 [ACKNOWLEDGEMENTS.md](ACKNOWLEDGEMENTS.md)）：

- [**harrisonzhenghanyu-web/a7c-look-picker**](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)（PolyForm NC 1.0.0）—— **本仓库 100% 的绘制代码、命中判定、状态机都来自这里**。没有他，这个仓库没有存在的理由
- [**dino2048/ZV-E10-Custom-LUT**](https://github.com/dino2048/ZV-E10-Custom-LUT)（GPL-3.0；仅 `licenses/` 下两个组件为 MIT）—— `FD_*` 控制协议、`packed` 位布局、18 档目录与槽位命名
- [**PCIEARIA/A6400-Extra-Menu**](https://github.com/PCIEARIA/A6400-Extra-Menu)（PolyForm NC 1.0.0，Required Notice: Copyright 2026 A6400 Extra-Menu contributors）—— 注入机制的来源
- [**ivica00**](https://github.com/ivica00) —— BIONZ X 的 96 点 Gamma 结构与色彩模块逆向

**这些东西没有一件是官方文档教的。** 每一条背后都是有人拿自己的相机当试验品，
可能还废掉过一两台。

归功这件事宁可多给不能少给。哪位被写轻了、写偏了，请开 issue。

---

## 十一、许可、署名与免责

### 许可

本项目以 [**PolyForm Noncommercial License 1.0.0**](LICENSE) 发布。

- ✅ 个人学习、研究、非商业使用
- ✅ 修改、分发（需附带同一许可与 `NOTICE.md`）
- ❌ **任何形式的商业使用**（含收费代装、付费群/网盘分发、商业软硬件捆绑）

这条许可**不是 OSI 开源**，属于 source-available。本仓库公开可读，但请按上面的条款使用。
采用它的原因：整个工程的用途就是编译、运行并调试那份浮层，与其保持同一许可能避免授权混用。

### 署名要求

引用、Fork、二次开发、搬运或分发本项目（含源码、文档、截图或编译产物）时，
**请在显眼位置注明本仓库链接**，并完整保留 `LICENSE`、`NOTICE.md` 与 `ACKNOWLEDGEMENTS.md`。

特别地：**不要把这个仿真器说成能装进相机的东西。** 这会误导别人去刷机。

### 免责声明

> **本项目为非官方研究项目，与索尼（Sony）无任何隶属、授权或合作关系。**
> 使用本项目的全部风险由使用者自行承担。
>
> - 本项目按 **PolyForm Noncommercial 1.0.0** "按原样"提供，不附带任何明示或暗示的担保。
> - **本仓库不能部署到相机**，不包含固件、`.ko`、payload 或注入器，也不提供获取它们的方法。
>   配套的机内项目涉及固件注入与内核模块，**存在变砖风险**，那些风险与本仓库无关。
> - 本仓库的本地服务**无鉴权**，只监听 `127.0.0.1`。不要改成 `0.0.0.0` 暴露到局域网或公网。
> - 颜色与成像结果为**近似**，不代表相机直出效果，不可用于色彩验收。
> - 因使用本项目造成的设备损坏、数据丢失、保修失效或其他损失，作者不承担责任。

Sony、α7C、ILCE-7C、BIONZ 是索尼公司商标。
