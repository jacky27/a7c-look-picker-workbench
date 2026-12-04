#!/usr/bin/env python3
"""Prove that overlay/ still compiles to the same code that ships.

    python tools/check_ship_parity.py
    python tools/check_ship_parity.py --from ../A7C滤镜
    python tools/check_ship_parity.py --so-only

This is the check behind the claim in README: "the simulator runs the code that
ships". Two modes, and the strong one runs by default:

  shipped object (strongest)
      The main project already built the real .so, so build/look_ui.o IS the
      shipped bytes -- same source, same compiler, same flags. We compile
      overlay/ with the exact COMMON flags from src/build_look_ui.py and compare
      the *whole object file*. Identical means the overlay is that shipping
      translation unit, not a look-alike.

  self-built (fallback)
      No build/ directory (fresh clone, or never built). We then compile the
      main project's src/ and overlay/ ourselves with the shipped flags and
      compare section bytes. This still proves overlay/ == src/, but nothing
      about the .so, because no shipped object was there to compare against.
      Reported as WEAK parity.

Why the old version was too weak: it used -O2 -marm, which this project never
builds with. It reported "6410 B shipped bytes identical" for a build that could
not be shipped. The real object is -Os -mthumb -mcpu=cortex-a5 and comes out
6673 B of .text. Right verdict, wrong evidence -- so the number in the README
was wrong even while the conclusion held.

Exit codes: 0 parity, 1 parity broken, 2 cannot run (no toolchain / no upstream).
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OVERLAY = ROOT / "overlay"
CANDIDATES = ("../A7C滤镜", "../a7c-look-picker", "../α7C滤镜")
ARM_NAMES = ("arm-none-linux-gnueabihf-gcc", "arm-linux-gnueabihf-gcc",
             "arm-none-linux-gnueabihf-gcc.exe", "arm-linux-gnueabihf-gcc.exe")
# Windows needs the .exe suffix for Path.exists(); try both everywhere.
ARM_CANDIDATES = tuple(
    "../A7C滤镜/deps/arm-toolchain/arm-gnu-toolchain-13.3.rel1-mingw-w64-i686-"
    "arm-none-linux-gnueabihf/bin/arm-none-linux-gnueabihf-gcc" + ext
    for ext in ("", ".exe")
)

FILES = ("look_ui.c", "look_menu.c")

# Copied from src/build_look_ui.py in the main project, but re-read from there
# whenever possible (see shipped_flags): a stale copy of the flags would make
# this script measure a build nobody ships, which is the exact bug it caught.
#
# Cortex-A5, VFPv3-D16, hard-float, no NEON. -Os because /tmp_bt is 4 MB.
COMMON = ["-mcpu=cortex-a5", "-mfpu=vfpv3-d16", "-mfloat-abi=hard", "-Os",
          "-Wall", "-Wextra", "-Werror", "-fno-stack-protector",
          "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
          "-ffunction-sections", "-fdata-sections",
          "-U_FORTIFY_SOURCE", "-D_FORTIFY_SOURCE=0"]
SHIPPED_EXTRA = ["-std=c11", "-mthumb", "-fPIC"]


def find_upstream(explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        return p if (p / "src" / "look_ui.c").exists() else None
    for rel in CANDIDATES:
        p = (ROOT / rel).resolve()
        if (p / "src" / "look_ui.c").exists():
            return p
    return None


def find_arm(explicit: str | None, upstream: Path | None = None) -> str | None:
    """Locate an ARM cross compiler: explicit, the project's deps/, then PATH."""
    if explicit:
        return explicit if Path(explicit).exists() else None
    if upstream:
        hit = next((upstream / "deps" / "arm-toolchain").rglob(
            "arm-none-linux-gnueabihf-gcc.exe"), None)
        if hit and hit.exists():
            return str(hit)
    import shutil

    for name in ARM_NAMES:
        hit = shutil.which(name)
        if hit:
            return hit
    for rel in ARM_CANDIDATES:
        p = (ROOT / rel).resolve()
        if p.exists():
            return str(p)
    return None


