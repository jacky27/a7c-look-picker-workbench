"""Build sim/build/a7c_sim.dll from the main project's overlay sources.

Needs a C compiler that targets x86-64 Windows. zig is used because it is a
single portable binary (`pip install ziglang`, or point A7C_ZIG at zig.exe).
No ARM toolchain is involved -- this is a host build, not a shippable artifact.

Where the source comes from
---------------------------
The overlay source is NOT vendored here. The main project carries the
`#ifdef A7C_SIM` blocks itself, so its `src/` compiles straight into this DLL:

    python sim/build.py --from ../A7C滤镜        (or set A7C_UPSTREAM)
    python sim/build.py                          (auto-detects a sibling checkout)

This repo used to keep a copy under overlay/. It was deleted on purpose: the
copy had silently fallen a version behind three times, and "parity" checks
existed only to detect that. Reading the real source has no such failure mode.
The cost is that this repo is no longer self-contained -- it needs the main
project next to it (or --from/A7C_UPSTREAM) to build or check anything.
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


def find_upstream(explicit):
    """Directory holding src/look_ui.c, or None."""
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
    """(source list, include dirs, description), or None when there is no source.

    Returning None instead of a fallback is deliberate: a silent fallback is how
    you end up editing one copy and building another.
    """
    arg = None
    for i, a in enumerate(sys.argv):
        if a == "--from" and i + 1 < len(sys.argv):
            arg = sys.argv[i + 1]
        elif a.startswith("--from="):
            arg = a.split("=", 1)[1]
    up = find_upstream(arg)
    if not up:
        return None
    return ([up / "src" / "look_ui.c", up / "src" / "look_menu.c",
             ROOT / "sim" / "sim_sony.c"],
            [up / "src", ROOT / "sim"],
            f"main project  {up}")

def zig_candidates():
    """Where zig might be, in the order worth trying.

    No absolute path with somebody's home directory in it: this file is
    committed, so a hardcoded `C:\\Users\\<name>\\...` publishes the user name
    and breaks for everyone else anyway. Everything here is derived from the
    environment, the running interpreter, or the repo.
    """
    out = []
    env = os.environ.get("A7C_ZIG", "")
    if env:
        out.append(Path(env))
    # pip install ziglang puts the binary inside the interpreter's packages.
    for base in (Path(sys.prefix), Path(sys.executable).parent.parent):
        out.append(base / "Lib" / "site-packages" / "ziglang" / "zig.exe")
        out.append(base / "lib" / "python" / f"3.{sys.version_info.minor}"
                   / "site-packages" / "ziglang" / "zig.exe")
    # A copy dropped next to the repo, for a machine with no pip package.
    out.append(ROOT / ".zig" / ("zig.exe" if os.name == "nt" else "zig"))
    return out


def find_zig():
    for hint in zig_candidates():
        try:
            if hint.is_file():
                return str(hint)
        except OSError:
            continue
    for name in ("zig", "zig.exe"):
        found = shutil.which(name)
        if found:
            return found
    return None


def main():
    force = "--force" in sys.argv
    picked = pick_sources()
    if not picked:
        print("No main project found -- this simulator no longer vendors the",
              file=sys.stderr)
        print("overlay source, so it has to read it from a checkout.", file=sys.stderr)
        print("", file=sys.stderr)
        print("  Point it at one:", file=sys.stderr)
        print("    python sim/build.py --from ../A7C滤镜", file=sys.stderr)
        print("    set A7C_UPSTREAM=E:\\path\\to\\A7C滤镜", file=sys.stderr)
        print("", file=sys.stderr)
        print("  The folder must contain src/look_ui.c, src/look_menu.c,", file=sys.stderr)
        print("  src/look_menu.h.", file=sys.stderr)
        return 2
    sources, includes, origin = picked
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
    """Is *this* checkout's server up, holding the old DLL?

    Renaming the file is not a usable probe on Windows: a mapped DLL can still
    be renamed (delete-on-close), so the rename succeeds while the link still
    fails. Asking the port is what actually correlates with the failure.

    But the main project ships the same simulator, so it answers /scene on 8899
    with an identically shaped payload -- and it maps ITS DLL, not ours. Naming
    it as the culprit sends you to kill the wrong process. So the port has to be
    confirmed by the `root` field the server reports: same shape, different tree
    means somebody else's server, not our lock.
    """
    import json
    import urllib.request

    mine = Path(ROOT)
    for port in (8900, 8901, 8902, 8899):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/scene",
                                        timeout=0.6) as r:
                body = r.read(65536)
        except Exception:
            continue
        if b'"menu"' not in body:
            continue
        try:
            root = json.loads(body).get("root") or ""
        except Exception:
            root = ""
        # No root field (older build) means ownership is unknown -- assume it is
        # ours, since a false "probably this" beats a silent stale-DLL link.
        if root and Path(root) != mine:
            continue
        return port
    return 0


if __name__ == "__main__":
    sys.exit(main())
