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
    return rc


if __name__ == "__main__":
    sys.exit(main())
