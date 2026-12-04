# 与主项目的关系

这个仓库**不是**一个独立的东西，它是
[`harrisonzhenghanyu-web/a7c-look-picker`](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)
（下称「主项目」）的**桌面开发工具**。

主项目负责「装进相机」，本仓库负责「在电脑上先看到它长什么样」。
两者共用的只有三份源码文件，方向是**单向**的：主项目 → 本仓库。

```
                ┌─────────────────────────────────────────┐
                │  主项目 a7c-look-picker                  │
                │                                         │
                │  src/look_ui.c      ← 绘制              │
                │  src/look_menu.c    ← 状态机            │
                │  src/look_menu.h    ← 几何常量          │
                │  src/native_ui_*.c  ← 注入器（本仓不用） │
                │  vendor/zvc_fl4.ko  ← 成像（本仓不用）   │
                │  dist/a7c-look-ui2.so ← 出货产物（不用） │
                └───────────────┬─────────────────────────┘
                                │  只复制这 3 个文件
                                │  tools/sync_overlay.py
                                ▼
                ┌─────────────────────────────────────────┐
                │  本仓库（仿真器）                        │
                │                                         │
                │  overlay/    ← 上面三份的副本            │
                │  sim/sim_sony.c ← 替换掉索尼 SDK         │
                │  sim/server.py + sim.html ← 浏览器界面   │
                └─────────────────────────────────────────┘
```

---

## 一、`overlay/` 是什么，为什么是副本

`overlay/` 里的三个文件**逐字节复制**自主项目的 `src/`。

为什么不直接引用主项目的路径？因为那样本仓库就不能单独 clone、单独 star、
单独跑 CI —— 一个开源工具不该要求使用者先去 clone 另一个仓库。

代价是**副本会过期**。所以：

- 复制只通过 `tools/sync_overlay.py` 进行，不手工 `cp`
- 每次同步都写 `overlay/PROVENANCE.txt`，记录来源 commit 与每个文件的摘要
- `sync_overlay.py --check` 可以随时对比漂移，退出码可用于 CI

```bash
python tools/sync_overlay.py --check          # 有漂移就 exit 1
python tools/sync_overlay.py --from ../A7C滤镜  # 实际同步
```

### 它会拒绝两种危险的同步

| 情况 | 行为 |
|---|---|
| 主项目工作树有**未提交改动** | 默认拒绝，因为那样 `overlay/` 对应不到任何 commit，别人无法复现。确实要拷（上游正在评审中）就加 `--allow-dirty`，`PROVENANCE.txt` 会把这一点明确记下来 |
| 找不到主项目 checkout | 提示用 `--from-url` 从 GitHub raw 拉取，不猜路径 |

### 只复制三个文件

`build_look_ui.py`（ARM 构建胶水）、`native_ui_load_*.c`（注入器）、
`vendor/`（内核模块）、`boot/`（开机脚本）、`dist/`（出货 `.so`）
**都不复制** —— 仿真器根本用不到，复制进来只会让人误以为这个仓库能刷机。

---

## 二、仿真器怎么"使用"主项目的代码

这是本仓库唯一有技术含量的地方，值得讲清楚。

### 1. 原样编译，不改造

```bash
zig cc -DA7C_SIM -shared \
    overlay/look_ui.c overlay/look_menu.c sim/sim_sony.c \
    -o sim/build/a7c_sim.dll
```

`look_ui.c` / `look_menu.c` 是相机上跑的那份代码，**一行逻辑都没重写**。
所以仿真器里点出来的版式、命中判定、状态迁移，就是真机的。

### 2. 只换掉相机提供的东西

主项目的浮层要调索尼的 C++ SDK（`GEN_Panel`、`setLocalPos`…，链接时靠 21 个
mangled 符号）和内核模块（`write(0x7E5D, …)`）。电脑上这两样都没有。

`sim/sim_sony.c` 把它们实现成替身：

| 相机上 | 仿真器里 |
|---|---|
| `GEN_Panel` / `GEN_Label` 等 21 个符号 | 真实现：每个控件记住自己的几何、颜色、文字 |
| `write(0x7E5D, packed, slot)` | **只记录**，不执行（`sim_kernel_apply`） |
| `dlopen` 桩触发的 tick | 按虚拟时钟调 `onAnimate` 槽位 |
| 实体 MENU / 触摸面板 | 可注入的开关与坐标 |

替身通过 `dlsym` 暴露给浮层，符号名与真机完全一致 ——
所以浮层**不知道自己跑在电脑上**。

### 3. 几处 `#ifdef A7C_SIM` 是唯一的改动

`overlay/look_ui.c` 里只有三个地方被包在 `#ifdef A7C_SIM` 里：

```c
/* dlsym 换成替身解析 */
/* svc #0 (write 系统调用) 换成记录函数 */
/* 时钟换成虚拟时钟 */
```

具体是五处替换块（`dlsym` 解析、`svc #0` 内核通道、时钟、`aapcs` 调用约定、
`sim_hal.h` 注入）加文件末尾一处只读导出（`a7c_sim_menu()` / `a7c_sim_reset()`）。

