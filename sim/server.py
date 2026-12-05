"""Local simulator server: click the real overlay in a browser.

    python sim/server.py            # then open http://127.0.0.1:8900

The page is only a canvas + event source. Every click, every MENU hold and the
clock advance go through sim/build/a7c_sim.dll, which contains the shipping
src/look_ui.c and src/look_menu.c compiled with A7C_SIM. So what you poke at is
the real state machine and the real draw code -- not a JavaScript re-model of it.
"""
import atexit
import faulthandler
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from simlib import Sim, DLL  # noqa: E402
import grade as grade_mod  # noqa: E402

# ── 日志：出问题时唯一的证据来源 ───────────────────────────────────────────
#
# 要回答的是"谁、什么时候、做了什么、报了什么错"，而不是让人重放一次现场。
# 这类故障在浏览器里长得一模一样，原因却可能天差地别：
#
#   窗口自己消失      -> 被新实例接管 / 被强杀 / C 层段错误
#   页面卡住不刷新    -> /scene 变慢 / 拿到了锁却没释放 / 换成另一份 checkout
#   点击没反应        -> 请求 400 / 浮层没收到 touch / 前端脚本抛异常
#   图片不出          -> 预取线程死了（默认是静默死亡，什么都看不到）
#
# 落在 sim/build/server.log（build/ 已在 .gitignore 里，不入库）。
#
# **只写事件，不写每个请求。** 页面每 90 ms 轮询一次 /scene，逐条记会让真正的
# 故障淹没在几千行噪音里。规则：非 2xx 记、慢请求记、改状态的动作记、
# 进程生死必记，其余不记。
LOG = HERE / "build" / "server.log"
LOG_MAX = 2 * 1024 * 1024       # 2 MiB，只在启动时轮转（理由见 _rotate_log）
_log_lock = threading.Lock()
_crash_fh = None


def _log(level, msg):
    """One line, flushed to disk immediately.

    Flushed because the case worth reading is the process dying: a buffered
    line that never reaches the file is the same as no line at all. Opening
    per call is slower than holding a handle, but it is atomic enough across
    threads and it survives a hard kill.
    """
    try:
        now = time.time()
        stamp = "%s.%03d" % (
            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            int((now % 1) * 1000))
        line = f"{stamp} [{os.getpid()}] {level:<5} {msg}\n"
        with _log_lock:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line)
    except (OSError, ValueError):
        pass                      # logging must never be the reason it dies


def _log_exc(where, exc=None):
    """A full traceback, one log line per frame.

    Split rather than dumped as one blob: it stays greppable, and a rotation
    or a truncated write can no longer tear the middle out of a stack.
    """
    exc = exc or sys.exc_info()
    if not exc or not exc[0]:
        return
    _log("ERROR", f"{where}: {exc[0].__name__}: {exc[1]}")
    for chunk in traceback.format_exception(*exc):
        for ln in chunk.rstrip().splitlines():
            _log("ERROR", "    " + ln)


def _rotate_log():
    """Keep exactly one previous file, and only ever at startup.

    Mid-run rotation would rename the file out from under faulthandler's open
    handle, so the next crash traceback would land in the rotated copy -- i.e.
    exactly when you need it, it is in the wrong file.
    """
    try:
        if LOG.exists() and LOG.stat().st_size > LOG_MAX:
            old = LOG.with_name("server.1.log")
            if old.exists():
                old.unlink()
            LOG.replace(old)
            LOG.touch()           # 空文件比"文件不存在"好读：GET /log 不会说没有日志
    except OSError:
        pass


