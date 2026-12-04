#!/usr/bin/env python3
"""Pull the overlay sources out of the main α7C LOOK Picker checkout.

    python tools/sync_overlay.py                 # auto-detect a sibling checkout
    python tools/sync_overlay.py --from ../A7C滤镜
    python tools/sync_overlay.py --check         # report drift, change nothing
    python tools/sync_overlay.py --from-url https://raw.githubusercontent.com/.../src

Why this exists: `overlay/` is a **copy** of three files from the main project
(the one that actually goes into the camera). A copy rots. This tool is the
only sanctioned way to update it, and it says out loud which commit the copy
came from so a review can be traced back.

What it copies, and what it deliberately does not:

    look_ui.c            yes - the drawing code the simulator runs
    look_menu.c          yes - the state machine
    look_menu.h          yes - the geometry constants
    build_look_ui.py     no  - build glue for the ARM target
    native_ui_load_*.c   no  - the injector; the simulator has no use for it
    dist/*.so, boot/*    no  - shipping artefacts, and they are big

Anything else in the main project is simply not this repo's business.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OVERLAY = ROOT / "overlay"

FILES = ("look_ui.c", "look_menu.c", "look_menu.h")

# Files that are copied but must be rewritten on the way in, because this tree
# lays things out differently. Each rewrite is (old, new) and MUST all apply --
# if upstream moves one of these lines the sync fails loudly rather than
# quietly emitting a half-patched file. That is exactly how the layout checker
# drifted a version behind and started reporting a real failure as a pass.
DERIVED = {
    "tools/check_ui_layout.py": [
        ('HDR = ROOT / "src" / "look_menu.h"',
         'HDR = ROOT / "overlay" / "look_menu.h"'),
        ('UI = ROOT / "src" / "look_ui.c"',
         'UI = ROOT / "overlay" / "look_ui.c"'),
        ('MOCK = ROOT / "tools" / "mock_look_page_v3.py"',
         'MOCK = ROOT / "tools" / "mock_look_page_v3.py"'),
        ('(ROOT / "src" / "look_menu.c")', '(ROOT / "overlay" / "look_menu.c")'),
        ('(ROOT / "src" / "look_ui.c")', '(ROOT / "overlay" / "look_ui.c")'),
    ],
}

# Copied verbatim, no rewriting needed. Several checks in check_ui_layout.py
# compare the C constants against this PIL mock, so it has to come along --
# otherwise those checks can only be skipped, and a skipped check is how a
# stale copy passes something it should fail.
PLAIN = ("tools/mock_look_page_v3.py",)
PROVENANCE = ROOT / "overlay" / "PROVENANCE.txt"
REPO_SLUG = "harrisonzhenghanyu-web/a7c-look-picker"
BRANCH = "v2.0"

# Where a developer is likely to have the main project checked out, relative to
# this repo. Both spellings are tried: the folder name has changed before.
CANDIDATES = ("../A7C滤镜", "../a7c-look-picker", "../α7C滤镜")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def git(where: Path, *args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", str(where), *args],
                             capture_output=True, text=True, timeout=20)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def find_source(explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        return p if (p / "src" / "look_ui.c").exists() else None
    for rel in CANDIDATES:
        p = (ROOT / rel).resolve()
        if (p / "src" / "look_ui.c").exists():
            return p
    return None


def fetch_from_url(base: str) -> dict[str, bytes]:
    """Fallback: pull the three files straight from a raw URL prefix."""
    got = {}
    for name in FILES:
        url = f"{base.rstrip('/')}/{name}"
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                got[name] = r.read()
        except Exception as exc:
            print(f"  ! {name}: {exc}", file=sys.stderr)
    return got


def sync_derived(src: Path) -> bool:
    """Re-copy the files that need rewriting for this tree. False on failure.

    Run even when overlay/ is unchanged: the checker depends on the same
    constants, so it goes stale on its own schedule. That is how it ended up a
    version behind and reported a real layout failure as a pass.
    """
    failed = False
    for rel, rules in DERIVED.items():
        source = src / rel
        if not source.exists():
            print(f"  skip {rel}: not in upstream")
            continue
        text = source.read_text(encoding="utf-8")
        hit_all = True
        for old_line, new_line in rules:
            if old_line not in text:
                print(f"  FAIL {rel}: cannot rewrite, upstream moved this line:\n"
                      f"         {old_line}", file=sys.stderr)
                hit_all = False
                failed = True
                break
            text = text.replace(old_line, new_line)
        if hit_all:
            (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
            (ROOT / rel).write_text(text, encoding="utf-8")
            print(f"  rewrote {rel} for this tree ({len(rules)} substitutions)")

    for rel in PLAIN:
        source = src / rel
        if not source.exists():
            print(f"  skip {rel}: not in upstream")
            continue
        target = ROOT / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        print(f"  copied {rel}")

    return not failed


def compare(src: Path) -> list[tuple[str, str, str]]:
    rows = []
    for name in FILES:
        new = src / "src" / name
        old = OVERLAY / name
        a = digest(old) if old.exists() else "(missing)"
        b = digest(new) if new.exists() else "(missing)"
        rows.append((name, a, b))
    return rows


def report(rows, quiet=False) -> bool:
    drift = False
    for name, a, b in rows:
        if a == b:
            if not quiet:
                print(f"  =  {name:14s} {a}")
        else:
            drift = True
            print(f"  ≠  {name:14s} local {a}  ->  upstream {b}")
    return drift


def write_provenance(src: Path | None, commit: str, dirty: list[str]) -> None:
    lines = [
        "# Where overlay/ came from. Generated by tools/sync_overlay.py.",
        "# Do not edit by hand: re-run the tool instead.",
        "",
        f"repo    https://github.com/{REPO_SLUG}",
        f"branch  {BRANCH}",
        f"commit  {commit or '(unknown: not a git checkout)'}",
        f"source  {src if src else '(fetched over HTTP)'}",
        "",
        "files:",
    ]
    for name in FILES:
        p = OVERLAY / name
        lines.append(f"  {name:14s} sha256:{digest(p)[:16]}  {p.stat().st_size} B")
    if dirty:
        lines += ["", "WARNING: these files had uncommitted changes upstream when copied:"]
        lines += [f"  {d}" for d in dirty]
        lines += ["  The copy therefore matches a working tree, not the commit above."]
    lines.append("")
    PROVENANCE.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="src", help="path to the main project checkout")
    ap.add_argument("--from-url", dest="url",
                    help=f"raw URL prefix, e.g. https://raw.githubusercontent.com/{REPO_SLUG}/{BRANCH}/src")
    ap.add_argument("--check", action="store_true", help="only report drift; exit 1 if any")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="copy even if the upstream tree has uncommitted edits. "
                         "The copy then matches a working tree, which PROVENANCE "
                         "records explicitly; use this when upstream is mid-review.")
    args = ap.parse_args()

    if args.url:
        data = fetch_from_url(args.url)
        missing = [n for n in FILES if n not in data]
        if missing:
            print(f"could not fetch {missing}", file=sys.stderr)
            return 2
        if args.check:
            changed = [n for n in FILES
                       if not (OVERLAY / n).exists()
                       or (OVERLAY / n).read_bytes() != data[n]]
            for n in changed:
                print(f"  ≠  {n} differs from {args.url}")
            if not changed:
                print("  =  overlay/ matches upstream")
            return 1 if changed else 0
        OVERLAY.mkdir(parents=True, exist_ok=True)
        for name in FILES:
            (OVERLAY / name).write_bytes(data[name])
            print(f"  wrote overlay/{name}")
        write_provenance(None, "", [])
        print("\nsynced from URL (commit unknown). Review the diff, then run the checks.")
        return 0

    src = find_source(args.src)
    if not src:
        print("no main project checkout found.\n"
              "Pass --from <path>, or use --from-url:\n"
              f"  python tools/sync_overlay.py --from-url "
              f"https://raw.githubusercontent.com/{REPO_SLUG}/{BRANCH}/src", file=sys.stderr)
        return 2

    commit = git(src, "rev-parse", "--short", "HEAD")
    branch = git(src, "rev-parse", "--abbrev-ref", "HEAD")
    print(f"source  {src}")
    print(f"branch  {branch or '?'}   commit {commit or '?'}\n")

    # Refuse to silently copy a dirty working tree: the published overlay/ would
    # then correspond to no commit at all, and nobody could reproduce it.
    dirty = []
    for name in FILES:
        rel = f"src/{name}"
        st = git(src, "status", "--porcelain", "--", rel)
        if st:
            dirty.append(f"{rel}  ({st.strip()})")

    rows = compare(src)
    drift = report(rows)

    if args.check:
        if dirty:
            print("\nuncommitted changes upstream:")
            for d in dirty:
                print(f"  {d}")
        return 1 if drift or dirty else 0

    if not drift:
        print("\noverlay/ is already up to date; checking the derived files.")
        if dirty:
            print("(the upstream tree has uncommitted edits)")
        if not sync_derived(src):
            print("\\nSync stopped: a derived file needs its rewrite rules updated.",
                  file=sys.stderr)
            return 4
        write_provenance(src, commit, dirty)
        return 0

    if dirty and not args.allow_dirty:
        print("\nrefusing to copy: these upstream files are not committed:")
        for d in dirty:
            print(f"  {d}")
        print("\nCommit them in the main project first, so overlay/ points at a\n"
              "commit someone else can check out. If you are intentionally copying\n"
              "a mid-review tree, pass --allow-dirty.")
        return 3

    OVERLAY.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        (OVERLAY / name).write_bytes((src / "src" / name).read_bytes())
        print(f"  copied overlay/{name}")

    if not sync_derived(src):
        print("\nSync stopped: a derived file needs its rewrite rules updated.",
              file=sys.stderr)
        return 4

    write_provenance(src, commit, dirty if dirty else [])

    if dirty:
        print(f"\nupdated from a DIRTY tree at {commit}. PROVENANCE records this.")

    print("\nNow verify the port still holds:")
    print("  python sim/scenarios.py")
    print("  python tools/check_ui_layout.py")
    print("  python sim/build.py --force     # no A7C_SIM leakage: see CONTRIBUTING")
    return 0


if __name__ == "__main__":
    sys.exit(main())
