#!/usr/bin/env python3
"""One command to rebuild and restart the simulator.

    python sim/dev.py            # rebuild if sources changed, restart, open once
    python sim/dev.py --force    # rebuild even if up to date
    python sim/dev.py --stop     # just stop whatever is on the port

Why this exists
---------------
Updating used to be: Ctrl+C the console, run build.py, run server.py --open,
then close the stale browser tab it just spawned. Four steps, one of which
silently failed if the old process still held the library mapped.

This does the four steps in the only order that works:

    1. ask the old instance to exit (so the library is unmapped)
    2. rebuild
    3. start a new instance on the same port
    4. open a browser ONLY if none was open on that port before

The URL never changes, so once a tab exists it is the tab. Step 4 skips the
popup on every restart after the first, which is what made the tab bar fill
with duplicates.

Source location
---------------
build.py reads the overlay from the main project. Pass --from DIR, or set
A7C_UPSTREAM, when that checkout is not a sibling of this repo. If neither is
given and no sibling exists, the build fails loudly -- there is deliberately
no vendored copy to fall back on (see build.py's docstring).
"""
import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
PORT = 8900


def serving(port, timeout=0.8):
    """(is_ours, root) for whatever answers on the port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/scene",
                                    timeout=timeout) as r:
            body = r.read(65536)
        if b'"menu"' not in body:
            return False, ""
        try:
            return True, json.loads(body).get("root", "")
        except Exception:
            return True, ""
    except Exception:
        return False, ""


def stop(port, verbose=True):
    """Stop the instance on `port` if it belongs to this checkout."""
    running, root = serving(port)
    if not running:
        return True
    if root and Path(root) != ROOT:
        print(f"port {port} belongs to a different checkout ({root}); leaving it alone.")
        return False
    # Graceful exit first so nothing reports a crash.
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/shutdown",
                                     data=b"", method="POST",
                                     headers={"X-Sim-Evict": "1"})
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        pass
    import time
    for _ in range(50):
        time.sleep(0.1)
        if not serving(port, timeout=0.2)[0]:
            if verbose:
                print(f"stopped previous instance on {port}")
            return True
    print(f"could not stop the instance on {port}; close its window manually.",
          file=sys.stderr)
    return False


def main():
    ap = argparse.ArgumentParser(description="Rebuild and restart the simulator.")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--from", dest="src", help="directory of the main project src/")
    ap.add_argument("--force", action="store_true", help="rebuild even if up to date")
    ap.add_argument("--stop", action="store_true", help="stop the server and exit")
    args = ap.parse_args()

    if args.stop:
        return 0 if stop(args.port) else 2

    # Did a tab exist before we touched anything? That decides the popup.
    had_tab = serving(args.port)[0]

    if not stop(args.port):
        return 2

    build = [sys.executable, str(HERE / "build.py")]
    if args.force:
        build.append("--force")
    if args.src:
        build += ["--from", args.src]
    print("--- rebuild " + "-" * 40)
    rc = subprocess.run(build).returncode
    if rc != 0:
        print("\nbuild failed; not starting the server.", file=sys.stderr)
        if rc == 2:
            print("Point it at the main project:  python sim/dev.py --from /path/to/a7c-look-picker",
                  file=sys.stderr)
        return rc

    print("--- start " + "-" * 42)
    cmd = [sys.executable, str(HERE / "server.py"), str(args.port)]
    if not had_tab:
        cmd.append("--open")
    try:
        return subprocess.run(cmd).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
