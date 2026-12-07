"""Build the host simulator library from the overlay sources.

Needs a C compiler targeting the host platform. zig is used because it is a
single portable binary (`pip install ziglang`, or point A7C_ZIG at zig).
No ARM toolchain is involved -- this is a host build, not a shippable artifact.

Where the source comes from
---------------------------
The overlay source is NOT vendored here. The main project carries the
`#ifdef A7C_SIM` blocks itself, so its `src/` compiles straight into this
library:

    python sim/build.py --from ../a7c-look-picker   (or set A7C_UPSTREAM)
    python sim/build.py                             (auto-detects a sibling checkout)

This repo used to keep a copy under overlay/. It was deleted on purpose: the
copy had silently fallen a version behind three times, and "parity" checks
existed only to detect that. Reading the real source has no such failure mode.
The cost is that this repo is no longer self-contained -- it needs the main
project next to it (or --from/A7C_UPSTREAM) to build or check anything.
"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def lib_name():
    """Host library name for this platform -- the file ctypes will load."""
    if sys.platform == "win32":
        return "a7c_sim.dll"
    if sys.platform == "darwin":
        return "a7c_sim.dylib"
    return "a7c_sim.so"


def zig_target():
    """zig's triple for a HOST build (never the ARM camera toolchain)."""
    machine = platform.machine().lower()
    arch = "aarch64" if machine in ("arm64", "aarch64") else "x86_64"
    if sys.platform == "win32":
        return "x86_64-windows-gnu"
    if sys.platform == "darwin":
        return f"{arch}-macos"
    return f"{arch}-linux-gnu"


OUT = ROOT / "sim" / "build" / lib_name()

# Candidate main-project locations, tried only when neither --from nor
# A7C_UPSTREAM says where to look.
UPSTREAM_CANDIDATES = ("../a7c-look-picker", "../a7c-look-picker-main")

# Where the human's own choice is remembered, so it does not have to be passed
# on every command or exported into every shell.
#
# Deliberately NOT in the repo: the path is machine-specific (this one is a USB
# volume with a Chinese name in it), and a committed path would be wrong for
# everyone else. .gitignore covers it.
CONFIG_NAME = "sim.local.json"


def _config_path():
    return ROOT / CONFIG_NAME


def _read_config():
    """{'upstream': '/path/to/main project'} or {}."""
    import json
    try:
        return json.loads(_config_path().read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def configured_upstream():
    """The path the human saved, or "" if they have not set one."""
    return (_read_config().get("upstream") or "").strip()


def remember_upstream(path):
    """Save the human's choice. Called by `--set-from`, and by dev.py."""
    import json
    cfg = _read_config()
    cfg["upstream"] = str(Path(path).expanduser().resolve())
    _config_path().write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
                              "utf-8")
    return cfg["upstream"]



def find_upstream(explicit):
    """Directory holding src/look_ui.c, or None.

    Order, most specific first:
        1. --from DIR on this command line
        2. A7C_UPSTREAM in the environment (a one-off override)
        3. the path saved in sim.local.json by --set-from
        4. a sibling checkout, guessed from UPSTREAM_CANDIDATES
    """
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_absolute():
            p = (ROOT / p).resolve()
        return p if (p / "src" / "look_ui.c").exists() else None
    env = os.environ.get("A7C_UPSTREAM", "")
    if env:
        return find_upstream(env)
    saved = configured_upstream()
    if saved:
        return find_upstream(saved)
    for rel in UPSTREAM_CANDIDATES:
        p = (ROOT / rel).resolve()
        if (p / "src" / "look_ui.c").exists():
            return p
    return None