def _install_crash_hooks():
    """Three ways this process can stop, all of them recorded.

    * faulthandler -- C-level fault. The DLL is 280 KB of native overlay code;
      one bad pointer and the process is gone with no Python exception at all.
    * sys.excepthook -- an exception escaping main().
    * threading.excepthook -- a worker thread dying. Silent by default: the
      plate prefetch thread can die and the page simply never gets its images.
    """
    global _crash_fh
    try:
        _crash_fh = open(LOG, "a", encoding="utf-8", buffering=1)
        faulthandler.enable(file=_crash_fh, all_threads=True)
    except OSError:
        pass

    def _hook(tp, val, tb):
        _log_exc("uncaught in main", (tp, val, tb))
        _log("ERROR", "process exit after uncaught exception")
        sys.__excepthook__(tp, val, tb)      # keep the console behaviour

    def _thread_hook(args):
        if args.exc_type is SystemExit:
            return
        name = getattr(args.thread, "name", "?")
        _log_exc(f"thread {name} died",
                 (args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = _hook
    threading.excepthook = _thread_hook


def tail_log(n=200):
    """Last n lines, for GET /log and for pasting into a bug report."""
    try:
        lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return f"(no log at {LOG})"
    return "\n".join(lines[-max(1, n):])


# 8900, not 8899: this repo was split out of the main project, whose own
# simulator still defaults to 8899. Both listening on the same port means the
# page silently talks to whichever started first -- and since the two trees can
# be at different versions, the result is a page reading fields the other DLL
# does not have. That shows up as a screen that stops updating for no stated
# reason. A separate default makes the collision impossible.
HOST, PORT = "127.0.0.1", 8900
TICK_MS = 16

# Hooks 必须在 Sim() 之前装上：加载 DLL 是整个进程里最容易炸的一步
# （缺 zig 产物、DLL 半截、导出符号对不上），失败时留在控制台的
# traceback 会随窗口一起消失，日志才是唯一留存。
_rotate_log()
_install_crash_hooks()
_log("INFO", f"module load, python {sys.version.split()[0]} on {sys.platform}")
try:
    _sim = Sim()
except BaseException:
    _log_exc("Sim() failed -- cannot load " + str(DLL))
    raise
_lock = threading.Lock()
_last_real = time.monotonic()

# What the overlay believes it pushed into the kernel, for the info panel.
_history = []

# The 成像层 stand-in: the still-life plate plus one graded copy per look.
# Served as PNG so the page can cross-fade between them on the strength slider.
_plates = {}
_plates_lock = threading.Lock()


# JPEG, not PNG: measured on the 640x480 plate, PNG costs 65 ms and 185 KB,
# JPEG costs 1.5 ms and 29 KB -- 43x faster to encode and 6x smaller on the
# wire, for a preview that is displayed at 840 px wide anyway. If an image
# needs lossless (flat graphics), ask for it with /plate/N.png.
PLATE_QUALITY = 88

# Graded plates are pure functions of (base image, slot, strength-1, adjust,
# lut stamp), and the 640x480 result costs ~5 ms to make. Disk caching turns a
# cold page load of 19 looks from ~100 ms of grading into 19 file reads, which
# is what makes switching looks feel instant after a restart.
PLATE_CACHE = HERE.parent / "build" / "plate-cache"


def _plate_disk_path(key):
    """Where the encoded bytes for `key` live, or None if it must not be cached.

    The base image fingerprint is part of the name, so uploading a new plate
    invalidates the old files by construction -- no versioning, no manual purge.
    """
    slot, fmt, user, lutstamp, adj = (tuple(key) + (None,) * 5)[:5]
    if not user:
        return None               # built-in plate: regenerating it is instant
    # Fingerprint the FILE, not its path. Uploads overwrite the same
    # build/user-plate.png, so a path-based tag would keep serving the previous
    # photo's graded copies -- all 19 looks showing the old picture.
    try:
        st = os.stat(user)
        stamp = f"{user}|{st.st_size}|{st.st_mtime_ns}"
    except OSError:
        return None
    tag = hashlib.sha1(
        f"{stamp}|{lutstamp}|{tuple(adj or ())}".encode("utf-8")).hexdigest()[:16]
    return PLATE_CACHE / tag / f"{slot}.{fmt}"


_STARTED = time.time()


def _dll_digest(path):
    """Short content hash of the DLL, so the page can tell builds apart."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:8]
    except OSError:
        return ""


def _stamp(mtime):
    """Local HH:MM:SS for an mtime, or '?' when there is none."""
    try:
        return time.strftime("%H:%M:%S", time.localtime(mtime))
    except (TypeError, ValueError, OSError):
        return "?"


def _encode(img, fmt):
    buf = io.BytesIO()
    if fmt == "png":
        img.save(buf, "PNG", optimize=False, compress_level=1)   # speed over size
    else:
        img.save(buf, "JPEG", quality=PLATE_QUALITY, optimize=False, subsampling=1)
    return buf.getvalue()


LUT_DIR = HERE.parent / "lut"   # <repo>/lut, same place the README points at


def cube_for(slot):
    """The real .cube LUT for this look, if one has been dropped in sim/lut/."""
    import cube as cube_mod

    for name in (f"{slot:02d}.cube", f"{slot}.cube", f"slot{slot}.cube"):
        p = LUT_DIR / name
        if p.exists():
            lut = _cubes.get(p.name)
            if lut is None:
                lut = cube_mod.load_any(p)
                if lut is None:
                    continue
                _cubes[p.name] = lut
            return lut
    return None


_cubes = {}


def plate(slot, fmt="jpg", adj=None):
    """Encoded bytes for look `slot` at full strength, graded from the current base.

    If sim/lut/<slot>.cube exists the look is the REAL 3D LUT applied with
    trilinear interpolation; otherwise it falls back to the hand-tuned
    approximation in grade.py. The base is the user's uploaded photo when there
    is one, otherwise the current built-in plate (sim/plates/, three real
    photographs, cycled from the page). Slot 0 is the untouched frame.

    `adj` is the five imaging fields from 微调 mode. They are part of the cache
    key rather than a separate layer, because a cached neutral plate cannot be
    adjusted after the fact without re-decoding it on every request. With the
    fields at neutral the key is unchanged, so the 19-plate prefetch still hits.
    """
    import render

    adj = tuple(int(v) for v in (adj or (0,) * 5))[:5] if adj else (0,) * 5
    key = (slot, fmt, render.USER_PLATE or "", _lut_stamp[0], adj)
    with _plates_lock:
        hit = _plates.get(key)
        if hit:
            return hit

    disk = _plate_disk_path(key)
    if disk is not None:
        try:
            data = disk.read_bytes()
        except OSError:
            data = None
        if data:
            with _plates_lock:
                _plates[key] = data
            return data

    # Grading is ~5 ms (or ~100 ms for a .cube) and encoding ~1.5 ms; do it
    # outside the lock so a slow request cannot block the scene polling.
    base = render.base_image()
    lut = cube_for(slot) if slot else None
    if lut is not None:
        img = lut.apply(base)
        img = grade_mod.adjust(img, adj)
    else:
        # slot 0 still gets the fields: they are independent of the look, and
        # 微调 with 原色 selected must move the picture or it looks broken.
        img = grade_mod.grade(base, slot, 10, adj) if (slot or any(adj)) else base
    data = _encode(img, fmt)
    if disk is not None:
        try:
            disk.parent.mkdir(parents=True, exist_ok=True)
            tmp = disk.with_suffix(disk.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(disk)          # atomic: no reader sees a half file
        except OSError:
            pass                        # a read-only tree is not an error
    with _plates_lock:
        _plates[key] = data
    return data


def parse_adj(raw):
    """'0,3,0,-2,0' -> (0,3,0,-2,0); anything malformed -> neutral.

    Silent-neutral rather than a 400: an old page without the fields must keep
    working, and a bad number is not worth breaking the whole preview over.
    """
    if not raw:
        return (0,) * 5
    try:
        vals = [int(x) for x in raw.split(",")]
    except ValueError:
        return (0,) * 5
    if len(vals) != 5:
        return (0,) * 5
    lo = (-9, -9, -9, -9, 0)
    hi = (9, 9, 9, 9, 9)
    return tuple(max(l, min(h, v)) for v, l, h in zip(vals, lo, hi))


def prefetch_plates():
    """Warm all 19 plates (slot 0..18) in the background.

    18 looks x (5 ms grade + 1.5 ms encode) is ~120 ms of work. Doing it once
    right after an upload means every later look switch is a cache hit instead
    of a visible stall.
    """
    import render

    def work():
        failed = 0
        for slot in range(0, 19):
            try:
                plate(slot, "jpg")
            except Exception:
                failed += 1
                # 第一次失败要留栈（通常是底图被换掉、文件读不到），
                # 后面 18 次同样的错就不必再刷一遍。
                if failed == 1:
                    _log_exc(f"prefetch slot {slot} failed")
        if failed:
            _log("WARN", f"prefetch: {failed}/19 plates failed; those looks "
                         f"will be slow or blank")

    t = threading.Thread(target=work, name="plate-prefetch", daemon=True)
    t.start()
    return t


def load_user_plate(data_url, name=""):
    """Store an uploaded image (data URL or raw base64) and drop the plate cache."""
    import base64
    import render

    if not isinstance(data_url, str) or "," not in data_url:
        raise ValueError("expected a data URL")
    head, b64 = data_url.split(",", 1)
    if "base64" not in head:
        raise ValueError("expected base64 payload")
    raw = base64.b64decode(b64 + "=" * (-len(b64) % 4))
    if not raw:
        raise ValueError("empty upload")
    if len(raw) > 24 * 1024 * 1024:
        raise ValueError("image too large (24 MB max)")

    dst = HERE / "build" / "user-plate.png"
    dst.parent.mkdir(parents=True, exist_ok=True)
    # Re-encode through PIL: normalises PNG/JPEG/WebP and caps the size.
    from PIL import Image
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = tmp.name
    try:
        im = Image.open(tmp_path)
        im.load()
        render.cover(im).save(dst, "PNG")
    finally:
        try:
            Path(tmp_path).unlink()
        except OSError:
            pass

    render.set_user_plate(dst, name)
    with _plates_lock:
        _plates.clear()
    prefetch_plates()        # warm all 19 so look switching is instant
    return {"loaded": True, "name": render.USER_PLATE_NAME,
            "size": list(Image.open(dst).size)}


_residual = 0.0

# Set while the page is hidden. A hidden tab stops polling, and advance() works
# from real elapsed time, so without this the first request back fast-forwards
# the state machine through the whole gap (up to 600 ticks) and lands in the
# middle of whatever gesture was in flight. Freezing keeps "hold MENU for 2 s"
# meaning 2 s of *clock*, not 2 s of wall time that happened to include a nap.
_paused = [False]


def set_paused(on):
    """Freeze or resume the virtual clock. Resuming restarts the real-time
    baseline, so no part of the away time is ever replayed."""
    global _last_real, _residual
    _paused[0] = bool(on)
    _last_real = time.monotonic()
    _residual = 0.0


def advance():
    """Advance the virtual clock by however long real time has passed.

    A leftover fraction is carried over, so holding MENU for 2 real seconds
    really does produce 2 seconds of tick time (the hold needs 2000 ms).
    """
    global _last_real, _residual
    now = time.monotonic()
    if _paused[0]:
        # Keep the baseline moving so the away time never accumulates into a
        # catch-up burst on the first request after resuming.
        _last_real = now
        _residual = 0.0
        return 0.0
    delta = (now - _last_real) * 1000.0 + _residual
    _last_real = now
    steps = int(delta // TICK_MS)
    _residual = delta - steps * TICK_MS
    for _ in range(min(steps, 600)):
        _sim.run(TICK_MS, step=TICK_MS)
    return delta


_build_cache = [0.0, None]


def build_status(force=False):
    """Is the loaded DLL older than the code it was built from?

    "I edited the project, restarted, and nothing changed" has one dominant
    cause: the DLL is stale, because the edit never triggered a rebuild. That is
    invisible from the page -- the server happily serves the previous build and
    every change looks like a no-op. So say it out loud, here and in the
    startup banner, instead of leaving the user to guess.

    Inputs are the .c files *and* every header in the include dirs: a
    header-only edit (look_menu.h) used to be missed entirely, because
    build.py compared against the .c list alone.

    Throttled to 2 s: the page polls /scene every 90 ms and this walks the
    source directory.
    """
    now = time.monotonic()
    if not force and _build_cache[1] is not None and now - _build_cache[0] < 2.0:
        return _build_cache[1]
    status = {"origin": None, "newest": None, "newest_mtime": 0.0,
              "dll_mtime": DLL.stat().st_mtime if DLL.exists() else 0.0,
              "stale": False}
    try:
        import build as build_mod
        picked = build_mod.pick_sources()
        if picked:
            status["origin"] = picked[2]
            newest = build_mod.newest_input(picked)
            if newest:
                status["newest"] = newest[0].name
                status["newest_mtime"] = newest[1]
                status["stale"] = status["dll_mtime"] < newest[1]
    except Exception:                                  # noqa: BLE001
        # Never let a freshness probe take the server down. A missing zig, an
        # unreadable tree -- all of it only means "cannot tell".
        pass
    # 只在状态翻转时记一行。这个函数每 2 s 被 /scene 调一次，逐次记就是刷屏；
    # 而"刚变成 stale"这一刻正是"我改了代码怎么没生效"的起点。
    prev = _build_cache[1]
    if prev is not None and prev.get("stale") != status["stale"]:
        if status["stale"]:
            _log("WARN", f"source went stale: {status['newest']} is newer than "
                         f"the loaded DLL -- rebuild needed")
        else:
            _log("INFO", "source fresh again (DLL newer than sources)")
    _build_cache[0], _build_cache[1] = now, status
    return status


def scene_payload():
    import render

    sc = _sim.scene()
    sc["history"] = _history[-8:]
    sc["clock"] = _sim.t
    sc["model"] = "A7C LOOK Picker v3 (host sim)"
    # Which OS process is serving. "我的窗口不见了"和"这个页面是谁在背后跑"
    # 是同一类问题，而 netstat 只能给个 PID，给不了别的。
    sc["pid"] = os.getpid()
    sc["look_name"] = grade_mod.describe(sc["slot"] if sc["slot"] > 0 else 0)
    sc["root"] = str(HERE.parent)          # which checkout is serving this
    # Which DLL is actually loaded. Without it a rebuild that silently did not
    # take looks identical to one that did, and you debug the wrong code.
    dll = DLL
    sc["dll"] = {
        "mtime": dll.stat().st_mtime if dll.exists() else 0,
        "size": dll.stat().st_size if dll.exists() else 0,
        "sha256_8": _dll_digest(dll),
    }
    sc["build"] = build_status()
    sc["started"] = _STARTED
    sc["lut"] = {
        "mode": "cube" if sc["slot"] > 0 and cube_for(sc["slot"]) else "approx",
        "available": sorted(p.stem for p in LUT_DIR.glob("*.cube")) if LUT_DIR.exists() else [],
    }
    sc["blend"] = round(grade_mod.strength_blend(sc["menu"]["strength"]) * 100)
    sc["plate"] = {
        "user": bool(render.USER_PLATE),
        "name": render.USER_PLATE_NAME,
        "stamp": _plate_stamp[0],
        # Which built-in photograph is on screen. The page needs all three so
        # the badge can read "2/3" without a second request.
        "index": render.plate_index(),
        "count": render.plate_count(),
        "builtin": render.current_plate()[1],
    }
    return sc


# Bumped on every upload so the page can bust its image cache.
_plate_stamp = [0]
_lut_stamp = [0]


def handle_event(ev):
    kind = ev.get("type")
    if kind == "tick":
        advance()
    elif kind == "menu":
        _sim.menu(bool(ev.get("down")))
        _sim.run(TICK_MS, step=TICK_MS)
    elif kind in ("down", "up", "move"):
        state = {"down": 5, "up": 6, "move": 5}[kind]
        _sim.touch(state, ev.get("x", 0), ev.get("y", 0))
        _sim.run(TICK_MS, step=TICK_MS)
    elif kind == "pause":
        set_paused(bool(ev.get("on")))
    elif kind == "reset":
        _sim.reset()
        _history.clear()
        globals()["_last_real"] = time.monotonic()
        globals()["_residual"] = 0.0
        # A reset is the "start over" button, so it also has to un-stick a clock
        # left paused by a resume POST that never arrived.
        _paused[0] = False
    else:
        raise ValueError(f"unknown event {kind}")
    sc = _sim.scene()
    if sc["applies"] and (not _history or _history[-1]["slot"] != sc["slot"]
                          or _history[-1]["applies"] != sc["applies"]):
        _history.append({"slot": sc["slot"], "packed": sc["packed"], "applies": sc["applies"]})
    return sc


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # A peer that hangs up is not a fault, and both directions of the socket
    # can raise it. HTTP/1.1 keep-alive means handle() loops back to read the
    # *next* request line, so a tab closed after a response still aborts on
    # readline(); _send covers the write side. Anything socketserver does not
    # see is printed as "Exception occurred during processing of request" with
    # a full traceback, which buries the faults worth reading.
    _GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)

    def handle(self):
        try:
            super().handle()
        except self._GONE:
            pass

    def finish(self):
        try:
            super().finish()
        except self._GONE:
            pass

    def log_message(self, fmt, *args):   # keep the console readable
        pass

    def _send(self, code, body, ctype):
        """Write a response; return False when the peer is already gone.

        A browser that closes its tab mid-request (or a check script that has
        all it needs) leaves the socket dead before the write lands. Windows
        reports that as ConnectionAbortedError 10053 / ConnectionResetError
        10054. The request itself was served, so there is nothing to report --
        but an escaping exception makes socketserver print a two-frame
        traceback, and do_POST then tries to send a 400 over the same dead
        socket and prints a second one. Real faults drown in that.

        Only connection-level errors are swallowed; anything else still
        propagates, because a failure to build the body is a real bug.
        """
        data = body.encode("utf-8") if isinstance(body, str) else body
        # 这里记，因为这是唯一一个所有响应都会经过的点：状态码和耗时都在手边。
        # 慢阈值取 1 s —— 页面轮询 90 ms 一次，超过 1 s 就是真的卡了，
        # 而不是"这台机器有点慢"。
        elapsed = time.monotonic() - getattr(self, "_t0", time.monotonic())
        if code >= 400:
            _log("WARN", f"HTTP {code} {self.command} {self.path}")
        elif elapsed > 1.0:
            _log("WARN", f"slow {elapsed * 1000:.0f} ms {self.command} {self.path}")
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return False
        return True

    def do_GET(self):
        self._t0 = time.monotonic()
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, (HERE / "sim.html").read_bytes(), "text/html; charset=utf-8")
        elif m := re.fullmatch(r"/plate/(\d+)\.(jpg|png)", path):
            slot = int(m.group(1))
            fmt = m.group(2)
            if not 0 <= slot <= 18:
                self._send(404, "no such look", "text/plain; charset=utf-8")
                return
            adj = parse_adj(parse_qs(urlparse(self.path).query).get("adj", [None])[0])
            ctype = "image/jpeg" if fmt == "jpg" else "image/png"
            self._send(200, plate(slot, fmt, adj), ctype)
        elif path == "/scene":
            with _lock:
                advance()
                body = json.dumps(scene_payload())
            self._send(200, body, "application/json; charset=utf-8")
        elif path == "/log":
            # 日志走 HTTP 也读得到，省得为了看几行去翻目录。
            # 只绑 127.0.0.1，本来就不是对外服务。
            q = parse_qs(urlparse(self.path).query)
            try:
                n = int(q.get("tail", ["200"])[0])
            except (TypeError, ValueError):
                n = 200
            self._send(200, tail_log(min(max(n, 1), 5000)), "text/plain; charset=utf-8")
        else:
            self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
        self._t0 = time.monotonic()
        path = urlparse(self.path).path
        if path == "/shutdown":
            # Ask this instance to step aside so a newer one can bind.
            #
            # Killing it works, but a force-killed process is reported as a
            # CRASH by whatever launched it (a failed background task). A few
            # of those in a row hide the one that is a real fault. Exiting 0
            # keeps that signal clean.
            #
            # Header-guarded so a stray request cannot stop the server; the
            # bind is 127.0.0.1, so it is loopback-only by construction.
            if self.headers.get("X-Sim-Evict") != "1":
                self._send(403, "no", "text/plain; charset=utf-8")
                return
            _log("INFO", f"evicted: POST /shutdown from {self.client_address[0]}")
            self._send(200, '{"bye":true}', "application/json; charset=utf-8")
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if path == "/upload":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                with _lock:
                    info = load_user_plate(body.get("image", ""), body.get("name", ""))
                    _plate_stamp[0] += 1
                    info["stamp"] = _plate_stamp[0]
                # 上传换的是整个画面的底，之后所有 18 档都跟着变 —— 值得一行。
                _log("INFO", f"upload plate {info.get('name')!r} "
                             f"{info.get('width')}x{info.get('height')}")
                self._send(200, json.dumps(info), "application/json; charset=utf-8")
            except Exception as exc:
                # 这里是"用户点了上传、图片没换"，最需要解释的一类失败。
                _log_exc(f"upload failed ({n} B body)")
                self._send(400, json.dumps({"error": str(exc)}), "application/json; charset=utf-8")
            return
        if path == "/lut/reload":
            with _lock:
                _cubes.clear()
                _lut_stamp[0] += 1
                with _plates_lock:
                    _plates.clear()
                prefetch_plates()
            _log("INFO", f"lut reload, stamp {_lut_stamp[0]}")
            self._send(200, json.dumps({"ok": True, "stamp": _lut_stamp[0]}),
                       "application/json; charset=utf-8")
            return
        if path == "/plate/reset":
            import render
            with _lock:
                render.clear_user_plate()
                _plate_stamp[0] += 1
                with _plates_lock:
                    _plates.clear()
                prefetch_plates()
            _log("INFO", f"plate reset to built-in, stamp {_plate_stamp[0]}")
            self._send(200, json.dumps({"ok": True, "stamp": _plate_stamp[0]}),
                       "application/json; charset=utf-8")
            return
        if path == "/plate/next":
            # Advance to the next built-in photo. One click per request, so the
            # caller cannot skip one by accident on a double click.
            import render
            with _lock:
                render.cycle_plate()
                _plate_stamp[0] += 1
                with _plates_lock:
                    _plates.clear()
            prefetch_plates()
            with _lock:
                body = json.dumps(scene_payload())
            _log("INFO", f"plate -> {render.plate_index() + 1}/{render.plate_count()}")
            self._send(200, body, "application/json; charset=utf-8")
            return
        if path == "/kernel/catalog":
            # Pretend the boot loader did (or did not) run.
            #
            # On the body `catalog_count` is filled by zvc_all_sel1.elf at boot,
            # and FD_APPLY refuses every slot above it. Setting it to 0 here is
            # how the most misleading field failure -- panel responds, picture
            # never changes -- becomes reproducible without a camera.
            n = int(self.headers.get("Content-Length") or 0)
            try:
                want = int(json.loads(self.rfile.read(n) or b"{}").get("count", 18))
            except Exception as exc:
                self._send(400, json.dumps({"error": str(exc)}),
                           "application/json; charset=utf-8")
                return
            with _lock:
                _sim._d.sim_set_catalog_count(want)
                body = json.dumps(scene_payload())
            # 这一条改的是"内核会不会拒绝"，之后画面可能再也不动 —— 必须留痕。
            _log("INFO", f"kernel catalog_count -> {want}"
                         + ("  (0 = every slot will be refused)" if want == 0 else ""))
            self._send(200, body, "application/json; charset=utf-8")
            return
        if path != "/event":
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            ev = json.loads(self.rfile.read(n) or b"{}")
            with _lock:
                # A pause/resume must not be preceded by advance(): resuming
                # would then replay the whole away time as ticks before the
                # flag that is supposed to stop it gets cleared.
                if ev.get("type") != "pause":
                    advance()
                handle_event(ev)
                body = json.dumps(scene_payload())
            # pause/resume 每次切标签页都来一发，记了就是噪音；reset 是"重来"，
            # 之后所有读数都从零起，不知道这件事会把后面的日志全读歪。
            if ev.get("type") == "reset":
                _log("INFO", "overlay reset (virtual clock back to 0)")
            self._send(200, body, "application/json; charset=utf-8")
        except Exception as exc:                     # surface it in the page
            _log_exc(f"event {self.path} failed")
            self._send(400, json.dumps({"error": str(exc)}), "application/json; charset=utf-8")


def _probe(port, timeout=1.0):
    """What is answering on this port, as a dict. Never raises.

    {"sim": bool, "root", "dll_sha", "stale", "pid", "started"}

    The root matters: two checkouts of this repo can both be pointed at one
    port, and a second one used to bind-fail and exit "already running", so
    every request silently went to the *other* copy -- with a different lut/
    directory. That is a very confusing hour. So report which tree is serving.

    The dll_sha is what makes "do I need to replace it" answerable at all:
    a running instance holds the DLL it loaded, so an unchanged file means
    the new process has nothing to add and should get out of the way instead
    of killing a perfectly good server.
    """
    import json as _json
    import urllib.request

    info = {"sim": False, "root": "", "dll_sha": "", "stale": False,
            "pid": 0, "started": 0.0}
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/scene", timeout=timeout) as r:
            body = r.read(65536)
        if b'"menu"' not in body:
            return info
        sc = _json.loads(body)
    except Exception:
        return info
    info["sim"] = True
    info["root"] = sc.get("root", "")
    info["dll_sha"] = (sc.get("dll") or {}).get("sha256_8", "")
    info["stale"] = bool((sc.get("build") or {}).get("stale"))
    info["pid"] = int(sc.get("pid") or 0)
    info["started"] = float(sc.get("started") or 0)
    return info


def _already_serving(port, timeout=1.0):
    """(is_simulator, root_of_that_instance) -- kept for the call sites that
    only need those two. Use _probe() when the DLL matters."""
    info = _probe(port, timeout)
    return info["sim"], info["root"]


def _run_text(cmd, timeout=5):
    """Run a command and get its output as text, whatever the console encoding.

    Windows console tools (netstat, taskkill) emit the OEM code page -- on a
    Chinese system that is GBK, and decoding it as UTF-8 raises
    UnicodeDecodeError. Bytes in, lenient decode out.
    """
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except Exception:
        return ""
    raw = r.stdout or b""
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _pids_on_port(port):
    """PIDs listening on `port`, best effort, no third-party deps."""
    pids = set()
    if sys.platform == "win32":
        out = _run_text(["netstat", "-ano", "-p", "TCP"])
        if not out:
            return pids
        for line in out.splitlines():
            f = line.split()
            if len(f) >= 5 and f[3] == "LISTENING" and f[1].endswith(f":{port}"):
                if f[4].isdigit():
                    pids.add(int(f[4]))
    else:
        for cmd in (["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
                    ["fuser", f"{port}/tcp"]):
            out = _run_text(cmd)
            for tok in out.split():
                if tok.isdigit():
                    pids.add(int(tok))
            if pids:
                break
    pids.discard(os.getpid())
    return pids


def _ask_to_quit(port, timeout=5.0):
    """POST /shutdown; True once the port stops answering."""
    import urllib.request

    try:
        req = urllib.request.Request(
            f"http://{HOST}:{port}/shutdown", data=b"", method="POST",
            headers={"X-Sim-Evict": "1"})
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        return False
    for _ in range(int(timeout / 0.1)):
        time.sleep(0.1)
        if not _already_serving(port, timeout=0.2)[0]:
            return True
    return False


def _kill(pid):
    try:
        _log("INFO", f"hard-killing pid {pid} (it did not step aside)")
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           capture_output=True, timeout=5)
        else:
            os.kill(pid, 15)
        return True
    except Exception:
        _log_exc(f"could not kill pid {pid}")
        return False


def _evict(port, verbose=True):
    """Take the port from a previous instance of THIS checkout.

    Why kill instead of reusing it: the running process holds a7c_sim.dll mapped
    in memory. Rebuilding writes a new file, but the loaded image does not
    change, so "already running" means the page keeps showing the PREVIOUS
    build -- which is exactly why a fresh rebuild can appear to have no effect.
    Restarting the process is the only way to pick up a new DLL.

    A different checkout on the same port is NOT killed: that is somebody else's
    server, and silently terminating it would be worse than refusing to start.
    """
    running, root = _already_serving(port)
    if not running:
        return True
    if root and Path(root) != HERE.parent:
        _log("WARN", f"port {port} serves another checkout ({root}); not touching it")
        print(f"port {port} is served by a DIFFERENT checkout, not touching it:", file=sys.stderr)
        print(f"  it   = {root}", file=sys.stderr)
        print(f"  this = {HERE.parent}", file=sys.stderr)
        print(f"Use another port: python sim/server.py {port + 1}", file=sys.stderr)
        return False

    # Graceful first: the old instance exits 0, so nothing reports a crash.
    if _ask_to_quit(port):
        _log("INFO", f"previous instance on {port} stepped aside")
        if verbose:
            print(f"previous instance on port {port} stepped aside")
        return True

    pids = _pids_on_port(port)
    if not pids:
        _log("ERROR", f"port {port} busy but no PID found; stop it manually")
        print(f"port {port} is busy but its PID was not found; stop it manually",
              file=sys.stderr)
        return False
    for pid in pids:
        if verbose:
            print(f"replacing previous instance (pid {pid}) on port {port}")
        _kill(pid)
    for _ in range(60):
        time.sleep(0.1)
        if not _already_serving(port, timeout=0.2)[0]:
            _log("INFO", f"port {port} released by force")
            return True
    _log("ERROR", f"port {port} still busy after kill attempts")
    return False


def _open_browser(url):
    import webbrowser

    try:
        webbrowser.open(url)
    except Exception:
        pass


def main():
    # 第一个不是 flag 的参数才是端口：`server.py --restart` 也得能用，
    # 而 `int("--restart")` 会直接炸在启动的第一步。
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    port = int(args[0]) if args else PORT
    url = f"http://{HOST}:{port}/"

    # 停掉正在跑的实例，不用去 netstat 里翻 PID。
    # 走的是和接管同一条优雅退出路径（exit 0），所以不会在日志里伪装成崩溃。
    if "--stop" in sys.argv:
        info = _probe(port)
        if not info["sim"]:
            print(f"nothing is serving {url}")
            return 0
        if not _ask_to_quit(port):
            print(f"pid {info['pid']} did not step aside; "
                  f"stop it manually or try --restart next time")
            return 2
        print(f"stopped pid {info['pid']} on {url}")
        return 0

    if "--status" in sys.argv:
        info = _probe(port)
        if not info["sim"]:
            print(f"{url} -> nothing")
            return 1
        print(f"{url} -> pid {info['pid']}, dll {info['dll_sha'] or '?'}"
              f"{'  (STALE: rebuild needed)' if info['stale'] else ''}")
        print(f"  root {info['root']}")
        return 0

    # 进程的几条死法在这份日志里各有指纹，混不起来：
    #
    #   evicted + process exit, 无栈   -> 被新实例接管（最良性的一种）
    #   evicted, 无 exit, 无栈         -> 拿到 shutdown 后又被强杀；
    #                                     **本会话的后台任务被回收也会是这样**
    #                                     （实测：窗口关了、端口也放了，但
    #                                     atexit 没来得及跑）
    #   无 evicted, 有栈                -> 真崩溃，栈就在下面几行
    #   什么都没有                      -> 被外部强杀，连 atexit 都没跑
    _log("INFO", f"=== start on {HOST}:{port}  pid {os.getpid()} ===")
    atexit.register(lambda: _log("INFO", "process exit (normal path reached)"))

    # 只有一个实例，但"第二个怎么处理"分成两种情况 —— 这里以前一律接管，
    # 于是双击第二次就眼看着第一个窗口消失，像崩溃。
    #
    #   DLL 一样  -> 新进程什么都不多，接管只会白白弄死一个好好的服务器。
    #                **复用**：把浏览器指给已经在跑的那个，自己退出（exit 3）。
    #   DLL 不同  -> 只有这一种情况值得接管：旧进程手里是旧映像，不换就永远
    #                看不到新代码。这时才 evict。
    #
    # `--restart` 强制走接管那一条，给"我就是想从头来"留门。
    # 不同 checkout 仍然拒绝：那是别人的树，杀掉它比报错更糟。
    restart = "--restart" in sys.argv
    info = _probe(port)
    if info["sim"] and info["root"] and Path(info["root"]) != HERE.parent:
        _log("WARN", f"refused: port {port} serves another checkout ({info['root']})")
        print(f"simulator already running on {port}, but it serves a DIFFERENT checkout:")
        print(f"  it   = {info['root']}")
        print(f"  this = {HERE.parent}")
        print("  Requests would hit THAT tree. Use another port:")
        print(f"    python sim/server.py {port + 1}")
        return 2

    if info["sim"]:
        mine = _dll_digest(DLL)
        same = info["dll_sha"] and mine and info["dll_sha"] == mine
        if same and not restart:
            # 同版本复用。注意这里**不**发 shutdown，也不杀进程。
            _log("INFO", f"reuse: pid {info['pid']} already serves this exact build "
                         f"({mine}); no restart needed")
            print(f"already running on {url}  (pid {info['pid']}) with this exact build --")
            print("opening that one instead of replacing it.")
            print("  force a fresh start with:  python sim/server.py "
                  f"{port} --restart")
            if "--open" in sys.argv:
                _open_browser(url)       # 复用时要开，否则"什么都没发生"
            return 3

        why = "stale build" if info["stale"] else (
            "forced" if restart else
            f"loaded DLL {info['dll_sha'] or '?'} != on-disk {mine or '?'}")
        _log("INFO", f"takeover: pid {info['pid']} must go ({why})")

    if not _evict(port):
        _log("ERROR", f"could not take port {port}; giving up")
        return 2

    try:
        srv = ThreadingHTTPServer((HOST, port), Handler)
    except OSError as exc:
        _log("ERROR", f"cannot bind {HOST}:{port} -> {exc}")
        print(f"cannot bind {HOST}:{port} -> {exc}", file=sys.stderr)
        print("another program is using that port; try: python sim/server.py 8901", file=sys.stderr)
        return 2

    print(f"A7C host simulator: {url}   (Ctrl+C to stop)")
    st = build_status(force=True)
    if DLL.exists():
        print(f"  dll    : {DLL.name}  {DLL.stat().st_size} B  "
              f"sha {_dll_digest(DLL)}  {_stamp(DLL.stat().st_mtime)}")
    if st["origin"]:
        print(f"  source : {st['origin']}")
    if st["newest"]:
        print(f"  newest : {st['newest']}  {_stamp(st['newest_mtime'])}")
    # 启动横幅同时进日志：出事之后要能说出"当时加载的是哪一版"，而窗口已经关了。
    _log("INFO", f"serving {HERE.parent}")
    _log("INFO", "dll " + (f"{DLL.name} {DLL.stat().st_size} B sha {_dll_digest(DLL)}"
                           if DLL.exists() else "MISSING"))
    _log("INFO", f"source {st['origin'] or '?'}, newest {st['newest'] or '?'}")
    if st["stale"]:
        _log("WARN", "STALE: source is newer than the loaded DLL -- "
                     "everything served is the PREVIOUS build")
        print("")
        print("  !! STALE -- the source is newer than the DLL that is loaded.")
        print("     Everything you see from here runs the PREVIOUS build, so an")
        print("     edit that 'did nothing' probably never got compiled.")
        print("     Stop this server, then:  python sim/build.py")
        print("")
    sys.stdout.flush()      # a piped stdout is block-buffered; the banner is the point
    if "--open" in sys.argv:
        _open_browser(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        _log("INFO", "Ctrl+C")
        print("\nbye")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