def shipped_flags(upstream: Path) -> tuple[list[str], str]:
    """COMMON as the project actually defines it, plus where it came from."""
    py = upstream / "src" / "build_look_ui.py"
    try:
        text = py.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return COMMON, "built-in constants (build_look_ui.py unreadable)"
    m = re.search(r"^COMMON\s*=\s*\[(.*?)\]", text, re.M | re.S)
    if not m:
        return COMMON, "built-in constants (COMMON not found)"
    flags = re.findall(r'"([^"]+)"', m.group(1))
    if len(flags) < 8:
        return COMMON, "built-in constants (COMMON looked truncated)"
    return flags, f"src/build_look_ui.py ({len(flags)} flags)"


def build(gcc: str, src: Path, inc: list[Path], out: Path, flags: list[str]) -> str | None:
    cmd = [gcc, "-c", *flags]
    for i in inc:
        cmd += ["-I", str(i)]
    cmd += ["-o", str(out), str(src)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        return (r.stderr or r.stdout).strip() or f"exit {r.returncode}"
    return None


# Sections that are never compared: they carry file names, line numbers and
# relocation bookkeeping, and the `#ifdef` lines shift those legitimately.
SKIP_PREFIX = (".debug", ".comment", ".ARM.attributes", ".note", ".llvm",
               ".rel", ".group", ".symtab", ".strtab", ".shstrtab")


def readelf_for(gcc: str) -> str | None:
    d = Path(gcc).parent
    for hit in sorted(d.glob("*readelf*")):
        if hit.is_file() and (hit.suffix in ("", ".exe")):
            return str(hit)
    return None


def sections_of(obj: Path, readelf: str) -> dict[str, bytes]:
    """Every allocatable PROGBITS section, as name -> raw bytes, in file order.

    The fixed list this replaced (.text/.rodata/.data) silently matched nothing:
    the shipped build uses -ffunction-sections -fdata-sections, so the colour
    tables live in .rodata.C_ACCENT and the code in .text.draw. Two empty byte
    strings then compared equal, and a one-byte colour edit passed. Section
    names must come from the object, not from a guess.
    """
    out = subprocess.run([readelf, "-SW", str(obj)],
                         capture_output=True, text=True).stdout
    data = obj.read_bytes()
    secs: dict[str, bytes] = {}
    # [ 3] .text.draw  PROGBITS  00000000 0001a4 0000f8 00  AX  0 0 4
    pat = re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+"
                     r"([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+\S+\s+(\S*)")
    for line in out.splitlines():
        m = pat.match(line)
        if not m:
            continue
        name, typ, _addr, off, size, flags = m.groups()
        if any(name.startswith(p) for p in SKIP_PREFIX):
            continue
        if typ not in ("PROGBITS",) or "A" not in flags:
            continue
        o, n = int(off, 16), int(size, 16)
        secs[name] = data[o:o + n]
    return secs


def first_diff(a: bytes, b: bytes) -> str:
    if len(a) != len(b):
        return f"sizes differ: {len(a)} vs {len(b)} bytes"
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            lo = max(0, i - 8)
            return (f"first difference at byte {i} (0x{i:x}):\n"
                    f"    upstream {a[lo:i + 8].hex(' ')}\n"
                    f"    overlay  {b[lo:i + 8].hex(' ')}")
    return "identical"


def compare_sections(up_obj: Path, ov_obj: Path, readelf: str, name: str) -> tuple[bool, str]:
    """Compare every allocatable section of two objects by name."""
    up = sections_of(up_obj, readelf)
    ov = sections_of(ov_obj, readelf)
    if not up:
        return False, (f"{name}: could not read any section from the baseline object "
                       f"-- refusing to call that a match")
    bad = []
    total = 0
    for sec in sorted(set(up) | set(ov)):
        a, b = up.get(sec, b""), ov.get(sec, b"")
        if not a and not b:
            continue
        total += len(a)
        if a != b:
            bad.append((sec, a, b))
    if bad:
        lines = [f"{name}: {len(bad)} section(s) differ"]
        for sec, a, b in bad[:6]:
            lines.append(f"  {sec}: " + first_diff(a, b).replace("\n", "\n  "))
        if len(bad) > 6:
            lines.append(f"  ... and {len(bad) - 6} more")
        return False, "\n".join(lines)
    return True, f"{name:14s} {total:6d} B across {len(up)} sections identical"


