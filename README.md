# α7C LOOK Picker 主机仿真器

在电脑上点索尼 α7C 的 LOOK 菜单，不用刷机。

改浮层版式时，原本每看一次效果都要：装机 → 半按快门 → 长按 MENU → 拔电池。
这个项目把那一圈压缩成一次页面刷新。

---

## 这是什么

一个跑在浏览器里的仿真器。它**编译相机浮层源码本身**，而不是照着截图重画界面。

`sim/sim_sony.c` 把索尼 SDK 的 21 个符号和内核通道换成替身，于是 `look_ui.c`
原样编出来就能在电脑上跑——浮层不知道自己不在相机上。

所以你在页面上点到的版式、命中判定、交互时序都是真机的。改一行 C 常量，
画面立刻跟着变，前端只是画布。

> **这个仓库装不进相机。**
> 里面没有内核模块、没有 payload、没有注入器、没有固件补丁。
> 拿它刷机不会有任何效果，也不可能变砖——它从不与相机通信。

<p align="center">
  <img src="assets/screenshots/04-picked.png" width="100%" alt="模拟器整页：左边相机屏幕，右边操作台">
</p>

---

## 怎么跑

**1. 装依赖**

```bash
python -m pip install -r requirements.txt   # 只要 Pillow
```

**2. 准备浮层源码**

这个仓库不含浮层源码，需要主项目在旁边（含 `src/look_ui.c`）：

```bash
python sim/build.py --set-from ../a7c-look-picker   # 存一次，以后不用再传
python sim/build.py --show-from                     # 检查配的是哪
```

编译需要 C 编译器，最省事的是 `pip install ziglang`。

**3. 启动**

```bash
python sim/dev.py
```

浏览器打开 `http://127.0.0.1:8900/`。

`dev.py` 会自动停旧实例 → 重建 → 起新实例，有标签页就不重复开。

---

## 常用命令

| 命令 | 作用 |
|---|---|
| `python sim/dev.py` | 重建并重启（源码没变就跳过编译） |
| `python sim/dev.py --force` | 强制重建 |
| `python sim/dev.py --stop` | 停掉占用端口的实例 |
| `python sim/server.py 8901` | 换个端口跑 |
| `python sim/build.py --show-from` | 查看当前用的源码路径 |

---

## 目录

```
sim/
  sim.html          前端画布
  server.py         HTTP 服务（只监听 127.0.0.1，无鉴权）
  sim_sony.c        索尼 SDK 替身，把浮层接到电脑上
  build.py          编译浮层源码为宿主库
  dev.py            一键重建重启
  render.py         渲染
  grade.py          调色 / LUT
  plates/           三张内置底图
  scenarios.py      场景自测
tools/
  check_ui_layout.py   版式检查
  check_ship_parity.py 构建产物一致性检查
  shots.py             截图
lut/                示例 LUT
assets/             截图
```

---

## 说明

- 服务只监听 `127.0.0.1`，不联网、不写相机
- 浮层绘制代码、命中判定与状态机来自 [harrisonzhenghanyu-web/a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)
- 许可：**PolyForm Noncommercial 1.0.0，禁止商用**，见 [LICENSE](LICENSE)
