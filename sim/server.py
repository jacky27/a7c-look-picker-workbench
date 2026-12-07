"""Local simulator server: click the real overlay in a browser.

    python sim/server.py            # then open http://127.0.0.1:8900

The page is only a canvas + event source. Every click, every MENU hold and the
clock advance go through sim/build/a7c_sim.dll, which contains the shipping
src/look_ui.c and src/look_menu.c compiled with A7C_SIM. So what you poke at is
the real state machine and the real draw code -- not a JavaScript re-model of it.
"""
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# Where the fake SD card lives. Set before the dylib is loaded so the C side
# picks it up on first use. Kept inside build/ because it is scratch state, and
# kept OUT of the repo's tracked files so a power-cut test cannot leave a
# stray log in `git status`. A7C_SIM_ROOT overrides it for a throwaway run.
os.environ.setdefault("A7C_SIM_ROOT", str(HERE / "build" / "sdcard"))

from simlib import Sim, DLL  # noqa: E402
import grade as grade_mod  # noqa: E402
import build as build_mod  # noqa: E402  (sim/build.py -- path config + compile)
import preset as preset_mod  # noqa: E402  (user presets: params + .cube)
import media as media_mod  # noqa: E402  (viewfinder source photos)

# The user preset currently layered on top of the camera look, if any.
#   _live_preset  the document itself (params + lut), used by plate()
#   _active_preset  its slug, so the panel can show which one is loaded.
# Kept separate from the look/strength state because they are different
# things: the look is what the overlay pushes into the kernel, a preset is
# host-side colour work that the camera knows nothing about.
_live_preset = [None]
_active_preset = [""]

# The live grading state survives a restart.
#
# Without this, reloading the page (or the dev loop restarting the server on
# every source change) threw away whatever had been dialled in -- which made
# the panel useless for the one thing it exists for: trying a grade and
# comparing it against the camera look. Written on every change, read once at
# import; it is a few hundred bytes, and losing it is worse than the write.
_STATE_PATH = HERE / "media" / "grading.json"


