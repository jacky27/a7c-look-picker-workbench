# sim/ —— 仿真层技术说明

用户手册在 [根目录 README](../README.md)：怎么跑、能干什么、有哪些坑。
这里只写"替身到底替了什么"，给改代码的人看。

## 相机上真有的东西，这里是什么

| 相机上真实存在 | 仿真器里的替身 | 在哪 |
|---|---|---|
| Sony SDK 的 21 个 `_ZN…` 符号 | 真实现：每个控件记住自己的几何、颜色、文字 | `sim_sony.c` |
| `write(0x7E5D, …)` 进 `zvc_fl4.ko` | 记录槽位 + 强度字，并**按模块自己的三道校验返回 -22** | `sim_kernel_apply()` |
| `catalog_count`（开机由 `zvc_all_sel1.elf` 灌） | 可设的上限，默认 18；设 0 复现"目录没装上" | `sim_set_catalog_count()` |
| `dlopen` 桩触发的那次 tick | 驱动按虚拟时钟调 `onAnimate` 槽位 | `sim_tick()` |
| 实体 MENU 键 | `GetEventStatus` 返回可设的开/关 | `sim_set_menu()` |
| 触摸面板 | `getMousePosInFramebuffer` 返回注入坐标 | `sim_set_touch()` |
| `zvc_fl4.ko` 的 LUT 采样 | 18 档基础色阶 + 五项微调曲线（近似） | `grade.py` |
| 实时取景画面 | 内置照片底图 + 静态扫描线/眩光（**不抖**，见下） | `render.py` |

**底图是三张真实照片**（`sim/plates/`）：人物、风景、景物，都是 SONY NEX-5N
出的原片，点机身右上「底图 N/3」循环。在此之前底图是画出来的四个饱和小球 ——
颜色可控，但**没有肤色、没有天空渐变、没有中性灰**，ClassicChrome 抽色、
Velvia 过饱和、白平衡偏移这些行为在上面全都看不出来。照片是唯一能回答
「这档 look 到底干了什么」的底。来源与许可见 `plates/CREDITS.md`。

**画面是静止的。** 曾经有一层 `drift()`：两个画布每帧吃一个 1-2 px 的正弦位移，
模拟手持。看着是活的，但对这个工具是**有害的** —— 它的全部工作就是判断颜色，
而一张永远在动的图让人分不清"画面变了"和"画面挪了"。判 LUT 对着抖动的被摄体，
等于在公交车上读色卡。已删除，并由 `check_page.py` 的
「steady-frame max pixel delta」守着（连续 3 帧逐像素比较，必须为 0）。

替身不是"什么都不做"的桩：位置错一次、文字漏一次，画面里立刻看得出来。
灰掉一部分反而会让假象通过 —— 所以每个符号都是真实现。

**例外，且是重要的一条**：`sim_kernel_apply()` 曾经无条件 `return 0`，
这让"内核拒绝了这次下发"整条路径在仿真器里根本不存在。现在它按 `.ko` 反汇编
得到的三道校验返回 `-EINVAL`：

```
packed >> 28 != 0            -> -22   （强度越过 bit27，整条丢弃）
slot 不在 1..24              -> -22   （d54: sub r3,r5,#1; cmp r3,#23; bhi）
slot > catalog_count         -> -22   （dcc: cmp r5, catalog_count）
```

由此得到两个**真机上本来就成立、但以前在这里测不到**的事实：

- **槽位 0 不是"关"**。`slot - 1` 下溢成 `0xFFFFFFFF`，被第一道挡掉。浮层在
  "什么都没选"和 A/B 按住时确实会下发 0，那两次失败是**预期行为**，画面保持
  上一个成功的槽。
- **`catalog_count == 0` 时每一次选档都失败**。这是最像"UI 坏了"的现场故障：
  面板能点、行会亮、画面永不动。`zvc_all_sel1.elf` 没跑起来就是这个结果。

页面在「当前 look」里会把这两种情况直接写出来（`#kernRej`），
自检里对应 `kernel_refuses_*` 三个用例。

## 源码从哪来

本仓库**不存**浮层源码，`build.py` 只读主项目的 `src/`：

```bash
python sim/build.py --from ../A7C滤镜      # 或用 A7C_UPSTREAM 环境变量
python sim/build.py                        # 自动找同级目录
```

找不到就报错退出，不会退回某份复制版 —— 静默回退正是"改了一份、编了另一份"的成因。

主项目 `src/look_ui.c` 已自带全部 `#ifdef A7C_SIM` 块，所以能直接编，一个字节都不用复制。

`sim_sony.c` 用 `#include "look_menu.h"` 而不是相对路径，就是为了让头文件也来自同一次
`-I` 解析：硬编码某个拷贝的路径，一旦那份头文件和源码不同版本，结构体偏移就会不一致
—— 编译不报错，画面全乱。

## 状态与时钟

- 虚拟时钟由 `sim_tick()` 推进，服务端按真实流逝时间补步长，所以"长按 2 秒"是真的 2 秒
- 每个 checkout 的 `/scene` 都带 `root` 字段。同一端口上跑两份时靠它认领，别靠端口号猜
- `build.py` 判断 DLL 是否被占用也看这个字段 —— 主项目占着 8899 时不该报成我们被锁

