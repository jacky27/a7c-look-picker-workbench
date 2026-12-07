#!/usr/bin/env python3
"""Run the main project's layout checker against the real overlay source.

    python tools/check_ui_layout.py
    python tools/check_ui_layout.py --from ../a7c-look-picker

The check itself lives in the main project (tools/check_ui_layout.py there). It
stopped being worth copying: the copy had to be path-rewritten on every sync
(src/ -> overlay/), and when upstream moved a line those rewrites silently
stopped applying -- the copied checker then read a stale file and reported a
real failure as a pass.

Now that overlay/ is gone, there is nothing to rewrite: this repo compiles and
checks the main project's source in place, so it just runs that project's own
checker. One implementation, no drift.
"""
import sys
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CANDIDATES = ("../a7c-look-picker", "../a7c-look-picker-main")


def find_upstream(explicit=None):
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_absolute():
            p = (ROOT / p).resolve()
        return p if (p / "src" / "look_ui.c").exists() else None
    for rel in CANDIDATES:
        p = (ROOT / rel).resolve()
        if (p / "src" / "look_ui.c").exists():
            return p
    return None


def main():
    arg = None
    for i, a in enumerate(sys.argv):
        if a == "--from" and i + 1 < len(sys.argv):
            arg = sys.argv[i + 1]
        elif a.startswith("--from="):
            arg = a.split("=", 1)[1]

    up = find_upstream(arg)
    if not up:
        print("no main project checkout found. Pass --from <path>.\n"
              "The layout check reads its source from there.", file=sys.stderr)
        return 2

    script = up / "tools" / "check_ui_layout.py"
    if not script.exists():
        print(f"the main project has no {script}", file=sys.stderr)
        return 2

    print(f"running {script}\n", flush=True)
    r = subprocess.run([sys.executable, str(script)], cwd=str(up))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