def sources_for(upstream):
    """(sources, includes, description) for an explicit main-project dir.

    Split out of pick_sources() so a caller that is not a command line -- the
    server's rebuild endpoint -- can drive a build without faking sys.argv.
    """
    up = Path(upstream)
    return ([up / "src" / "look_ui.c", up / "src" / "look_menu.c",
             ROOT / "sim" / "sim_sony.c"],
            [up / "src", ROOT / "sim"],
            f"main project  {up}")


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
    return sources_for(up)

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
    zig_bin = "zig.exe" if os.name == "nt" else "zig"
    # pip install ziglang puts the binary next to the package. Ask importlib for
    # the package directory instead of guessing lib/pythonX.Y vs lib/python/X.Y:
    # the guessing version of this line was wrong on posix for a year.
    try:
        import importlib.util
        spec = importlib.util.find_spec("ziglang")
        if spec and spec.origin:
            out.append(Path(spec.origin).parent / zig_bin)
    except Exception:
        pass
    # Fallbacks, in case the package is present but not importable.
    for base in (Path(sys.prefix), Path(sys.executable).parent.parent):
        out.append(base / "Lib" / "site-packages" / "ziglang" / zig_bin)
        out.append(base / "lib" / f"python3.{sys.version_info.minor}"
                   / "site-packages" / "ziglang" / zig_bin)
    # A copy dropped next to the repo, for a machine with no pip package.
    out.append(ROOT / ".zig" / zig_bin)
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

    # --set-from DIR     remember this path for good (written to sim.local.json)
    # --show-from        print what is configured and whether it is usable
    if "--show-from" in sys.argv:
        saved = configured_upstream()
        if not saved:
            print(f"no upstream configured ({CONFIG_NAME} not set)")
        else:
            ok = (Path(saved) / "src" / "look_ui.c").exists()
            print(f"upstream: {saved}")
            print(f"  src/look_ui.c: {'found' if ok else 'MISSING -- path is wrong or moved'}")
        found = find_upstream(None)
        print(f"would build from: {found if found else 'nothing (see --set-from)'}")
        return 0 if found else 2

    for i, a in enumerate(sys.argv):
        val = None
        if a == "--set-from" and i + 1 < len(sys.argv):
            val = sys.argv[i + 1]
        elif a.startswith("--set-from="):
            val = a.split("=", 1)[1]
        if val is not None:
            p = Path(val).expanduser().resolve()
            if not (p / "src" / "look_ui.c").exists():
                print(f"{p} has no src/look_ui.c -- that is not the main project.",
                      file=sys.stderr)
                print("Pass the folder that CONTAINS src/, not src/ itself.",
                      file=sys.stderr)
                return 2
            saved = remember_upstream(p)
            print(f"saved upstream: {saved}")
            print(f"  in {_config_path()}")
            print("  (this file is per-machine and is not committed)")
            return 0

    picked = pick_sources()
    if not picked:
        print("No main project found -- this simulator no longer vendors the",
              file=sys.stderr)
        print("overlay source, so it has to read it from a checkout.", file=sys.stderr)
        print("", file=sys.stderr)
        print("  Save your path once, and every later command just works:", file=sys.stderr)
        print("    python sim/build.py --set-from /path/to/a7c-look-picker", file=sys.stderr)
        print("", file=sys.stderr)
        print("  Or point it at one just this once:", file=sys.stderr)
        print("    python sim/build.py --from ../a7c-look-picker", file=sys.stderr)
        print("    A7C_UPSTREAM=/path/to/a7c-look-picker python sim/build.py", file=sys.stderr)
        print("", file=sys.stderr)
        print("  The folder must contain src/look_ui.c, src/look_menu.c,", file=sys.stderr)
        print("  src/look_menu.h. Check what is configured with --show-from.", file=sys.stderr)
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
        zig, "cc", "-target", zig_target(), "-shared", "-O1",
        "-DA7C_SIM",
        *inc_args,
        "-o", str(OUT),
        *map(str, sources),
    ]
    if sys.platform == "win32":
        # PE keeps symbols private unless asked; every sim_* entry point has to
        # be visible to ctypes.
        cmd.append("-Wl,--export-all-symbols")
    print(f"source: {origin}")
    print(" ".join(cmd))
    rc = subprocess.run(cmd).returncode
    if rc == 0:
        # Read back and prove the file on disk is newer than every input. A
        # zero exit code only says the driver was happy; it does not prove the
        # bytes landed. Twice now the DLL kept an older mtime while the build
        # printed success, and the next test run then validated the PREVIOUS
        # code and passed -- a false green, which is worse than a failure.
        newest = max(p.stat().st_mtime for p in sources)
        if OUT.stat().st_mtime < newest:
            print("", file=sys.stderr)
            print(f"{OUT.name} was not rewritten (mtime {OUT.stat().st_mtime:.0f} "
                  f"< newest source {newest:.0f}).", file=sys.stderr)
            print("The DLL on disk is OLDER than the code: anything you run now "
                  "tests the previous build.", file=sys.stderr)
            print("Check that no server holds it, then rebuild --force.",
                  file=sys.stderr)
            return 3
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
