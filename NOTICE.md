# 许可与致谢

## 本项目许可

**PolyForm Noncommercial License 1.0.0**

- ✅ 个人学习、研究、非商业使用：免费
- ✅ 修改、分发（需附带同一许可与 `Required Notice`）
- ❌ **任何形式的商业使用**：禁止
- ❌ 商业倒卖、打包收费、代刷牟利、去除署名后搬运：明确禁止

完整条款见 [`LICENSE`](LICENSE)。

简短说明：这条许可**不是** OSI 认可的开源许可，它属于「source-available」。
选它的原因见下面对上游的说明 —— 本仓库的浮层源码派生自同样采用此许可的项目，
许可必须保持兼容。如果你需要一个真正 OSI 开源的仿真器框架，
可以只取本仓库的 `sim/` 部分（那部分是独立实现），但请先阅读下面的边界说明。

---

## 代码来源

### `sim/` —— 本仓库原创

仿真器层（假 SDK、HTTP 服务、前端、色阶、.cube 解析、全部自检脚本）
是本项目自己写的，**没有复制任何第三方仿真器。**

它替换的 21 个 `_ZN…` 符号名来自对公开固件 ABI 的引用，
这些名字出现在 `overlay/look_ui.c` 的 `resolve()` 里，属于互操作所必需的标识符，
不是从任何模拟器项目抄来的实现。

### 主项目

本仓库配套的机内浮层项目：

**a7c-look-picker**
- https://github.com/harrisonzhenghanyu-web/a7c-look-picker
- 版权归其贡献者，授权同上（PolyForm Noncommercial 1.0.0）

`overlay/` 下的三个文件是该项目的 `src/look_ui.c`、`src/look_menu.c`、
`src/look_menu.h` 的副本，由 `tools/sync_overlay.py` 同步，
来源 commit 与文件摘要记录在 `overlay/PROVENANCE.txt`。

### `overlay/` —— 派生自上游

`overlay/look_ui.c`、`overlay/look_menu.c`、`overlay/look_menu.h`
来自 α7C LOOK Picker 主项目，而该项目的注入机制派生自：

**A6400 Extra-Menu**
- https://github.com/PCIEARIA/A6400-Extra-Menu
- Required Notice: Copyright 2026 A6400 Extra-Menu contributors
- 许可：PolyForm Noncommercial 1.0.0

本仓库对其改动：仅在上游浮层源码中加入五处 `#ifdef A7C_SIM` 替换块
（`dlsym` → 替身符号表、`svc #0` → 记录函数、时钟 → 虚拟时钟、`aapcs` 调用约定、
`sim_hal.h` 注入）以及文件末尾一处只读导出函数。
**不带 `-DA7C_SIM` 编译时这些改动全部消失** ——
`tools/check_ship_parity.py` 用 ARM 工具链编译两边，要求产出的字节完全相同。

### 关于再上游的许可（需要主项目核对）

本仓库**不包含**成像侧的任何代码（没有 `vendor/zvc_fl4.ko`、
没有 `zvc_all_sel1.elf`、没有 `dist/`），所以它们的许可在这里不构成分发义务。

但核实过程中发现一处对不上，留给主项目处理：

| 项目 | 主项目 `NOTICE` 记为 | 实际（2026-12 核实） |
|---|---|---|
| ZV-E10-Custom-LUT | MIT | **GPL-3.0**（`LICENSE` 为 GNU GPL v3；仅 `licenses/` 下 Sony-PMCA-RE、zv-e10-toolkit 两个组件是 MIT） |

这不是本仓库能修的事，只是不该把未核实的许可写进文档。
GPL-3.0 是 copyleft，与 PolyForm Noncommercial 不兼容 ——
如果主项目确实分发了该项目的 `zvc_fl4.ko`，需要重新确认授权方式。

### 未包含的内容

以下内容**不在**本仓库，也不应被期待在这里找到：

- Sony 的任何固件、二进制、共享库、证书
- `zvc_fl4.ko`（内核模块）
- `zvc_all_sel1.elf`（look 目录/曲线装载器）
- `a7c-look-guard.elf`（注入器）
- `dist/a7c-look-ui2.so`（出货产物）

需要这些请去主项目，并自行评估那里的风险 —— **那些风险远大于本仓库。**

---

## 致谢

完整的上游致谢见 [ACKNOWLEDGEMENTS.md](ACKNOWLEDGEMENTS.md)。

## 第三方依赖

| 依赖 | 许可 | 用途 |
|---|---|---|
| [Pillow](https://python-pillow.org/) | MIT-CMU | 图片解码/编码、渲染 |
| [zig](https://ziglang.org/)（可选） | MIT | 把浮层源码编成 host DLL |
| [Playwright](https://playwright.dev/)（可选） | Apache-2.0 | 浏览器端到端自检 |

`assets/viewfinder.jpg` 与 `assets/screenshots/*.png` 是**程序生成**的
（`sim/render.py` 用 PIL 画的静物），不含任何第三方照片或素材。

`lut/velvia_demo.cube` 与 `lut/identity.cube` 同样是程序生成，
仅用于演示与自检。

---

## 商标

Sony、α7C、ILCE-7C、BIONZ 是索尼公司的商标。
本项目与索尼公司**没有任何关联**，也未获其授权、认可或支持。
名称与符号的使用仅用于**描述兼容性**，属于合理使用范畴。

`GEN_Panel`、`GEN_Label`、`ux::wgtsys` 等符号名出现在源码中，
是因为浮层需要与相机固件的 ABI 互操作。所有权归原厂。

---

## 免责

本项目按「现状」提供，不附带任何明示或暗示的担保，包括但不限于
适销性、特定用途适用性和非侵权担保。

在任何情况下，作者或版权持有人均不对任何索赔、损害或其他责任负责，
无论是在合同诉讼、侵权行为或其他方面，由本项目或本项目的使用
或其他交易引起、产生或与之相关。

**特别提示**：本仓库不能部署到相机。配套的机内项目涉及固件注入与内核模块，
存在使相机变砖的风险，那些风险与本仓库无关，需自行承担。
