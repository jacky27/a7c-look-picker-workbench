# 参与贡献

> 本仓库服务于 [@harrisonzhenghanyu-web](https://github.com/harrisonzhenghanyu-web)
> 的 [a7c-look-picker](https://github.com/harrisonzhenghanyu-web/a7c-look-picker)。
> 想改**浮层行为**去那边；想改**仿真器**才在这里。

## 最重要的一条

**浮层源码不在本仓库。**

仿真器直接读主项目的 `src/`，这里没有副本可以改错。改浮层就去主项目改：

```bash
cd ../A7C滤镜 && vim src/look_ui.c
cd "../α7C LOOK Picker 主机仿真器" && python sim/build.py --force
```

代价是本仓库不自包含 —— 没有主项目在旁边就编不出东西，`build.py` 会直接报错
并告诉你 `--from` 怎么用。

**别为了"让仿真器看起来更好"去改主项目的浮层。** 仿真器迁就源码，不是反过来。

## 提交前必须全绿

```bash
python sim/scenarios.py
python sim/check_grade.py
python sim/check_slider.py
python sim/check_lut.py
python tools/check_ui_layout.py
python tools/check_ship_parity.py   # build/ 是否还是当前源码的产物
```

浏览器冒烟（可选，需 playwright）：
```bash
python sim/server.py 8900 &
python sim/check_page.py 8900
```

**任何一条红了都不要提交。**

## 一条命令守住"装进相机的不是旧代码"

```bash
python tools/check_ship_parity.py --from ../A7C滤镜
```

它用主项目 `src/build_look_ui.py` 的那套编译参数编译**当前 `src/`**，
再跟主项目 `build/*.o` ——**真正打进 `.so` 的那份目标文件**——逐字节比对。

防的是一个很隐蔽的状态：改了 `src/` 却没重跑 `build_look_ui.py`。
此时 `.so` 是旧的、源码树是新的，装进相机就是旧浮层，没有别的东西会发现。

比对精确到段名和字节偏移：

```
[STALE] look_ui.c: 1 section(s) differ
  .rodata.C_ACCENT: first difference at byte 2 (0x2):
      built    ea 6a 1c ff
      current  ea 6a 1d ff
```

## 写测试的三条规矩

**① 坐标不要写死。** 版式会变。所有点击坐标从场景 JSON 回读，或探测 C 侧状态
（例如"按下后 `dragging == 1` 才算命中滑块"）。

**② 别把断言绑在文案上。** 角键从 `关`/`原` 改成 `离开`/`原色` 时，三条测试红了。
改成按**位置**找，而不是改字符串。文案是 copy，会变；位置是契约。

**③ 断言要能反向验证。** 新加一条断言后，把修复去掉，确认它会红。
不能红的断言等于注释。

## 状态要隔离

服务端状态跨页面保留。测试开头先 `POST /event {"type":"reset"}`，
否则上一轮留下的 `visible=1` 会让"长按"变成"关闭"。

判断编译成功看输出里有没有 `built`，别只看退出码。

## 前端约定

- **没有外部资源。** 不加 CDN、不加远程字体、不加统计脚本
- **不用 `innerHTML` 拼服务端数据**，文字走 `fillText` 或 `textContent`
- **事件必须串行发送**（`sendChain`）。轮询与点击并发会让 down/up 乱序，一次点按被吞

## 不要动的东西

| 别动 | 原因 |
|---|---|
| `HOST = "127.0.0.1"` | 服务端无鉴权，改成 `0.0.0.0` 等于对外开放 |
| 上传大小上限 24 MB | 再大就是 DoS 面 |
| `assets/` 里加私人照片 | 那是随仓库分发的内容 |

## 许可

提交即表示同意以 PolyForm Noncommercial 1.0.0 授权你的贡献。
不要提交你无权授权的内容（尤其是别人的照片、固件、LUT 包）。
