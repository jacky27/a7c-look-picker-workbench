# 致谢

## 这个仓库存在的唯一理由

### [@harrisonzhenghanyu-web](https://github.com/harrisonzhenghanyu-web) —— [a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)

**没有他，这里所有代码都没有意义。**

他把原生浮层真的塞进了 α7C：画进相机的合成器、让电阻屏的触摸坐标对上控件、
在开机那 37 秒里找到能挂上去的时刻、还得保证用户拔电池能救回来。
这些没有一件是"照着文档写代码"能完成的。

**这个仓库里 100% 的绘制代码、命中判定、状态机，都是他写的。**
这里只换了个运行环境。功劳是他的；如果我的环境配错了、看起来像浮层的 bug，
那也是我的问题。

## 更上游

### [@dino2048](https://github.com/dino2048) —— [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT)

成像侧的起点：`FD_*` 控制协议、`zvc_pack_adjust` 的位布局、18 档目录与槽位命名。
浮层能"换 look"，是因为他先把内核通道趟通了。

### [@PCIEARIA](https://github.com/PCIEARIA) —— [A6400-Extra-Menu](https://github.com/PCIEARIA/A6400-Extra-Menu)

注入机制的来源。`native_ui_load_*.c`、`native_start.S` 那些
"把代码送进正在运行的相机进程"的东西是他先做出来的。

而且在他真的把菜单点出来之前，"给索尼相机加个浮层"听起来像痴人说梦。

### [@ivica00](https://github.com/ivica00)

BIONZ X 的 96 点 Gamma 结构、色彩模块与调试方法。逆向工作的地图。

### 还有把相机拆开来看的人

`751K/sony-look-bridge`、`Erlla/sony-a7m4-custom-firmware`、
`QAQLeonard/a7c2-tools`、`Hearts-Ace/sony-a7r5-custom-firmware`、
`Jannchie/llr`……完整名单在主项目的 `NOTICE` 里。

**这些东西没有一件是官方文档教的。** 每一条都对应某个人拿自己的相机当试验品，
可能还废掉过一两台。

---

**归功这件事，宁可多给，不能少给。**
如果上面某位的贡献被写轻了、写偏了，或者该出现却没出现，
请开 issue 告诉我，我会改。

## 许可

| 项目 | 许可 |
|---|---|
| a7c-look-picker | PolyForm Noncommercial 1.0.0 |
| A6400 Extra-Menu | PolyForm Noncommercial 1.0.0 |
| ZV-E10-Custom-LUT | **GPL-3.0**（主许可，仅 `licenses/` 下两个组件为 MIT） |

> ⚠️ 主项目 `NOTICE` 把 ZV-E10-Custom-LUT 记为 MIT，与该仓库实际许可 GPL-3.0 不符。
> 本仓库不含它的任何代码（没有 `vendor/`），不受影响；主项目若分发了
> `zvc_fl4.ko`，需重新核对 —— GPL-3.0 是 copyleft，与 PolyForm Noncommercial 不兼容。
