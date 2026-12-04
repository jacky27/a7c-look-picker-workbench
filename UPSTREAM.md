# 与主项目的关系

这个仓库是 [@harrisonzhenghanyu-web](https://github.com/harrisonzhenghanyu-web) 的
[a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker) 的桌面工具。
主项目负责装进相机，这里负责在电脑上先看到它。

## 两种接线方式

### 直连主项目（推荐，日常开发用这个）

主项目的 `src/look_ui.c` 自己就带着全部 `#ifdef A7C_SIM` 块，所以它**能直接编成仿真 DLL**，
一个字节都不用复制：

```bash
python sim/build.py --from ../A7C滤镜     # 或设 A7C_UPSTREAM
```

零副本 = 零漂移。改完主项目源码，直接 `build.py --force` 就能看到，中间没有"同步"这一步。

版本对不上、`overlay/` 落后、`PROVENANCE.txt` 记的是脏树 —— 这些问题在直连模式下都不存在，
因为不存在第二份文件。

### 副本兜底（没有主项目时）

```
主项目                             本仓库
src/look_ui.c          ──copy──▶  overlay/look_ui.c      绘制
src/look_menu.c        ──copy──▶  overlay/look_menu.c    状态机
src/look_menu.h        ──copy──▶  overlay/look_menu.h    几何常量
```

用于裸 clone、CI、或者只想看某一版的界面而不想 clone 主项目。
`build.py` 找不到主项目时自动用它，并打印 `overlay copy`。

**不复制**：注入器、`vendor/zvc_fl4.ko`、`boot/`、`dist/*.so`。
仿真器用不到，混进来会让人误以为这里能刷机。

## 副本会过期，所以有工具

```bash
python tools/sync_overlay.py --check                          # 有漂移 exit 1
python tools/sync_overlay.py --from ../A7C滤镜                  # 同步
python tools/sync_overlay.py --from-url https://raw.githubusercontent.com/harrisonzhenghanyu-web/a7c-look-picker/v2.0/src
```

| 机制 | 为什么 |
|---|---|
| 默认拒绝脏工作树 | 否则副本对应不到任何 commit，别人无法复现。确实要拷加 `--allow-dirty` |
| 写 `overlay/PROVENANCE.txt` | 记来源 commit + 每个文件摘要 |
| `--from-url` | 不必 clone 主项目也能看某版长什么样 |

**只在直连用不上、必须用副本时才需要这一节。** 此时 `--check` 报
"uncommitted changes upstream" 是正常的 —— 它说的是主项目工作树脏
（`PROVENANCE.txt` 里也写着），不是副本坏了。真要比对内容，看
`check_ship_parity.py`：它比的是编译产物，不是文件摘要，脏工作树也照样能给出结论。

**别在这里改 `overlay/`。** 打了补丁，副本和真机就分叉，
而分叉没有任何东西会提醒你 —— 除非跑 `check_ship_parity.py`。

## 仿真器怎么用那些代码

**原样编译**：`zig cc -DA7C_SIM`，一行逻辑都不重写。直连模式下编的就是主项目 `src/` 本身。

**只换掉相机提供的东西**（`sim/sim_sony.c`）：

| 相机上 | 这里 |
|---|---|
| 21 个索尼 SDK 符号 | 真实现：每个控件记住自己的几何、颜色、文字 |
| `write(0x7E5D, …)` | 只记录，不执行 |
| `dlopen` 桩的 tick | 虚拟时钟 |
| 实体 MENU / 触摸屏 | 可注入的开关与坐标 |

**改动只有五处 `#ifdef A7C_SIM`**（`dlsym` / `svc #0` / 时钟 / `aapcs` 约定 /
`sim_hal.h`）+ 末尾一处只读导出。**不带这个宏编译时全部消失**，
编出来的字节与主项目完全一致 —— 这条由 `tools/check_ship_parity.py` 守着。

**场景 → 画面**：C 侧把所有控件的几何序列化成 JSON，前端用 canvas 画。
所以页面布局不是前端硬编码的，版式一改画面立刻跟着变。

## 改版式的循环

直连模式少一步 —— 没有"同步"：

```bash
cd ../A7C滤镜 && vim src/look_menu.h        # 1. 在主项目改
cd "../α7C LOOK Picker 主机仿真器"
python sim/build.py --force                  # 2. 重建（直接编主项目源码）
python sim/server.py 8900 --open             # 3. 看
python sim/scenarios.py                      # 4. 回归
```

用副本时要多一步，而且**只在发布自包含版本前需要**：

```bash
python tools/sync_overlay.py --from ../A7C滤镜 --allow-dirty   # 副本跟着主项目走
```

> 注意顺序：`sync_overlay.py` 会把主项目文件覆盖到 `overlay/`。
> 如果你刚在 `overlay/` 里手动改过什么，这一步会抹掉它 —— 那本来也不该改。

## 一个真实教训

上游把角键从 `关`/`原` 改成 `离开`/`原色` 之后，`scenarios.py` 立刻红了三条 ——
测试当时按**文字**找按钮。

修法不是改字符串（下次改文案还会红），而是**按位置**找：
顶栏 y<70 且 x>150 的两个键，右=离开、左=原色。

**文案是 copy，会变；位置是契约。**

## 想移植到别的机型

三条要点：① 找到该机型的浮层源码放进 `overlay/`
② 换掉那 21 个 `_ZN…` 符号名（不同固件 ABI 不同，写在 `resolve()` 里）
③ 版式常量来自该机型的 `look_menu.h`，仿真器不用改。

难点在 ②：符号名是逆出来的，没有文档。这里只给骨架，给不了别的机型的 ABI。
