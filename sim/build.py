"""Build sim/build/a7c_sim.dll from the real overlay sources.

Needs a C compiler that targets x86-64 Windows. zig is used because it is a
single portable binary (`pip install ziglang`, or point A7C_ZIG at zig.exe).
No ARM toolchain is involved -- this is a host build, not a shippable artifact.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "sim" / "build" / "a7c_sim.dll"

SOURCES = [ROOT / "overlay" / "look_ui.c", ROOT / "overlay" / "look_menu.c",
           ROOT / "sim" / "sim_sony.c"]

ZIG_HINTS = [
    os.environ.get("A7C_ZIG", ""),
    # (a machine-local path was hardcoded here)
    str(Path(sys.prefix) / "Lib" / "site-packages" / "ziglang" / "zig.exe"),
]


def find_zig():
    for hint in ZIG_HINTS:
        if hint and Path(hint).exists():
            return str(hint)
    for name in ("zig", "zig.exe"):
        found = shutil.which(name)
        if found:
            return found
    return None


def main():
    force = "--force" in sys.argv
    if OUT.exists() and not force and OUT.stat().st_mtime > max(p.stat().st_mtime for p in SOURCES):
        print(f"up to date: {OUT.relative_to(ROOT)}")
        return 0
    zig = find_zig()
    if not zig:
        print("no C compiler found. `python -m pip install ziglang` or set A7C_ZIG.", file=sys.stderr)
        return 2
    OUT.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        zig, "cc", "-target", "x86_64-windows-gnu", "-shared", "-O1",
        "-DA7C_SIM",
        "-I", str(ROOT / "overlay"), "-I", str(ROOT / "sim"),
        "-o", str(OUT),
        *map(str, SOURCES),
        "-Wl,--export-all-symbols",
    ]
    print(" ".join(cmd))
    rc = subprocess.run(cmd).returncode
    if rc == 0:
        print(f"built {OUT.relative_to(ROOT)}  ({OUT.stat().st_size} B)")
        return 0

    # The usual failure is not a compile error: it is the linker being unable
    # to overwrite the DLL because a running server has it mapped. On Windows
    # that shows up as "Permission denied" / "failed to write output", and the
    # old DLL stays in place -- so the page keeps running stale code and every
    # source edit appears to do nothing. Say that out loud instead of leaving a
    # raw linker message.
    busy_port = _dll_in_use()
    if busy_port:
        print("", file=sys.stderr)
        print(f"The link failed because a simulator server is running on port",
              file=sys.stderr)
        print(f"{busy_port} and has {OUT.name} memory-mapped.", file=sys.stderr)
        print("The old DLL is still on disk, so the browser would keep running",
              file=sys.stderr)
        print("stale code. Stop the server first, then rebuild:", file=sys.stderr)
        print("", file=sys.stderr)
        print(f"  Windows:  netstat -ano | findstr :{busy_port}   (note the PID)",
              file=sys.stderr)
        print("            taskkill /PID <pid> /F", file=sys.stderr)
        print(f"  mac/linux: lsof -ti:{busy_port} | xargs kill", file=sys.stderr)
        print("", file=sys.stderr)
        print("Then: python sim/build.py --force && python sim/server.py 8900 --open",
              file=sys.stderr)
    return rc


def _dll_in_use():
    """Is a simulator server up on the default port, holding the old DLL?

    Renaming the file is not a usable probe on Windows: a mapped DLL can still
    be renamed (delete-on-close), so the rename succeeds while the link still
    fails. Asking the port is what actually correlates with the failure.
    """
    import urllib.request

    for port in (8900, 8899, 8901):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/scene",
                                        timeout=0.6) as r:
                if b'"menu"' in r.read(4096):
                    return port
        except Exception:
            continue
    return 0


if __name__ == "__main__":
    sys.exit(main())