def _save_grading():
    try:
        _STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STATE_PATH.with_suffix(".json.part")
        tmp.write_text(json.dumps({
            "params": (_live_preset[0] or {}).get("params"),
            "lut": (_live_preset[0] or {}).get("lut", ""),
            "active": _active_preset[0],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(_STATE_PATH)
    except OSError:
        pass          # a read-only tree is not an error worth failing a request


def _load_grading():
    try:
        doc = json.loads(_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    params = doc.get("params")
    if isinstance(params, dict) and any(params.values()):
        _live_preset[0] = {"params": preset_mod._clean(params),
                           "lut": doc.get("lut") or ""}
    if doc.get("active"):
        _active_preset[0] = str(doc["active"])

# 8900, not 8899: this repo was split out of the main project, whose own
# simulator still defaults to 8899. Both listening on the same port means the
# page silently talks to whichever started first -- and since the two trees can
# be at different versions, the result is a page reading fields the other DLL
# does not have. That shows up as a screen that stops updating for no stated
# reason. A separate default makes the collision impossible.
HOST, PORT = "127.0.0.1", 8900
TICK_MS = 16

# How much real time a single advance() is allowed to replay. See advance():
# a backgrounded tab comes back with a huge delta, and catching all of it up
# while holding the request lock is what made the page look hung.
CATCHUP_BUDGET_MS = 600 * TICK_MS      # 9.6 s of virtual time

_sim = Sim()
_lock = threading.Lock()
_last_real = time.monotonic()
# Leftover fraction of a tick, carried between calls so a 2 s hold really is
# 2 s of virtual time. Must exist before the first advance(): it is read with
# `global` inside advance() and a bare read of an undefined global raises
# NameError rather than defaulting to 0 -- which is how /event started
# answering HTTP 400 "name '_residual' is not defined" after a refactor moved
# the line that created it.
_residual = 0.0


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


_digest_cache = {}          # path -> (mtime_ns, size, hex8)


def _dll_digest(path):
    """Short content hash of the DLL, so the page can tell builds apart.

    Cached on (mtime, size). This is called from scene_payload(), which the page
    hits every 90 ms -- hashing the whole file each time cost ~70 ms on a 41 KB
    dylib and left almost no budget for anything else, which is how the page
    ended up wedged behind its own polling. The file only changes when a build
    lands, and that always moves the mtime, so the cache cannot go stale.
    """
    try:
        st = path.stat()
    except OSError:
        return ""
    key = (st.st_mtime_ns, st.st_size)
    hit = _digest_cache.get(str(path))
    if hit and hit[0] == key:
        return hit[1]
    try:
        h = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
    except OSError:
        return ""
    _digest_cache[str(path)] = (key, h)
    return h


_lut_cache = {"key": None, "names": []}


def _lut_names():
    """Stems of lut/*.cube, cached on the directory's mtime.

    Same reason as the digest: this ran inside every poll, and a directory
    glob on an exFAT volume is not free. Also skips the macOS AppleDouble
    files (._name.cube) that the volume conjures up, which would otherwise
    show up as phantom LUTs in the page.
    """
    try:
        mtime = LUT_DIR.stat().st_mtime_ns
    except OSError:
        return []
    if _lut_cache["key"] == mtime:
        return _lut_cache["names"]
    names = sorted(p.stem for p in LUT_DIR.glob("*.cube")
                   if not p.name.startswith("._"))
    _lut_cache["key"] = mtime
    _lut_cache["names"] = names
    return names


# ---------------------------------------------------------------------------
# Rebuild on demand (the page's 刷新 button).
#
# A running process cannot pick up a rebuilt dylib by itself: the old image
# stays mapped, so calls keep going to the previous code and every source edit
# looks like it did nothing. The only reliable way to load new bytes is to drop
# the handle and open the file again, which is what rebuild() does:
#
#   1. del the Sim, so ctypes closes the handle (the dlopen refcount hits 0)
#   2. compile into build/a7c_sim.<ext>
#   3. construct a fresh Sim, which dlopen()s the new file
#
# If step 2 fails the OLD library is gone from memory but still on disk, so we
# try to bring the previous build back up rather than leaving the page dead --
# a failed rebuild should cost you the change, not the session.
# ---------------------------------------------------------------------------
_rebuild_lock = threading.Lock()
_last_rebuild = {"ok": None, "at": 0.0, "log": "", "source": ""}


def _compile(upstream, force=True):
    """Run build.py in a subprocess. Returns (ok, output text).

    A subprocess, not an import: build.py exits the interpreter on some paths
    and mutates its own module state as it goes. Isolating it keeps a failed
    compile from taking the server down with it.
    """
    cmd = [sys.executable, str(HERE / "build.py")]
    if force:
        cmd.append("--force")
    if upstream:
        cmd += ["--from", str(upstream)]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=180)
    except subprocess.TimeoutExpired:
        return False, "compiler timed out after 180 s"
    out = (r.stdout or b"").decode("utf-8", "replace")
    err = (r.stderr or b"").decode("utf-8", "replace")
    return r.returncode == 0, (out + err).strip()


def rebuild(upstream=None):
    """Recompile from `upstream` (or the saved path) and reload the dylib."""
    global _sim
    with _rebuild_lock:
        target = upstream or build_mod.configured_upstream()

        # Validate BEFORE saving. Writing the path first (the obvious order)
        # meant one typo in the box left sim.local.json pointing at a directory
        # that does not exist, so the NEXT launch failed too -- the mistake
        # outlived the session that made it. The path only becomes permanent
        # once it has produced a working build.
        if upstream:
            p = Path(upstream).expanduser()
            if not p.is_absolute():
                return {"ok": False, "source": upstream,
                        "log": f"{upstream} is not an absolute path"}
            if not (p / "src" / "look_ui.c").exists():
                return {"ok": False, "source": upstream,
                        "log": f"{p} has no src/look_ui.c -- that directory is "
                               f"not the main project.\n"
                               f"Give the folder that CONTAINS src/, "
                               f"e.g. .../a7c-look-picker (not .../a7c-look-picker/src)."}
            target = str(p.resolve())

        previous = build_mod.configured_upstream()

        with _lock:
            ok, log = _compile(target)
            if not ok:
                _last_rebuild.update(ok=False, at=time.time(), log=log,
                                     source=target or "")
                return {"ok": False, "log": log, "source": target or ""}

            # New bytes are on disk. Drop the old handle and open the new file.
            old = _sim
            try:
                _sim = Sim()
            except Exception as exc:
                # Put the previous build back so the page keeps working.
                _sim = old
                msg = f"built, but loading the new library failed: {exc}"
                _last_rebuild.update(ok=False, at=time.time(), log=msg,
                                     source=target or "")
                return {"ok": False, "log": msg, "source": target or ""}
            del old

            globals()["_last_real"] = time.monotonic()
            globals()["_residual"] = 0.0
            _history.clear()

            # The build worked, so the path is now worth keeping.
            if upstream and target != previous:
                try:
                    build_mod.remember_upstream(target)
                except OSError as exc:
                    log += f"\n(built, but could not save the path: {exc})"

            dll = DLL
            info = {"ok": True, "log": log, "source": target or "",
                    "size": dll.stat().st_size if dll.exists() else 0,
                    "mtime": dll.stat().st_mtime if dll.exists() else 0,
                    "digest": _dll_digest(dll)}
            _last_rebuild.update(ok=True, at=time.time(), log=log,
                                 source=target or "")
            return info


def _encode(img, fmt):
    buf = io.BytesIO()
    if fmt == "png":
        img.save(buf, "PNG", optimize=False, compress_level=1)   # speed over size
    else:
        img.save(buf, "JPEG", quality=PLATE_QUALITY, optimize=False, subsampling=1)
    return buf.getvalue()


LUT_DIR = HERE.parent / "lut"   # <repo>/lut, same place the README points at


def cube_for(slot):
    """The real .cube LUT for this look, or None.

    Looked up by slot number, either as a bare stem (13.cube) or with the look's
    name appended (13-Velvia.cube) -- the converter names files the second way so
    the directory is readable, and a hand-dropped file is usually the first.
    """
    import cube as cube_mod

    cands = [LUT_DIR / f"{slot:02d}.cube", LUT_DIR / f"{slot}.cube",
             LUT_DIR / f"slot{slot}.cube"]
    # Named form: <slot>-<anything>.cube
    cands += sorted(LUT_DIR.glob(f"{slot:02d}-*.cube"))
    for p in cands:
        if not p.exists():
            continue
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
    is one, otherwise the built-in still life. Slot 0 is the untouched frame.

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

    # The user preset sits on top of whatever the camera look produced. It is
    # deliberately last: the look emulates the kernel, the preset is the user's
    # own grade, and reversing the order would let a preset cancel out the look
    # it is supposed to be judged against.
    live = _live_preset[0]
    if live:
        import cube as cube_mod
        pl = None
        stem = (live.get("lut") or "").strip()
        if stem:
            p = preset_mod.lut_path(stem)
            if p is not None:
                pl = _cubes.get(p.name)
                if pl is None:
                    try:
                        pl = cube_mod.load_any(p)
                    except (OSError, ValueError):
                        pl = None
                    if pl is not None:
                        _cubes[p.name] = pl
        img = grade_mod.apply_preset(img, live.get("params"), pl)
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
        for slot in range(0, 19):
            try:
                plate(slot, "jpg")
            except Exception:
                pass

    t = threading.Thread(target=work, name="plate-prefetch", daemon=True)
    t.start()
    return t


def advance():
    """Advance the virtual clock by however long real time has passed.

    A leftover fraction is carried over, so holding MENU for 2 real seconds
    really does produce 2 seconds of tick time (the hold needs 2000 ms).

    The cap matters for a different reason: this is called under the same lock
    that serialises every request. Coming back to a tab that has been in the
    background for a minute means delta ~= 60000 ms, i.e. 3750 ticks -- each
    one a full sim_tick plus UI relayout. That ran for seconds while holding
    the lock, so every other request queued behind it and the page looked
    hung. A gap that large is not "time we need to catch up on" -- nobody was
    watching. Clamp it, and say so via the clock rather than freezing.
    """
    global _last_real, _residual
    now = time.monotonic()
    delta = (now - _last_real) * 1000.0 + _residual
    _last_real = now
    # 600 ticks == 9.6 s of virtual time. Enough to honour any real hold
    # (MENU needs 2 s); far below the multi-second stalls that wedged the page.
    if delta > CATCHUP_BUDGET_MS:
        delta = CATCHUP_BUDGET_MS
        _residual = 0.0
    steps = int(delta // TICK_MS)
    _residual = delta - steps * TICK_MS
    for _ in range(min(steps, 600)):
        _sim.run(TICK_MS, step=TICK_MS)
    return delta


def scene_payload():
    import render

    sc = _sim.scene()
    sc["history"] = _history[-8:]
    sc["clock"] = _sim.t
    sc["model"] = "A7C LOOK Picker v3 (host sim)"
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
    sc["started"] = _STARTED
    sc["lut"] = {
        "mode": "cube" if sc["slot"] > 0 and cube_for(sc["slot"]) else "approx",
        "available": _lut_names(),
    }
    sc["blend"] = round(grade_mod.strength_blend(sc["menu"]["strength"]) * 100)
    sc["plate"] = {
        "user": bool(render.USER_PLATE),
        "name": render.USER_PLATE_NAME,
        "stamp": _plate_stamp[0],
    }
    sc["sdcard"] = _sdcard_state()
    return sc


def _sdcard_state():
    """What survives a power cut, read straight off the fake card.

    The point of the cold-boot feature is not the button, it is being able to
    say what the camera would have found in /setting/zvc/ on the next boot.
    So this reads the files, not a variable that the wipe also resets.
    """
    root = getattr(_sim, "sdcard_root", "") or ""
    out = {"root": root, "power": bool(getattr(_sim, "has_power", False)),
           "files": []}
    if not root:
        return out
    base = Path(root) / "setting" / "zvc"
    try:
        for p in sorted(base.glob("*.log")):
            try:
                st = p.stat()
                with p.open("rb") as f:
                    tail = f.read()[-4096:]
                lines = [ln for ln in tail.decode("utf-8", "replace").splitlines() if ln]
            except OSError:
                continue
            out["files"].append({"name": p.name, "bytes": st.st_size,
                                 "lines": len(lines), "tail": lines[-3:]})
    except OSError:
        pass
    return out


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
    elif kind == "reset":
        _sim.reset()
        _history.clear()
        globals()["_last_real"] = time.monotonic()
        globals()["_residual"] = 0.0
    elif kind == "power_cut":
        # Pull the battery: RAM and open fds go, the fake SD card stays.
        _sim.cold_boot()
        _history.clear()
        globals()["_last_real"] = time.monotonic()
        globals()["_residual"] = 0.0
    elif kind == "format_card":
        _sim.format_card()
    else:
        raise ValueError(f"unknown event {kind}")
    sc = _sim.scene()
    if sc["applies"] and (not _history or _history[-1]["slot"] != sc["slot"]
                          or _history[-1]["applies"] != sc["applies"]):
        _history.append({"slot": sc["slot"], "packed": sc["packed"], "applies": sc["applies"]})
    return sc


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):   # keep the console readable
        pass

    def _send(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, (HERE / "sim.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/browse":
            # Server-side directory listing, for the folder picker.
            #
            # A browser cannot hand over a folder's absolute path -- <input
            # webkitdirectory> only gives relative names of the files inside,
            # and the File System Access API hides the real path entirely. So
            # the picking has to happen on the server: list, click, done.
            #
            # Loopback only (the bind is 127.0.0.1). Entries are directories
            # only: this exists to choose a project root, and showing every
            # file in a 200 GB tree to find one folder is not a picker.
            q = parse_qs(urlparse(self.path).query)
            raw = (q.get("dir") or [""])[0]
            try:
                here = Path(raw).expanduser() if raw else Path.home()
                here = here.resolve()
            except (OSError, RuntimeError):
                here = Path.home()
            items, err = [], ""
            try:
                for child in sorted(here.iterdir(), key=lambda p: p.name.lower()):
                    if child.name.startswith("."):
                        continue
                    try:
                        if not child.is_dir():
                            continue
                    except OSError:
                        continue
                    items.append({
                        "name": child.name,
                        "path": str(child),
                        # A directory that already holds src/look_ui.c is the
                        # thing being looked for; marking it here saves the user
                        # clicking into every candidate to check.
                        "project": (child / "src" / "look_ui.c").exists(),
                    })
            except OSError as exc:
                err = str(exc)
            # Shortcuts, because the default landing spot (home) is rarely
            # where the project is. /Volumes is not inside /Users at all, so an
            # external drive is unreachable without walking up to / first --
            # which is a fine thing to know and a terrible thing to require.
            links = [{"name": "主目录", "path": str(Path.home())}]
            for label, pth in (("桌面", Path.home() / "Desktop"),
                               ("文稿", Path.home() / "Documents"),
                               ("下载", Path.home() / "Downloads"),
                               ("磁盘", Path("/Volumes")),
                               ("根目录", Path("/"))):
                try:
                    if pth.is_dir():
                        links.append({"name": label, "path": str(pth)})
                except OSError:
                    pass

            self._send(200, json.dumps({
                "dir": str(here),
                "parent": str(here.parent) if here.parent != here else "",
                "home": str(Path.home()),
                "is_project": (here / "src" / "look_ui.c").exists(),
                "items": items,
                "links": links,
                "error": err,
            }, ensure_ascii=False), "application/json; charset=utf-8")
        elif path == "/upstream":
            # Where the sources come from right now, and whether that path still
            # holds src/look_ui.c. The page shows this so "which tree am I
            # actually looking at" never has to be guessed.
            saved = build_mod.configured_upstream()
            found = build_mod.find_upstream(None)
            ok = bool(saved) and (Path(saved) / "src" / "look_ui.c").exists()
            self._send(200, json.dumps({
                "configured": saved,
                "valid": ok,
                "active": str(found) if found else "",
                "needs_src": [str(Path(saved) / "src" / f)
                              for f in ("look_ui.c", "look_menu.c", "look_menu.h")] if saved else [],
                "last": _last_rebuild,
            }), "application/json; charset=utf-8")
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
        elif path == "/presets":
            self._send(200, json.dumps({
                "presets": preset_mod.listing(),
                "fields": preset_mod.FIELD_SPEC,
                "defaults": preset_mod.DEFAULTS,
                "active": _active_preset[0],
            }), "application/json; charset=utf-8")
        elif m := re.fullmatch(r"/media/(.+)\.jpg", path):
            fp = media_mod.path_of(m.group(1))
            if fp is None:
                self._send(404, "no such photo", "text/plain; charset=utf-8")
                return
            self._send(200, fp.read_bytes(), "image/jpeg")
        elif path == "/media":
            self._send(200, json.dumps({
                "items": media_mod.listing(),
                "selected": media_mod.selected(),
            }), "application/json; charset=utf-8")
        elif path == "/lutlist":
            # .cube files the user has imported, so the panel can offer them.
            names = []
            if preset_mod.LUT_DIR.is_dir():
                names = sorted(p.stem for p in preset_mod.LUT_DIR.glob("*.cube")
                               if not p.name.startswith("."))
            self._send(200, json.dumps({"luts": names}),
                       "application/json; charset=utf-8")
        else:
            self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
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
            self._send(200, '{"bye":true}', "application/json; charset=utf-8")
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if path == "/rebuild":
            # The 刷新 button. Reads the path from the request so the page can
            # change it and rebuild in one go; an empty body means "use what is
            # already configured".
            n = int(self.headers.get("Content-Length") or 0)
            upstream = ""
            try:
                if n:
                    upstream = (json.loads(self.rfile.read(n) or b"{}")
                                .get("upstream") or "").strip()
            except Exception:
                upstream = ""
            info = rebuild(upstream or None)
            # 200 even on a failed compile: the request was understood, the
            # answer is "no". The page decides what to show from info.ok.
            self._send(200, json.dumps(info), "application/json; charset=utf-8")
            return
        if path == "/preset/save":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                body = {}
            name = (body.get("name") or "").strip()
            if not name:
                self._send(400, json.dumps({"error": "name required"}),
                           "application/json; charset=utf-8")
                return
            doc = preset_mod.save(name, body.get("params"), body.get("note", ""),
                                  body.get("lut", ""))
            _lut_stamp[0] += 1               # plates cache depends on the LUT
            with _plates_lock:
                _plates.clear()
            self._send(200, json.dumps({"ok": True, "preset": doc}),
                       "application/json; charset=utf-8")
            return
        if path == "/preset/delete":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                name = json.loads(self.rfile.read(n) or b"{}").get("name", "")
            except ValueError:
                name = ""
            ok = preset_mod.delete(name) if name else False
            if _active_preset[0] == preset_mod.slug(name):
                _active_preset[0] = ""
            self._send(200, json.dumps({"ok": ok}),
                       "application/json; charset=utf-8")
            return
        if path == "/preset/apply":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                body = {}
            # Either a saved preset by name, or an ad-hoc parameter set while a
            # slider is being dragged -- the panel sends the latter on every
            # change, so it must not touch disk.
            if body.get("name"):
                doc = preset_mod.load(body["name"])
                if doc is None:
                    self._send(404, json.dumps({"error": "no such preset"}),
                               "application/json; charset=utf-8")
                    return
                _active_preset[0] = preset_mod.slug(body["name"])
                doc["stem"] = _active_preset[0]
            else:
                doc = {"params": preset_mod._clean(body.get("params")),
                       "lut": body.get("lut", ""), "name": ""}
                _active_preset[0] = ""
            _live_preset[0] = doc
            _lut_stamp[0] += 1
            with _plates_lock:
                _plates.clear()
            _save_grading()
            self._send(200, json.dumps({"ok": True, "active": doc}),
                       "application/json; charset=utf-8")
            return
        if path == "/media/add":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                import base64
                raw = base64.b64decode((body.get("data") or "")
                                       + "=" * (-len(body.get("data") or "") % 4))
                item = media_mod.add(raw, body.get("name", ""))
            except (ValueError, OSError) as exc:
                self._send(400, json.dumps({"error": str(exc)}),
                           "application/json; charset=utf-8")
                return
            # Select the new photo immediately: uploading it and then having to
            # pick it from a list is one step more than the action implies.
            media_mod.select(item["id"])
            with _lock:
                with _plates_lock:
                    _plates.clear()
            self._send(200, json.dumps({"ok": True, "item": item}),
                       "application/json; charset=utf-8")
            return
        if path == "/media/select":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                item_id = json.loads(self.rfile.read(n) or b"{}").get("id", "")
            except ValueError:
                item_id = ""
            sel = media_mod.select(item_id)
            with _lock:
                with _plates_lock:
                    _plates.clear()
            self._send(200, json.dumps({"ok": True, "selected": sel}),
                       "application/json; charset=utf-8")
            return
        if path == "/media/delete":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                item_id = json.loads(self.rfile.read(n) or b"{}").get("id", "")
            except ValueError:
                item_id = ""
            ok = media_mod.delete(item_id)
            with _lock:
                with _plates_lock:
                    _plates.clear()
            self._send(200, json.dumps({"ok": ok, "selected": media_mod.selected()}),
                       "application/json; charset=utf-8")
            return
        if path == "/preset/export":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                doc = preset_mod.export_doc(body.get("name", ""))
            except (ValueError, OSError) as exc:
                doc = None
            if doc is None:
                self._send(404, json.dumps({"error": "no such preset"}),
                           "application/json; charset=utf-8")
                return
            self._send(200, json.dumps(doc), "application/json; charset=utf-8")
            return
        if path == "/preset/import":
            # Two ways in, because the two callers differ:
            #   {"data": "<base64>"}  a browser upload -- it has the bytes, not a path
            #   {"path": "..."}      a local file, for scripts and the CLI
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                if body.get("data"):
                    import base64
                    raw = base64.b64decode(body["data"] + "=" * (-len(body["data"]) % 4))
                    # One drop zone takes both kinds, because from the user's
                    # side "a look to import" is one thing, not two. The file
                    # says which it is: JSON is a bundled preset (params + LUT),
                    # anything else is treated as a curve on its own.
                    head = raw.lstrip()[:1]
                    if head == b"{":
                        try:
                            doc = json.loads(raw.decode("utf-8"))
                        except (ValueError, UnicodeDecodeError) as exc:
                            raise ValueError(f"预设文件解析失败：{exc}")
                        saved, stem = preset_mod.import_doc(doc, body.get("name", ""))
                        result = {"ok": True, "kind": "preset",
                                  "preset": saved, "stem": stem}
                    else:
                        info = preset_mod.import_cube_bytes(raw, body.get("name", ""))
                        stem = info["stem"]
                        result = {"ok": True, "kind": "lut", "stem": stem}
                else:
                    stem = preset_mod.import_cube(body.get("path", ""), body.get("name", ""))
                    result = {"ok": True, "kind": "lut", "stem": stem}
            except Exception as exc:
                # Broad on purpose. An uncaught exception here does not become a
                # 500 -- the handler falls off the stack, the connection is
                # dropped, and the page can only say "failed" with no reason,
                # which is the least useful failure mode there is. Whatever a
                # malformed upload manages to raise, answer with it.
                self._send(400, json.dumps({"error": str(exc) or type(exc).__name__}),
                           "application/json; charset=utf-8")
                return
            with _lock:
                _cubes.clear()
                _lut_stamp[0] += 1
                with _plates_lock:
                    _plates.clear()
            self._send(200, json.dumps(result),
                       "application/json; charset=utf-8")
            return
        if path == "/preset/off":
            _active_preset[0] = ""
            _live_preset[0] = None
            _lut_stamp[0] += 1
            with _plates_lock:
                _plates.clear()
            _save_grading()
            self._send(200, json.dumps({"ok": True}), "application/json; charset=utf-8")
            return
        if path == "/lut/reload":
            with _lock:
                _cubes.clear()
                _lut_stamp[0] += 1
                with _plates_lock:
                    _plates.clear()
                prefetch_plates()
            self._send(200, json.dumps({"ok": True, "stamp": _lut_stamp[0]}),
                       "application/json; charset=utf-8")
            return
        # /upload and /plate/reset used to live here. Removed with the 取景图片
        # card: they only swapped the base photo, which changes nothing about
        # how the overlay behaves, and an endpoint nothing can reach is just a
        # surface to keep secure. A picture can still be dropped in as
        # sim/build/user-plate.png -- render.py picks that up on start.
        if path != "/event":
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            ev = json.loads(self.rfile.read(n) or b"{}")
            with _lock:
                advance()
                handle_event(ev)
                body = json.dumps(scene_payload())
            self._send(200, body, "application/json; charset=utf-8")
        except Exception as exc:                     # surface it in the page
            self._send(400, json.dumps({"error": str(exc)}), "application/json; charset=utf-8")


def _already_serving(port, timeout=1.0):
    """(is_simulator, root_of_that_instance) for whatever answers on this port.

    The root matters: two checkouts of this repo can both be pointed at one
    second one used to bind-fail and exit "already running", so every request
    silently went to the *other* copy -- with a different lut/ directory. That
    is a very confusing hour. So report which tree is actually serving.
    """
    import json as _json
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/scene", timeout=timeout) as r:
            body = r.read(65536)
        if b'"menu"' not in body:
            return False, ""
        try:
            return True, _json.loads(body).get("root", "")
        except Exception:
            return True, ""
    except Exception:
        return False, ""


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
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           capture_output=True, timeout=5)
        else:
            os.kill(pid, 15)
        return True
    except Exception:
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
        print(f"port {port} is served by a DIFFERENT checkout, not touching it:", file=sys.stderr)
        print(f"  it   = {root}", file=sys.stderr)
        print(f"  this = {HERE.parent}", file=sys.stderr)
        print(f"Use another port: python sim/server.py {port + 1}", file=sys.stderr)
        return False

    # Graceful first: the old instance exits 0, so nothing reports a crash.
    if _ask_to_quit(port):
        if verbose:
            print(f"previous instance on port {port} stepped aside")
        return True

    pids = _pids_on_port(port)
    if not pids:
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
            return True
    return False


def _open_browser(url):
    import webbrowser

    try:
        webbrowser.open(url)
    except Exception:
        pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    url = f"http://{HOST}:{port}/"

    # Put the previous session's grade back before the first request arrives.
    # Doing it here rather than at import time means a --show-from style probe
    # or a unit test importing this module does not silently pick up state
    # written by the last real run.
    _load_grading()

    # A previous instance on this port is taken over rather than reused: it
    # still has the OLD DLL mapped, so reusing it means every rebuild silently
    # does nothing. _evict() handles both cases -- same checkout gets replaced,
    # a different checkout is left alone and we refuse to start.
    running, root = _already_serving(port)
    if running and root and Path(root) != HERE.parent:
        print(f"simulator already running on {port}, but it serves a DIFFERENT checkout:")
        print(f"  it   = {root}")
        print(f"  this = {HERE.parent}")
        print("  Requests would hit THAT tree. Use another port:")
        print(f"    python sim/server.py {port + 1}")
        return 2

    # Was this port already ours before we started? If so a browser tab is
    # almost certainly open on it, and opening another one on every restart
    # just litters the tab bar with pages that all point at the same URL.
    # Replace the process, then tell the human to refresh the tab they already
    # have -- that is a cheaper action than closing a duplicate tab.
    had_instance = running

    if not _evict(port):
        return 2

    try:
        srv = ThreadingHTTPServer((HOST, port), Handler)
    except OSError as exc:
        print(f"cannot bind {HOST}:{port} -> {exc}", file=sys.stderr)
        print("another program is using that port; try: python sim/server.py 8901", file=sys.stderr)
        return 2

    print(f"A7C host simulator: {url}   (Ctrl+C to stop)")
    want_open = "--open" in sys.argv and "--no-open" not in sys.argv
    if want_open:
        if had_instance:
            # New build is live, but the old tab is showing the old page.
            print("")
            print("  A tab was already open on this port and has now been replaced.")
            print("  Go to that tab and refresh (Cmd+R / Ctrl+R) -- do not open a new one.")
            print("  Forcing a hard reload also picks up any sim.html edit:")
            print("    Cmd+Shift+R  /  Ctrl+Shift+R")
            print("")
        else:
            _open_browser(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