def compare_objects(up: Path, ov: Path, readelf: str, name: str,
                    shipped: bool) -> tuple[bool, str]:
    """Whole-object comparison first, then a section diff to explain a near miss."""
    if shipped and up.read_bytes() == ov.read_bytes():
        return True, f"{name:14s} {up.stat().st_size:6d} B object identical to the shipped one"
    return compare_sections(up, ov, readelf, name)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="src", help="path to the main project checkout")
    ap.add_argument("--arm", help="path to arm-none-linux-gnueabihf-gcc")
    ap.add_argument("--so-only", action="store_true",
                    help="refuse to fall back to the weaker self-built comparison")
    args = ap.parse_args()

    src = find_upstream(args.src)
    if not src:
        print("no main project checkout found. Pass --from <path>.\n"
              "Parity cannot be checked without the pristine upstream file.",
              file=sys.stderr)
        return 2

    gcc = find_arm(args.arm, src)
    if not gcc:
        print("no ARM cross compiler found.\n"
              "  pass --arm <path>, or put arm-none-linux-gnueabihf-gcc on PATH.\n"
              "  On Windows the main project vendors one under deps/arm-toolchain/.",
              file=sys.stderr)
        return 2
    readelf = readelf_for(gcc)
    if not readelf:
        print(f"no readelf next to {gcc}", file=sys.stderr)
        return 2

    flags, flag_src = shipped_flags(src)
    compat = src / "build" / "camera_headers.h"
    inc_extra = ["-include", str(compat)] if compat.exists() else []
    shipped = {n: src / "build" / n.replace(".c", ".o") for n in FILES}
    strong = all(p.exists() for p in shipped.values())

    print(f"upstream  {src / 'src' / 'look_ui.c'}")
    print(f"overlay   {OVERLAY / 'look_ui.c'}")
    print(f"compiler  {gcc}")
    print(f"flags     {flag_src}")
    if strong:
        print(f"baseline  {src / 'build'}/*.o  (what the .so was linked from)\n")
    else:
        print(f"baseline  none -- {src / 'build'} has no .o; "
              f"run src/build_look_ui.py for strong parity\n")

    if not strong and args.so_only:
        print("--so-only given but the shipped objects are missing.", file=sys.stderr)
        return 2

    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name in FILES:
            ov_obj = tmp / f"ov_{name}.o"
            err = build(gcc, OVERLAY / name, [OVERLAY], ov_obj,
                        [*flags, *SHIPPED_EXTRA, *inc_extra])
            if err:
                print(f"[FAIL ] {name}: overlay does not compile with the shipped flags\n{err}")
                failures += 1
                continue

            if strong:
                ok, msg = compare_objects(shipped[name], ov_obj, readelf, name, True)
            else:
                up_obj = tmp / f"up_{name}.o"
                err = build(gcc, src / "src" / name, [src / "src"], up_obj,
                            [*flags, *SHIPPED_EXTRA, *inc_extra])
                if err:
                    print(f"[FAIL ] {name}: upstream does not compile\n{err}")
                    failures += 1
                    continue
                ok, msg = compare_objects(up_obj, ov_obj, readelf, name, False)

            print(("[OK   ] " if ok else "[FAIL ] ") + msg)
            if not ok:
                failures += 1

    print()
    if failures:
        print("PARITY BROKEN: the simulator is no longer running the shipping code.")
        print("        Either overlay/ is stale (run tools/sync_overlay.py),")
        print("        or a change was made there that is not upstream.")
        return 1
    if strong:
        print("PARITY OK: overlay/ compiles to the very object the .so is linked from.")
    else:
        print("PARITY WEAK: overlay/ == src/, but no shipped object was available to")
        print("             compare against. Build the .so for the full claim.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
