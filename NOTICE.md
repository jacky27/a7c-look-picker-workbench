# 许可与来源

## 本项目许可

**PolyForm Noncommercial License 1.0.0**

- ✅ 个人学习、研究、非商业使用
- ✅ 修改、分发（需附带同一许可）
- ❌ **任何商业使用**

完整条款见 [LICENSE](LICENSE)。这条许可**不是** OSI 开源，
属于 "source-available"。沿用它的理由：本仓库是围绕该浮层写的仿真层，
编译时直接读取主项目的浮层源码，属于为其服务的衍生工作 ——
用同一许可可以避免两边授权混用。

## 代码来源

### 浮层源码 —— 不随本仓库分发

浮层（`look_ui.c` / `look_menu.c` / `look_menu.h`）来自
[@harrisonzhenghanyu-web](https://github.com/harrisonzhenghanyu-web) 的
[a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)。

**本仓库不再包含这些文件的副本。** `sim/build.py` 在构建时直接读取主项目的
`src/`（`--from` 或 `A7C_UPSTREAM` 指定）。因此：

- 本仓库不重新分发上游源码，只分发读取它的工具
- 上游源码的授权、归属与改动记录以主项目为准

主项目的注入机制派生自
[@PCIEARIA](https://github.com/PCIEARIA) 的
[A6400-Extra-Menu](https://github.com/PCIEARIA/A6400-Extra-Menu)
（PolyForm Noncommercial 1.0.0，Required Notice: Copyright 2026 A6400 Extra-Menu contributors）。

**`#ifdef A7C_SIM` 那套改动属于主项目**：五处替换块
（`dlsym` / `svc #0` / 时钟 / `aapcs` 约定 / `sim_hal.h`）+ 末尾一处只读导出。
它们在主项目的 `src/` 里，不带 `-DA7C_SIM` 编译时全部消失。

### `sim/` `tools/` —— 本仓库原创

仿真器层（假 SDK、HTTP 服务、前端、色阶、`.cube` 解析、自检脚本）是本仓库写的。
它替换的 21 个 `_ZN…` 符号名来自对公开固件 ABI 的引用，属互操作所必需。

`tools/check_ui_layout.py` 不是原创：它调用主项目的同名检查器，见文件头说明。

## 未包含的内容

以下**不在**本仓库，也别期待在这里找到：
Sony 固件/二进制/证书、`zvc_fl4.ko`、`zvc_all_sel1.elf`、
`a7c-look-guard.elf`、`dist/a7c-look-ui2.so`。

需要这些去主项目，并自行评估那里的风险 —— **那些远大于本仓库。**

## 一个需要主项目核对的许可问题

| 项目 | 主项目 `NOTICE` 记为 | 实际（2026-12 核实） |
|---|---|---|
| [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) | MIT | **GPL-3.0** |

该仓库 `LICENSE` 全文是 GNU GPL v3，仅 `licenses/` 下
Sony-PMCA-RE、zv-e10-toolkit 两个组件是 MIT。

本仓库**不受影响**（不含该项目任何代码）。但如果主项目分发了从它移植的
`zvc_fl4.ko`，授权方式需重新确认 —— **GPL-3.0 是 copyleft，与 PolyForm Noncommercial 不兼容**。

## 第三方依赖

| 依赖 | 许可 | 用途 |
|---|---|---|
| [Pillow](https://python-pillow.org/) | MIT-CMU | 图片、渲染 |
| [zig](https://ziglang.org/)（可选） | MIT | 编 host DLL |
| [Playwright](https://playwright.dev/)（可选） | Apache-2.0 | 浏览器自检 |

`assets/` 里的样片与截图全部**程序生成**（`sim/render.py` 用 PIL 画的静物），
不含第三方素材。`lut/` 里的 `.cube` 同理。

## 商标与免责

### 与索尼无关

Sony、α7C、ILCE-7C、BIONZ 是索尼公司商标。
本项目与索尼公司**没有任何关联**，也未获其授权、认可或支持。

### 本仓库不能装进相机

本仓库是**电脑上的仿真器**，不含固件、`.ko`、payload、注入器或任何与相机通信的代码，
也不提供获取它们的方法。拿它刷机不会有任何效果。

配套的机内项目（固件注入与内核模块）**存在变砖风险**，那些风险与本仓库无关，需自行承担。

### 署名要求

依据上方许可条款，任何个人或组织在引用、Fork、二次开发、搬运或分发本项目
（含源码、文档、截图或编译产物）时，**必须在显眼位置注明本仓库链接与出处**，
并完整保留 `LICENSE`、本文件与 `ACKNOWLEDGEMENTS.md`。

特别地：**不要把这个仿真器描述成能装进相机的东西**，这会误导他人去刷机。

### 免责

本项目按「现状」提供，不附带任何明示或暗示的担保，包括但不限于适销性与特定用途适用性。
因使用本项目造成的设备损坏、数据丢失、保修失效或其他损失，作者不承担责任。
颜色与成像结果为近似，不代表相机直出效果，不可用于色彩验收。
