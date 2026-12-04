# α7C LOOK Picker 的开发工作台

> **产品在这里 → [@harrisonzhenghanyu-web/a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)**
>
> 这个仓库是为了那个项目而存在的。里面跑的是 [@harrisonzhenghanyu-web](https://github.com/harrisonzhenghanyu-web)
> 写的浮层代码，功劳是他的；这里只负责给它换一个能在电脑上跑的环境。

## 这是什么

一个**在电脑上点 α7C 机内浮层**的工具。

不用插相机、不用装机、不用拔电池，浏览器里点开就能试：
换 look、翻页、拖强度、看版式、跑回归。

<p align="center">
  <img src="assets/screenshots/16-full.png" width="100%" alt="模拟器整页界面：左边是相机屏幕，右边是操作台">
  <br>
  <sub><b>这就是模拟器本身</b> —— 左边是相机屏幕（连外框、扫描线、眩光都画了），
  右边是操作台；此刻正在用第 11 档 NostalgicNeg，橙条是当前选中</sub>
</p>

## 一条链路看明白

<p align="center">
  <img src="assets/pipeline.png" width="900" alt="链路图：同一份源码，一条进相机，一条留在电脑上">
</p>

**同一份浮层源码，两条编译路径。** 上面那条进相机，下面那条留在电脑上。

关键在下面那条：`sim/sim_sony.c` 把 21 个索尼 SDK 符号和 `write(0x7E5D,…)`
内核通道换成替身，于是 `look_ui.c` 编出来照常跑 —— **浮层不知道自己不在相机上。**

所以你在页面上点到的版式、命中判定、交互时序，都是真机的。

## 能干什么

| 能力 | 说明 |
|---|---|
| **点真的** | 单击选 look、翻页、拖强度、按 `原色` / `离开` / `微调` —— 走的是 C 侧真逻辑 |
| **看真的** | 布局不是前端重画的：C 代码把每个控件的位置/颜色/文字吐成 JSON，前端照着画 |
| **换自己的图** | 加载任意 JPG/PNG，18 档全部按你的照片重新出图 |
| **用真 LUT** | `.cube` 按槽号丢进 `lut/`，那一档就用真正的 3D LUT（三线性插值） |
| **微调看得见** | 对比度 / 饱和度 / 高光 / 阴影 / 淡出五条真的改画面，不只是下发数字（幅度是近似，见 RISKS） |
| **跑回归** | 7 套自检，版式/时序/成像/字节一致性都能断言 |

### 界面分三块

<p align="center">
  <img src="assets/screenshots/14-no-look.png" width="820" alt="界面分三块：左边相机屏幕、右上操作、右下状态">
</p>

| 区域 | 是什么 |
|---|---|
| **左边** | 相机屏幕。浮层、取景、底栏强度条都在这里，看得见也点得动。底栏左侧 `3/4` 是页码，旁边 `微调` 切到五项单独调节（对比度 / 饱和度 / 高光 / 阴影 / 褪色） |
| **右上「操作」** | 四个键：`半按快门` → `轻触屏幕` → `长按 MENU`，以及 `重启`。下面是操作顺序清单，做完一项就打个勾 |
| **右下** | 取景图片（换成自己的照片）、当前 look 的状态（槽位/强度/下发次数/打包字） |

上面这张是**刚打开、还没选 look** 的样子。底部那条橙色提示不是报错，是在解释：
槽位是 0 的时候，滑块下发的是"槽位 0 + 强度"，本来就没有可调的东西。
**先点左边列表里的一行，再拖滑块。**

### 几种状态

<table>
<tr>
<td width="50%"><img src="assets/screenshots/11-picked.png" alt="选中 Velvia，左栏橙条标记当前档"><br><sub>选中一档：橙条标记当前，底栏显示强度</sub></td>
<td width="50%"><img src="assets/screenshots/12-lastpage.png" alt="末页只有 3 档，未用的行收成 0×0"><br><sub>末页只有 3 档，未用的行直接收起</sub></td>
</tr>
<tr>
<td colspan="2"><img src="assets/screenshots/04-strength.png" alt="同一张图在强度 1/5/10 下的差别"><br><sub>强度 1 / 5 / 10：25% → 58% → 100% 混合</sub></td>
</tr>
</table>

## 跑起来

```bash
python -m pip install pillow
python -m pip install ziglang     # 编 DLL 需要 C 编译器，zig 最省事
python sim/build.py
python sim/server.py 8900 --open
```

Windows 双击 `run_sim.cmd` 也行，它会自己检查依赖。

**编的是主项目的源码。** `sim/build.py` 找到 `../A7C滤镜` 就直接编它的 `src/`，
只有找不到时才退回 `overlay/` 副本：

```bash
python sim/build.py --from ../A7C滤镜     # 或设 A7C_UPSTREAM
```

每次都会打印实际用了哪份。改浮层时这一行能省掉半小时。

### 操作顺序不能跳

1. **等开机走完** —— 这期间按 MENU 会冻屏，是 A7C-006 的真实故障
2. **半按快门** —— 触摸面板才醒
3. **轻触屏幕一次** —— 触发 `dlopen`，浮层才挂得上
4. **长按 MENU 2 秒** —— 浮层打开

后两条是固件行为，不是插件的毛病。页面右侧有提示条告诉你现在该点哪儿，
清单里做完一项就打勾：

<p align="center">
  <img src="assets/screenshots/15-gate.png" width="100%" alt="开机后未点火：提示条要求先半按快门">
  <br>
  <sub>还没点火时的样子：清单停在第 1–2 步，<code>长按 MENU</code> 按了也没用</sub>
</p>

## 三个必须知道的坑

| 坑 | 说明 |
|---|---|
| **颜色是近似** | 18 套色阶按名字手调，方向对、数值不精确。要准就自己给 `.cube` |
| **不能装进相机** | 这里没有 `.ko`、没有 payload、没有注入器。拿它刷机不会有任何效果 |
| **插着 USB 看不到变化** | 真机进 service mode 会挂起取景：点选生效、画面不刷新，**拔线**才看得到。这不是插件坏了 |

## 自检

```bash
python sim/scenarios.py            # 16 条：版式、命中、时序
python sim/check_grade.py          # 18 档成像
python sim/check_slider.py         # 端到端：强度真的改画面
python sim/check_lut.py            # .cube 正确性
python sim/check_page.py           # 浏览器冒烟
python tools/check_ui_layout.py    # 布局常量
python tools/check_ship_parity.py  # 出货字节一致性
```

最后一条值得单独说：它用主项目 `src/build_look_ui.py` 的编译参数编 `overlay/`，
再跟主项目 `build/*.o` 逐字节比对 —— 那是真正被打进 `.so` 的目标文件：

```
[OK   ] look_ui.c       15884 B object identical to the shipped one
[OK   ] look_menu.c      5172 B object identical to the shipped one
```

**这是"跑真代码"这句话的凭证。** 在这里偷改一个颜色值，它会直接指名
`.rodata.C_ACCENT` 的第几个字节。

（早期版本用 `-O2 -marm` 自造构建，比对的是从不存在的产物；结论对，证据不对。）

## 会写代码的话

`overlay/` 是**只读副本**。改浮层去主项目，然后：

```bash
python tools/sync_overlay.py --from ../A7C滤镜
```

规则见 [CONTRIBUTING.md](CONTRIBUTING.md)，衔接细节见 [UPSTREAM.md](UPSTREAM.md)。

## 安全与风险

- **不碰相机**：没有 USB、没有 PMCA、没有固件读写，可 grep 核查 → [SECURITY.md](SECURITY.md)
- **不联网**：只监听 `127.0.0.1`，页面零外部资源
- **看不到什么**：真机观感、内核是否接受、拖动跟手、颜色一致性 → [RISKS.md](RISKS.md)

## 致谢

绘制代码、命中判定、状态机，全部来自
**[@harrisonzhenghanyu-web](https://github.com/harrisonzhenghanyu-web)** 的
[a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)。

再往上游：成像协议来自 [@dino2048](https://github.com/dino2048) 的
[ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT)，
注入机制来自 [@PCIEARIA](https://github.com/PCIEARIA) 的
[A6400-Extra-Menu](https://github.com/PCIEARIA/A6400-Extra-Menu)。

这些东西没有一件是官方文档教的，每一条背后都是有人拿自己的相机当试验品。

详见 [ACKNOWLEDGEMENTS.md](ACKNOWLEDGEMENTS.md)。

## 许可

PolyForm Noncommercial 1.0.0，与上游浮层代码保持一致，禁止商业使用。
详见 [LICENSE](LICENSE) / [NOTICE.md](NOTICE.md)。

Sony、α7C、BIONZ 是索尼商标。本项目与索尼公司无任何关联。
