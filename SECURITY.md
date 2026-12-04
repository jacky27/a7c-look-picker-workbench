# 安全说明

> 本仓库是 [@harrisonzhenghanyu-web](https://github.com/harrisonzhenghanyu-web)
> 的 [a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker) 的开发工作台。
> **产品与装机在那里，这里只做桌面预览。**

## 不碰相机

| 事实 | 怎么查 |
|---|---|
| 没有任何 USB 通信代码 | 搜 `usb` / `libusb` / `pyusb` → 无命中 |
| 没有 PMCA、没有固件读写 | 搜 `pmca` / `firmware` → 无命中 |
| 没有注入器、没有 `/etc` 钩子 | 搜 `ld.so.preload` / `im.elf` → 只在注释里 |
| 不含索尼固件/二进制/证书 | 目录只有 `.c` `.h` `.py` `.html` `.cube` `.jpg` |

对你相机的实际影响：**跑这个工具和跑一个画图程序没有区别。**

## 不联网

服务只监听本机：

```python
# sim/server.py
HOST, PORT = "127.0.0.1", 8900     # 硬编码，不是 0.0.0.0
```

页面**没有任何外部资源**：无 CDN、无远程字体、无统计脚本。
唯一的 `<link>` 是内联 SVG favicon（`data:` URL）。

上传的图片全程本机回环：

```
浏览器 → base64 JSON → Python → PIL 重新编码 → sim/build/user-plate.png
```

> ⚠️ **别把 `HOST` 改成 `0.0.0.0`。** 服务端没有任何鉴权，
> 暴露到局域网等于把"模拟相机"和"上传接口"一起送人。

## 输入处理

**上传图片**：上限 24 MB，`PIL.Image.open()` 完整解码后**重新编码**（不是原字节落盘），
解码失败回退内置样片。

**已知风险**：PIL 解析不可信图片历史上有过 CVE，本工具**没有沙箱化解码**。
只处理你信得过的图。

**事件接口**：`/event` 的字段被当作坐标和字符串用，未知类型抛 `ValueError`。
**没有 `eval`、没有 `exec`、没有 `subprocess` 拼接用户输入。**

**前端**：文字走 `fillText` / `textContent`，**没有一处 `innerHTML` 拼服务端数据**。

## 只写两个位置

都在仓库内：`sim/build/`（构建产物、截图、上传的图片，已 gitignore）。
不写用户目录、不写注册表、不装服务、不建自启动。

## 依赖

| 依赖 | 必需 | 用途 |
|---|---|---|
| Python 3.10+ | 是 | 运行时 |
| Pillow | 是 | 图片解码/编码、渲染 |
| zig（或任意 C 编译器） | 编译 DLL 时 | 把浮层源码编成 host 库 |
| playwright + Chromium | 否 | 只有 `check_page.py` 用 |

## 已知边界（不打算修）

| 边界 | 原因 |
|---|---|
| 服务端无鉴权 | 前提是"只有本机、只有你"。前提一破，一切都不安全 |
| 无 HTTPS | 本机回环，TLS 没意义 |
| PIL 不开沙箱 | 见上 |
| `sim_sony.c` 不是 Sony SDK 文档 | 它只保证仿真能跑，**不保证与真机一致** |
| 构建产物可能过期 | DLL 不会自动感知源码改动，先 `--force` |

## fork 或部署前想清楚

1. **别改监听地址**。要给别用，自己加鉴权 + TLS + 上传限流
2. **别把 `sim/build/` 提交进 git**
3. **别把私人照片放进 `assets/`**
4. `.gitignore` 默认忽略所有 `*.jpg`/`*.png`，只放行 `assets/` —— 防止误传私人素材
