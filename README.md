# α7C LOOK Picker 的开发工作台

> **产品在这里 → [@harrisonzhenghanyu-web/a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)**
>
> 这个仓库是为了那个项目而存在的。里面跑的是 [@harrisonzhenghanyu-web](https://github.com/harrisonzhenghanyu-web)
> 写的浮层代码，功劳是他的；这里只负责给它换一个能在电脑上跑的环境。

<p align="center">
  <img src="assets/screenshots/02-look-picked.png" width="620" alt="浮层：左栏 LOOK 列表、右上离开键、底栏强弱滑块">
</p>

## 为什么有这个东西

[a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker) 给索尼 α7C（FW 2.00）
加了一层原生浮层：长按 MENU 唤出，点一行换 look，18 档，不碰固件文件。**那是产品。**

麻烦在验证它。改一行版式，原本要：

```
改代码 → ARM 交叉编译 → 传文件 → 装钩子 → 拔电池 → 开机
      → 半按快门 → 轻触点火 → 长按 MENU → 拍一张 → 传回 → 看
```

**一轮十几分钟，其中十四分钟在等。** 这里把它变成十秒：

```
改代码 → python tools/sync_overlay.py → python sim/build.py --force → 刷新页面
```

## 它凭什么跑的是真代码

浮层要调索尼 SDK 和内核模块，电脑上都没有。所以 `sim/sim_sony.c` 提供替身：
21 个 SDK 符号按真行为实现，`write(0x7E5D,…)` 变成只记录、不执行。

同一份 `look_ui.c`：

- 带 `-DA7C_SIM` → 编成电脑上的 DLL，**浮层不知道自己不在相机上**
- 不带这个宏 → 编成相机上的 `.so`，**字节与主项目完全一致**

第二条不是修辞，是可验的：

```
$ python tools/check_ship_parity.py
[OK   ] look_ui.c       6410 B shipped bytes identical
[OK   ] look_menu.c     1004 B shipped bytes identical
```

比对 `.text` + `.rodata` + `.data`。在这里偷改一个颜色值，它会直接指到那个字节。

## 跑起来

```bash
python -m pip install pillow
python -m pip install ziglang     # 编 DLL 需要 C 编译器，zig 最省事
python sim/build.py
python sim/server.py 8899 --open
```

Windows 双击 `run_sim.cmd` 也行，它会自己检查依赖。

### 操作顺序不能跳

1. **等开机走完** —— 这期间按 MENU 会冻屏，是 A7C-006 的真实故障
2. **半按快门** —— 触摸面板才醒
3. **轻触屏幕一次** —— 触发 `dlopen`，浮层才挂得上
4. **长按 MENU 2 秒** —— 浮层打开

后两条是固件行为，不是插件的毛病。页面右侧有提示条告诉你现在该点哪儿。

### 换成自己的图 / 用真 LUT

- 右侧「取景图片」→ **＋ 加载自己的图片**，任意 JPG/PNG
- 想要真颜色：`.cube` 按槽号丢进 `lut/`（如 `lut/13.cube` = Velvia），
  再 `POST /lut/reload`。有文件的档位会显示「真 .cube 3D LUT」

## 三个必须知道的坑

| 坑 | 说明 |
|---|---|
| **颜色是近似** | `grade.py` 的 18 套色阶按名字手调，方向对、数值不精确。要准就自己给 `.cube` |
| **不能装进相机** | 这里没有 `.ko`、没有 payload、没有注入器。拿它刷机不会有任何效果 |
| **插着 USB 看不到变化** | service mode 挂起了取景。点选生效、画面不刷新，**拔线**才看得到 |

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

全绿再提交。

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