## 模型导出：为什么 `Sim.model()` 不缓存

`sim_sony.c: sim_model()` 把 `look_menu.c` 的表直接读出来，测试不再抄一份。
**但它不能缓存**（`simlib.Sim.model()` 早期版本缓存了，后来删掉）：

v3.46 把自定义槽从「全局 3 槽 + 独立组」改成「每条 look 自带 3 槽」，
于是 `groups[].items` 变成**状态相关** —— 存一个 v2，那一组就多一行。
缓存住的旧列表会让自检拿 4 行去比 5 行的 strip，然后报一个并不存在的产品 bug。

所以导出分成两半：

| 字段 | 性质 | 用途 |
|---|---|---|
| `groups[].base[]` | 静态 | 「一组 base look 不超过 `GROUP_MAX`」这类不变量 |
| `groups[].items[]` | **实时** | 当前实际画哪几行（含已存的 v1/v2/v3） |
| `custom_id_base` / `group_hint` / `group_max` | 静态 | 解码条目 id、认出预留行 |

条目 id 编码：`0..17` 是 look，`CUSTOM_BASE + base*CUSTOM_SLOTS + slot` 是自定义版本，
`GROUP_HINT (-2)` 是「自定义」组那行不可点的「（预留）」。
母体 look **不存进槽里**，由 id 的下标反解 —— 存两份必然会有一天不同步。

`scene.menu.custom_saves[18]` 是每条 look 存了几个 v（状态，不是模型）。

## 日志：出问题先看 `sim/build/server.log`

窗口自己没了、页面卡住、点了没反应、图片不出 —— 这些在浏览器里长得一模一样，
原因却可能天差地别。所以服务器把**事件**写进 `sim/build/server.log`
（`build/` 已在 `.gitignore` 里，不入库），页面里也能读：

```bash
curl "http://127.0.0.1:8900/log?tail=200"     # 同一份文件，不用翻目录
```

**不记每个请求** —— 页面每 90 ms 轮询一次 `/scene`，逐条记会把真正的故障埋掉。
记的是：非 2xx、超过 1 s 的慢请求、改状态的动作（上传底图 / LUT 重载 / 换底图 /
`catalog_count` / overlay reset）、以及进程生死。

进程怎么没的，日志里能分开：

| 日志里看到 | 真相 |
|---|---|
| `evicted` + `process exit` | 被新实例优雅接管（正常） |
| `evicted`，没有 `process exit` | 收到 shutdown 后又被强杀；本会话的后台任务被回收也一样 |
| `Fatal Python error: Segmentation fault` + 栈 | 真崩溃（C 层），栈就在下一行 |
| `start` 之后什么都没有 | 被外部强杀，连退出钩子都没机会跑 |

段错误靠 `faulthandler` 抓（DLL 是 28 万字节的原生代码，一个野指针就够了，
Python 的异常钩子根本看不到）；线程静默死亡靠 `threading.excepthook` 抓
—— 底图预取线程死掉原本是**完全没有症状**的，只有图一直不出来。

文件超过 2 MiB 时在**启动**时轮转成 `server.1.log`。只在启动时轮转：
运行中改名会把 `faulthandler` 手里的句柄挪走，最需要那份栈的时候它会在另一个文件里。

## 只有一个实例，但不轻易顶掉

一个 checkout 只允许一个实例占着端口 —— 这没法商量，因为**端口就是锁**，
不需要 PID 文件、不需要锁文件，进程一死锁自然释放。

但"第二个来了怎么办"分两种，以前一律接管，于是双击第二次就眼看着第一个窗口消失，
像崩溃。现在按**该不该换**来分：

| 情况 | 做法 | 为什么 |
|---|---|---|
| 同一个 checkout、**DLL 没变** | 复用：把浏览器指向已经在跑的那个，自己退出（exit 3） | 新进程什么都不多，接管只是白白弄死一个好好的服务器 |
| 同一个 checkout、**DLL 变了** | 接管（evict） | 旧进程手里是旧映像，不换就永远看不到新代码 —— 这是接管唯一真正的理由 |
| 不同 checkout | 拒绝启动，提示换端口 | 那是别人的树，杀掉它比报错更糟 |

```bash
python sim/server.py 8900 --status    # 谁在跑、用的哪版 DLL、要不要重建
python sim/server.py 8900 --restart   # 我就是要从头来（强制接管）
python sim/server.py 8900 --stop      # 优雅停掉，不用去 netstat 翻 PID
```

`--stop` 和接管走同一条退出路径（`POST /shutdown`、exit 0），
所以它在日志里不会被伪装成崩溃。

`run_sim.cmd` 认得 exit 3：窗口不会一闪就没，而是留一行
「Already running with this build …」停 20 秒再关。

判断"该不该换"要现读那个实例的 `/scene`（`dll.sha256_8` 与 `build.stale`），
不靠时间戳猜 —— 时间戳只能说文件动过，说不了它是不是同一份代码。
