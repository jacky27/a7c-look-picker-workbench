# 与主项目的关系

这个仓库是 [@harrisonzhenghanyu-web](https://github.com/harrisonzhenghanyu-web) 的
[a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker) 的桌面工具。
主项目负责装进相机，这里负责在电脑上先看到它。

## 一份源码，不是两份

**本仓库不存浮层源码。** 主项目的 `src/look_ui.c` 自己带着全部 `#ifdef A7C_SIM` 块，
所以它可以直接编成仿真 DLL：

```bash
python sim/build.py --from ../A7C滤镜     # 或设 A7C_UPSTREAM
python sim/build.py                        # 自动找同级目录
```

改完主项目源码，`build.py --force` 立刻反映出来，中间没有"同步"这一步。

### 为什么删掉了副本

以前 `overlay/` 存着三个文件的副本，配一套 `sync_overlay.py` + `PROVENANCE.txt` +
字节比对。这套机制存在的**唯一目的是发现副本过期** —— 而它在一天之内过期了三次：
主项目改 `look_menu.c`、改 `look_ui.c`、删 mock 依赖，每次副本都落后，
每次都要人记得同步。

比对确实抓到了每一次（`check_ship_parity` 精确到 `.rodata.C_ACCENT` 的第 2 个字节），
但"能发现副本坏了"不如"不存在副本"。删掉之后是零漂移，代价是**本仓库不再自包含**：
没有主项目在旁边（也没设 `A7C_UPSTREAM`）时，编译和检查都会明确报错。

同一条思路也应用到布局检查：`tools/check_ui_layout.py` 不再是自己的一份拷贝，
而是直接调用主项目里那个。原来那份要在每次同步时把 `src/` 改写成 `overlay/`，
上游一挪行号，改写规则就静默失效，然后拿旧文件报了个假通过。

**不复制**：注入器、`vendor/zvc_fl4.ko`、`boot/`、`dist/*.so`。
仿真器用不到，混进来会让人误以为这里能刷机。

## 仿真器怎么用那些代码

**原样编译**：`zig cc -DA7C_SIM`，一行逻辑都不重写，编的就是主项目 `src/` 本身。

**只换掉相机提供的东西**（`sim/sim_sony.c`）：

| 相机上 | 这里 |
|---|---|
| 21 个索尼 SDK 符号 | 真实现：每个控件记住自己的几何、颜色、文字 |
| `write(0x7E5D, …)` | 只记录，不执行 |
| `dlopen` 桩的 tick | 虚拟时钟 |
| 实体 MENU / 触摸屏 | 可注入的开关与坐标 |

**改动只有五处 `#ifdef A7C_SIM`**（`dlsym` / `svc #0` / 时钟 / `aapcs` 约定 /
`sim_hal.h`）+ 末尾一处只读导出。**不带这个宏编译时全部消失**，
编出来的字节与主项目完全一致。

**场景 → 画面**：C 侧把所有控件的几何序列化成 JSON，前端用 canvas 画。
所以页面布局不是前端硬编码的，版式一改画面立刻跟着变。

## 两条命令守住"出货没撒谎"

```bash
python tools/check_ship_parity.py   # build/*.o 是不是当前 src/ 编出来的
python tools/check_ui_layout.py     # 版式常量自洽（直接跑主项目的检查器）
```

第一条防的是一个很隐蔽的状态：改了 `src/` 却没重跑 `build_look_ui.py`。
这时 `build/a7c-look-ui2.so` 是旧的，装进相机就是旧浮层，而源码树看起来是新的 ——
除了这条检查，没有别的东西会发现。

## 改版式的循环

```bash
cd ../A7C滤镜 && vim src/look_menu.h        # 1. 在主项目改
cd "../α7C LOOK Picker 主机仿真器"
python sim/build.py --force                  # 2. 重建（直接编主项目源码）
python sim/server.py 8900 --open             # 3. 看
python sim/scenarios.py                      # 4. 回归
```

没有第 5 步"同步"，因为不存在第二份文件。

## 一个真实教训

上游把角键从 `关`/`原` 改成 `离开`/`原色` 之后，`scenarios.py` 立刻红了三条 ——
测试当时按**文字**找按钮。

修法不是改字符串（下次改文案还会红），而是**按位置**找：
顶栏 y<70 且 x>150 的两个键，右=离开、左=原色。

**文案是 copy，会变；位置是契约。**

## 想移植到别的机型

三条要点：① 把该机型的浮层源码放在主项目位置（或 `--from` 指过去）
② 换掉那 21 个 `_ZN…` 符号名（不同固件 ABI 不同，写在 `resolve()` 里）
③ 版式常量来自该机型的 `look_menu.h`，仿真器不用改。

难点在 ②：符号名是逆出来的，没有文档。这里只给骨架，给不了别的机型的 ABI。
