"""Local simulator server: click the real overlay in a browser.

    python sim/server.py            # then open http://127.0.0.1:8900

The page is only a canvas + event source. Every click, every MENU hold and the
clock advance go through sim/build/a7c_sim.dll, which contains the shipping
src/look_ui.c and src/look_menu.c compiled with A7C_SIM. So what you poke at is
the real state machine and the real draw code -- not a JavaScript re-model of it.
"""
import io
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from simlib import Sim  # noqa: E402
import grade as grade_mod  # noqa: E402

# 8900, not 8899: this repo was split out of the main project, whose own
# simulator still defaults to 8899. Both listening on the same port means the
# page silently talks to whichever started first -- and since the two trees can
# be at different versions, the result is a page reading fields the other DLL
# does not have. That shows up as a screen that stops updating for no stated
# reason. A separate default makes the collision impossible.
HOST, PORT = "127.0.0.1", 8900
TICK_MS = 16

_sim = Sim()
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


def plate(slot, fmt="jpg"):
    """Encoded bytes for look `slot` at full strength, graded from the current base.

    If sim/lut/<slot>.cube exists the look is the REAL 3D LUT applied with
    trilinear interpolation; otherwise it falls back to the hand-tuned
    approximation in grade.py. The base is the user's uploaded photo when there
    is one, otherwise the built-in still life. Slot 0 is the untouched frame.
    """
    import render

    key = (slot, fmt, render.USER_PLATE or "", _lut_stamp[0])
    with _plates_lock:
        hit = _plates.get(key)
        if hit:
            return hit
    # Grading is ~5 ms (or ~100 ms for a .cube) and encoding ~1.5 ms; do it
    # outside the lock so a slow request cannot block the scene polling.
    base = render.base_image()
    lut = cube_for(slot) if slot else None
    if lut is not None:
        img = lut.apply(base)
    else:
        img = grade_mod.grade(base, slot, 10) if slot else base
    data = _encode(img, fmt)
    with _plates_lock:
        _plates[key] = data
    return data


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


def advance():
    """Advance the virtual clock by however long real time has passed.

    A leftover fraction is carried over, so holding MENU for 2 real seconds
    really does produce 2 seconds of tick time (the hold needs 2000 ms).
    """
    global _last_real, _residual
    now = time.monotonic()
    delta = (now - _last_real) * 1000.0 + _residual
    _last_real = now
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
    sc["lut"] = {
        "mode": "cube" if sc["slot"] > 0 and cube_for(sc["slot"]) else "approx",
        "available": sorted(p.stem for p in LUT_DIR.glob("*.cube")) if LUT_DIR.exists() else [],
    }
    sc["blend"] = round(grade_mod.strength_blend(sc["menu"]["strength"]) * 100)
    sc["plate"] = {
        "user": bool(render.USER_PLATE),
        "name": render.USER_PLATE_NAME,
        "stamp": _plate_stamp[0],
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
    elif kind == "reset":
        _sim.reset()
        _history.clear()
        globals()["_last_real"] = time.monotonic()
        globals()["_residual"] = 0.0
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
        elif m := re.fullmatch(r"/plate/(\d+)\.(jpg|png)", path):
            slot = int(m.group(1))
            fmt = m.group(2)
            if not 0 <= slot <= 18:
                self._send(404, "no such look", "text/plain; charset=utf-8")
                return
            ctype = "image/jpeg" if fmt == "jpg" else "image/png"
            self._send(200, plate(slot, fmt), ctype)
        elif path == "/scene":
            with _lock:
                advance()
                body = json.dumps(scene_payload())
            self._send(200, body, "application/json; charset=utf-8")
        else:
            self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/upload":
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                with _lock:
                    info = load_user_plate(body.get("image", ""), body.get("name", ""))
                    _plate_stamp[0] += 1
                    info["stamp"] = _plate_stamp[0]
                self._send(200, json.dumps(info), "application/json; charset=utf-8")
            except Exception as exc:
                self._send(400, json.dumps({"error": str(exc)}), "application/json; charset=utf-8")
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
        if path == "/plate/reset":
            import render
            with _lock:
                render.clear_user_plate()
                _plate_stamp[0] += 1
                with _plates_lock:
                    _plates.clear()
                prefetch_plates()
            self._send(200, json.dumps({"ok": True, "stamp": _plate_stamp[0]}),
                       "application/json; charset=utf-8")
            return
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


def _open_browser(url):
    import webbrowser

    try:
        webbrowser.open(url)
    except Exception:
        pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    url = f"http://{HOST}:{port}/"

    # Second double-click while it is already running: do not crash with
    # "address in use" -- just bring the page back up. But if the instance that
    # owns the port is a DIFFERENT checkout, say so loudly: otherwise edits in
    # this tree appear to have no effect and you debug the wrong code.
    running, root = _already_serving(port)
    if running:
        mine = str(HERE.parent)
        print(f"simulator already running -> {url}")
        if not root:
            print("  WARNING: that instance does not report which tree it serves")
            print("           (older copy?). If your edits seem to do nothing,")
            print("           stop it and start this one:")
            print("           python sim/server.py 8901")
        elif Path(root) != Path(mine):
            print("  WARNING: that instance serves a DIFFERENT checkout:")
            print(f"           it   = {root}")
            print(f"           this = {mine}")
            print("  Requests hit THAT tree, not this one.")
            print("  Stop it first, or use another port: python sim/server.py 8901")
        _open_browser(url)
        return 0

    try:
        srv = ThreadingHTTPServer((HOST, port), Handler)
    except OSError as exc:
        print(f"cannot bind {HOST}:{port} -> {exc}", file=sys.stderr)
        print("another program is using that port; try: python sim/server.py 8901", file=sys.stderr)
        return 2

    print(f"A7C host simulator: {url}   (Ctrl+C to stop)")
    if "--open" in sys.argv:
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