**不带 `-DA7C_SIM` 编译时这些全部消失**，所以同一份文件还能交叉编译成相机上的 `.so`，
且编出来的字节与主项目完全相同 —— 这一条由 `tools/check_ship_parity.py` 守着：

```
[OK   ] look_ui.c       6410 B shipped bytes identical
[OK   ] look_menu.c     1004 B shipped bytes identical
```

它比的是 `.text` + `.rodata` + `.data`。**`.rodata` 必须算进去**：
颜色表（`C_MUTED` 那些）在只读数据段，只比代码段会漏掉「有人在这里调了个 alpha」，
而这个脚本的第一版正好漏过。

### 4. 场景 → 画面

`sim_sony.c` 把所有控件的最终几何序列化成 JSON：

```json
{"nodes":[{"k":1,"x":4,"y":74,"w":144,"h":58,"c":[0,0,0,77]},
          {"k":2,"x":18,"y":91,"w":122,"h":24,"t":"ST 标准"}, ...]}
```

`sim/server.py` 把它交给浏览器，`sim.html` 用 canvas 画（含真机外框、
扫描线、眩光）。所以你在页面上看到的布局**不是前端硬编码的**，
而是 C 侧绘制代码吐出来的实际结果 —— 版式一改，画面立刻跟着变。

---

## 三、两边各自管什么

| 事项 | 主项目 | 本仓库 |
|---|---|---|
| 浮层绘制与命中判定 | ✅ 实现 | 消费 |
| 状态机（长按/翻页/强度） | ✅ 实现 | 消费 |
| 注入器、loader、开机脚本 | ✅ | ❌ |
| `zvc_fl4.ko` 成像 | ✅ | ❌ |
| 出货 `.so` 构建 | ✅ | ❌ |
| 桌面预览 | ❌ | ✅ |
| 版式/时序自动回归 | ❌ | ✅（6 套） |
| 任意 `.cube` LUT 预览 | ❌ | ✅ |

**分工的关键**：主项目负责"能不能在相机上跑"，本仓库负责"跑起来好不好用"。

---

## 四、典型工作流

### 改版式（最常见）

```bash
# 1. 在主项目里改
cd ../A7C滤镜
vim src/look_menu.h          # 调行高、按钮位置

# 2. 同步过来
cd "../α7C LOOK Picker 主机仿真器"
python tools/sync_overlay.py --from ../A7C滤镜 --allow-dirty

# 3. 重建 + 看
python sim/build.py --force
python sim/server.py 8899 --open

# 4. 回归
python sim/scenarios.py
python tools/check_ui_layout.py
```

一轮**十秒**，而不是「打包 → 推相机 → 拔电池 → 拍一张」的十几分钟。

### 只想知道某版长什么样（不 clone 主项目）

```bash
python tools/sync_overlay.py --from-url \
  https://raw.githubusercontent.com/harrisonzhenghanyu-web/a7c-look-picker/v2.0/src
python sim/build.py --force
```

### 上游改了标签文案

真实例子：主项目把 `关` / `原` 改成了 `离开` / `原色`（双字标签，56 px 键内要挤下）。

同步后 `sim/scenarios.py` **立刻红了**，因为测试当时按文字找按钮。
修法不是改测试的字符串，而是改成**按位置**找（右上角那个是离开、它左边那个是原色）——
文案是 copy，会变；位置是契约。

```python
# sim/scenarios.py
def corner_keys(s):
    """两个顶栏键，按位置定位，不按文字。"""
```

这条经验写进了 CONTRIBUTING：**测试不要绑文案**。

---

## 五、本仓库永远不会做的事

为了两个项目不互相污染，这里明确划死：

| 不做 | 原因 |
|---|---|
| 不复制 `vendor/zvc_fl4.ko` | 那是成像模块，拷进来会让人以为能刷机 |
| 不复制 `native_ui_load_*.c` | 注入器与桌面仿真无关，且增加风险面 |
| 不复制 `dist/*.so` | 出货产物，与源码容易不同步 |
| **不修改 `overlay/`** | 它是主项目的副本。要改就去主项目改，回来同步 |
| 不连接相机 | 见 [SECURITY.md](SECURITY.md) |

最后一条最重要：**`overlay/` 是只读的**。如果你觉得浮层哪里不对，
去主项目改，然后同步过来 —— 不要在这里打补丁，否则副本和真机就分叉了。

---

## 六、给想用这套办法做别的机型的人

这套结构可以复制到别的索尼机型（A6400、ZV-E10、A7C II…），要点只有三条：

1. **找到那份机型对应的浮层源码**，原样放进 `overlay/`
2. **把那 21 个 `_ZN…` 符号名换掉**（不同固件版本的 ABI 不同，写在
   `resolve()` 里），其余替身逻辑通用
3. **版式常量来自该机型的 `look_menu.h`**，仿真器不用改

难点在第 2 步：符号名是逆出来的，没有文档。本仓库的
`sim/sim_sony.c` 只能给你一个骨架，不能给你别的机型的 ABI。
