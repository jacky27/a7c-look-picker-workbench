#!/usr/bin/env python3
"""Prove that overlay/ still compiles to the same code as the main project.

    python tools/check_ship_parity.py
    python tools/check_ship_parity.py --from ../A7C滤镜
    python tools/check_ship_parity.py --arm <path-to-arm-none-linux-gnueabihf-gcc>

This is the check behind the claim in README: "the simulator runs the code that
ships". The overlay carries a handful of `#ifdef A7C_SIM` blocks; with the macro
off, the compiler must produce the *same machine code* as the pristine upstream
file. If that ever stops being true, the simulator has silently stopped being a
simulator of anything.

What is compared: every allocatable section that ships -- .text, .rodata,
.rodata.str*, .data. The colour tables live in .rodata, not .text, so comparing
code alone would miss a "someone tweaked an alpha value here" patch entirely
(that is not hypothetical: the first version of this script did exactly that).

Not compared: symbol and debug tables. They carry file names and line numbers,
and the `#ifdef` lines shift those legitimately. Machine code and constants are
what matter.

Exit codes: 0 parity, 1 parity broken, 2 cannot run (no toolchain / no upstream).
"""
from __future__ import annotations

import argparse
import hashlib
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


def find_upstream(explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        return p if (p / "src" / "look_ui.c").exists() else None
    for rel in CANDIDATES:
        p = (ROOT / rel).resolve()
        if (p / "src" / "look_ui.c").exists():
            return p
    return None


def find_arm(explicit: str | None) -> str | None:
    """Locate an ARM cross compiler: explicit, PATH, then the usual local place."""
    if explicit:
        return explicit if Path(explicit).exists() else None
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


def objcopy_for(gcc: str) -> str | None:
    """The sibling objcopy next to the compiler we found."""
    d = Path(gcc).parent
    for pattern in ("*objcopy*", "*objcopy"):
        for hit in d.glob(pattern):
            if hit.is_file():
                return str(hit)
    return None


def build(gcc: str, src: Path, inc: Path, out: Path) -> str | None:
    cmd = [gcc, "-c", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC",
           "-I", str(inc), "-o", str(out), str(src)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        return (r.stderr or r.stdout).strip() or f"exit {r.returncode}"
    return None


# Everything that ends up in the shipped .so and is not symbol metadata.
SHIPPED_SECTIONS = (".text", ".rodata", ".rodata.str1.4", ".rodata.str1.1", ".data")


def section_bytes(objcopy: str, obj: Path, section: str, out: Path) -> bytes:
    """Raw bytes of one section; b"" when the section does not exist."""
    if out.exists():
        out.unlink()
    subprocess.run([objcopy, "-O", "binary", f"--only-section={section}",
                    str(obj), str(out)], capture_output=True, text=True)
    return out.read_bytes() if out.exists() else b""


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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="src", help="path to the main project checkout")
    ap.add_argument("--arm", help="path to arm-none-linux-gnueabihf-gcc")
    args = ap.parse_args()

    src = find_upstream(args.src)
    if not src:
        print("no main project checkout found. Pass --from <path>.\n"
              "Parity cannot be checked without the pristine upstream file.",
              file=sys.stderr)
        return 2

    gcc = find_arm(args.arm)
    if not gcc:
        print("no ARM cross compiler found.\n"
              "  pass --arm <path>, or put arm-none-linux-gnueabihf-gcc on PATH.\n"
              "  On Windows the main project vendors one under deps/arm-toolchain/.",
              file=sys.stderr)
        return 2
    objcopy = objcopy_for(gcc)
    if not objcopy:
        print(f"no objcopy next to {gcc}", file=sys.stderr)
        return 2

    print(f"upstream  {src / 'src' / 'look_ui.c'}")
    print(f"overlay   {OVERLAY / 'look_ui.c'}")
    print(f"compiler  {gcc}\n")

    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name in ("look_ui.c", "look_menu.c"):
            up_obj = tmp / f"up_{name}.o"
            ov_obj = tmp / f"ov_{name}.o"
            err = build(gcc, src / "src" / name, src / "src", up_obj)
            if err:
                print(f"[FAIL ] {name}: upstream does not compile\n{err}")
                failures += 1
                continue
            err = build(gcc, OVERLAY / name, OVERLAY, ov_obj)
            if err:
                print(f"[FAIL ] {name}: overlay does not compile\n{err}")
                failures += 1
                continue

            bad = []
            total = 0
            for sec in SHIPPED_SECTIONS:
                safe = sec.replace(".", "_")
                up_b = section_bytes(objcopy, up_obj, sec, tmp / f"up_{name}{safe}")
                ov_b = section_bytes(objcopy, ov_obj, sec, tmp / f"ov_{name}{safe}")
                if not up_b and not ov_b:
                    continue                      # section absent on both sides
                total += len(up_b)
                if up_b != ov_b:
                    bad.append((sec, up_b, ov_b))

            if not bad:
                print(f"[OK   ] {name:14s} {total:5d} B shipped bytes identical")
            else:
                for sec, up_b, ov_b in bad:
                    print(f"[FAIL ] {name} {sec}: differs")
                    print("        " + first_diff(up_b, ov_b).replace("\n", "\n        "))
                print("        Either overlay/ is stale (run tools/sync_overlay.py),")
                print("        or a change was made here that is not upstream.")
                failures += 1

    print()
    if failures:
        print("PARITY BROKEN: the simulator is no longer running the shipping code.")
        return 1
    print("PARITY OK: overlay/ compiles to the same machine code as upstream.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
