# sim/ —— 主机仿真器

把主项目的 `src/look_ui.c` + `src/look_menu.c` **原样**编成 x86-64 Windows DLL，
只把「相机提供的东西」换成替身。状态机、命中判定、绘制代码全跑真的。

## 跑起来

```bash
python sim/build.py                        # 编 sim/build/a7c_sim.dll
python sim/server.py 8900 --open           # 打开 http://127.0.0.1:8900
```

Windows 双击仓库根目录的 `run_sim.cmd` 也行（缺 DLL 会自动编译）。

> **那个控制台窗口就是服务器本身，关掉它页面就打不开了。**

## 源码从哪来

`build.py` 优先直接编译主项目，找不到才用 `overlay/` 副本：

```
python sim/build.py --from ../A7C滤镜      # 或用 A7C_UPSTREAM 环境变量
python sim/build.py                        # 自动找；找不到就用 overlay/
```

每次都会打印实际用了哪份源码。**"我改的东西没生效"几乎总是因为编的是另一份。**

主项目 `src/look_ui.c` 本身已包含全部 `#ifdef A7C_SIM` 块，所以直编无需复制，
也就不存在副本漂移。`overlay/` 只在没有主项目时兜底（CI、裸 clone）。

## 相机上真有的东西，这里是什么

| 相机上真实存在 | 仿真器里的替身 | 在哪 |
|---|---|---|
| Sony SDK 的 21 个 `_ZN…` 符号 | 真实现：每个控件记住自己的几何、颜色、文字 | `sim_sony.c` |
| `write(0x7E5D, …)` 进 `zvc_fl4.ko` | 记录槽位 + 强度字，不执行 | `sim_kernel_apply()` |
| `dlopen` 桩触发的那次 tick | 驱动按虚拟时钟调 `onAnimate` 槽位 | `sim_tick()` |
| 实体 MENU 键 | `GetEventStatus` 返回可设的开/关 | `sim_set_menu()` |
| 触摸面板 | `getMousePosInFramebuffer` 返回注入坐标 | `sim_set_touch()` |
| `zvc_fl4.ko` 的 LUT 采样 | 18 档基础色阶 + 五项微调曲线（近似） | `grade.py` |
| 实时取景画面 | 静物底图 + 手持微抖 + 扫描线/眩光 | `render.py` |

## 微调五项会改画面

`微调` 模式下拖的那五条（对比度 / 饱和度 / 高光 / 阴影 / 淡出）不只进 packed 字，
也真的作用在预览上：页面按 `adj=c,s,h,sh,f` 重新取图，服务端用 `grade.adjust()` 套曲线。

`grade.py` 里每条曲线的**范围**来自内核（`zvc_adjust_valid`：前四项 -9..+9，`fade` 0..9），
但**每格多大幅度**是仿真器自己调的，不是量出来的 —— 同 `RISKS.md` 说的"方向对、量不对"。

## 自检

```bash
python sim/scenarios.py       # 16 条：版式、命中、时序
python sim/check_grade.py     # 18 档成像
python sim/check_slider.py    # 端到端：强度真的改画面
python sim/check_lut.py       # .cube 正确性
python sim/check_page.py      # 浏览器冒烟（需 playwright + 已启动的服务端）
```

`check_page.py` 单独跑时必须先起服务端，并且**确认那个端口是这份代码在服务**：

```bash
python sim/server.py 8902 &
python sim/check_page.py 8902
```

这个仓库默认 8900，主项目那套默认 8899，两边不会抢。同一端口上跑两份 checkout 时，第二个会静默连到第一个。

## 不在这里的东西

- `tools/check_kernel_facts.py` —— 反汇编 `zvc_adjust_valid` 得到上表那些范围，在主项目里
- 更详细的真机映射与限制清单 —— 主项目 `sim/README.md`
- 注入器、`.ko`、`dist/*.so` —— 那些属于主项目，且风险远大于本仓库

## 许可

PolyForm Noncommercial 1.0.0，禁止商业使用。见 `LICENSE` / `NOTICE.md`。
