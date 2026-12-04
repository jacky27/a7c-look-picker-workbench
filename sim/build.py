"""Build sim/build/a7c_sim.dll from the real overlay sources.

Needs a C compiler that targets x86-64 Windows. zig is used because it is a
single portable binary (`pip install ziglang`, or point A7C_ZIG at zig.exe).
No ARM toolchain is involved -- this is a host build, not a shippable artifact.

Where the overlay source comes from
-----------------------------------
The main project already carries the `#ifdef A7C_SIM` blocks, so its `src/` can
be compiled straight into this DLL -- no copy needed, no drift possible. That is
the preferred mode when the main project is on disk:

    python sim/build.py --from ../A7C滤镜        (or set A7C_UPSTREAM)
    python sim/build.py                          (falls back to overlay/)

`overlay/` stays as the self-contained fallback for a checkout without the main
project (CI, a fresh clone). Which one got used is always printed, because
"my edit did nothing" almost always means the build read the other copy.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "sim" / "build" / "a7c_sim.dll"

# Candidate main-project locations, tried only when neither --from nor
# A7C_UPSTREAM says where to look.
UPSTREAM_CANDIDATES = ("../A7C滤镜", "../a7c-look-picker", "../α7C滤镜")

SOURCES_OVERLAY = [ROOT / "overlay" / "look_ui.c", ROOT / "overlay" / "look_menu.c",
                   ROOT / "sim" / "sim_sony.c"]


def find_upstream(explicit):
    """Directory holding src/look_ui.c, or None to use the overlay copy."""
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_absolute():
            p = (ROOT / p).resolve()
        return p if (p / "src" / "look_ui.c").exists() else None
    env = os.environ.get("A7C_UPSTREAM", "")
    if env:
        return find_upstream(env)
    for rel in UPSTREAM_CANDIDATES:
        p = (ROOT / rel).resolve()
        if (p / "src" / "look_ui.c").exists():
            return p
    return None


def pick_sources():
    """(source list, include dirs, description) for whichever mode applies."""
    arg = None
    for i, a in enumerate(sys.argv):
        if a == "--from" and i + 1 < len(sys.argv):
            arg = sys.argv[i + 1]
        elif a.startswith("--from="):
            arg = a.split("=", 1)[1]
    up = find_upstream(arg)
    if up:
        return ([up / "src" / "look_ui.c", up / "src" / "look_menu.c",
                 ROOT / "sim" / "sim_sony.c"],
                [up / "src", ROOT / "sim"],
                f"main project  {up}")
    return (SOURCES_OVERLAY, [ROOT / "overlay", ROOT / "sim"],
            f"overlay copy  {ROOT / 'overlay'}  (no main project found)")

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
    sources, includes, origin = pick_sources()
    if OUT.exists() and not force and OUT.stat().st_mtime > max(p.stat().st_mtime for p in sources):
        print(f"up to date: {OUT.relative_to(ROOT)}")
        print(f"  from {origin}")
        return 0
    zig = find_zig()
    if not zig:
        print("no C compiler found. `python -m pip install ziglang` or set A7C_ZIG.", file=sys.stderr)
        return 2
    OUT.parent.mkdir(parents=True, exist_ok=True)
    inc_args = []
    for i in includes:
        inc_args += ["-I", str(i)]
    cmd = [
        zig, "cc", "-target", "x86_64-windows-gnu", "-shared", "-O1",
        "-DA7C_SIM",
        *inc_args,
        "-o", str(OUT),
        *map(str, sources),
        "-Wl,--export-all-symbols",
    ]
    print(f"source: {origin}")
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
