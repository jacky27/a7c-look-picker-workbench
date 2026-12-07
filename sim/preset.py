"""User presets for the host simulator.

Two ways to build a look, and they stack:

  1. Sliders  -- a small parameter set (exposure, contrast, saturation, the
                 three tone fields, temperature, tint) applied with the same
                 maths grade.py already uses, so a preset is just numbers.

  2. A .cube  -- a real 3D LUT, the format Resolve and Lightroom export. The
                 parser already exists (sim/cube.py); this module only decides
                 when to apply it and how to blend it.

Why stacking matters: the LUT carries the *colour* transform, the sliders carry
the *adjustments* on top. Applying the LUT first and the sliders second is the
order every grading app uses, and reversing it would make the sliders behave
differently depending on whether a LUT happened to be loaded.

Storage is one JSON file per preset under sim/presets/, so a preset can be
edited by hand, diffed, committed, or copied to another machine. Nothing here
writes anywhere else, and nothing here runs on the camera side -- this is the
simulator's own colour pipeline, not the kernel's.

Ranges deliberately mirror the kernel's where one exists:
    contrast / saturation / highlight / shadow   -9..+9, 0 neutral
    fade                                          0..9,  0 neutral
The camera has no exposure/temperature/tint fields -- those are host-only, so
they are marked as such and never packed into the kernel word.
"""
import json
import os
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRESET_DIR = HERE / "presets"
# <repo>/lut, the same directory server.cube_for() reads. The two must agree:
# a LUT imported here has to become visible to the look pipeline, and a LUT
# dropped there by hand has to show up in the panel's list.
LUT_DIR = HERE.parent / "lut"

# name -> (default, min, max, label, on_camera)
#
# These six are exactly the fields 微调 mode exposes on the body (look_ui.c
# MODE_ADJUST), in the same order and with the same ranges taken from
# look_menu.h: contrast/saturation/highlight/shadow -9..+9, fade 0..9,
# strength 1..10. A preset using only these is something the body can accept
# as it stands -- no baking required.
#
# The host-only fields that used to live here (exposure / temperature / tint)
# are gone from the panel on request: keeping the parameter set identical to
# the camera's is the whole point of this card. They can still be expressed as
# a .cube, which is the format that carries anything the five fields cannot.
FIELDS = [
    ("contrast",    0,   -9,    9,   "对比度", True),
    ("saturation",  0,   -9,    9,   "饱和度", True),
    ("highlight",   0,   -9,    9,   "高光",   True),
    ("shadow",      0,   -9,    9,   "阴影",   True),
    ("fade",        0,    0,    9,   "淡出",   True),
    ("strength",    10,   1,   10,   "强度",   True),
]

DEFAULTS = {name: d for name, d, *_ in FIELDS}
FIELD_SPEC = {name: {"min": lo, "max": hi, "label": label, "kernel": k}
              for name, _d, lo, hi, label, k in FIELDS}

# The five fields the camera packs, in bit order (look_ui.c apply_now).
CAMERA_FIELD_ORDER = ["contrast", "saturation", "highlight", "shadow", "fade"]

# Kept so an older preset file that still carries them loads without losing
# data; they are no longer editable from the panel.
LEGACY_HOST_FIELDS = ("exposure", "temperature", "tint")


def _clean(raw):
    """Coerce whatever came in off the wire into a valid parameter dict.

    Unknown keys are dropped and out-of-range numbers are clamped rather than
    rejected: a slider that is one pixel past its stop should not make the
    whole request fail, and a stale preset from an older field list should
    still load with the fields it does understand.
    """
    out = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return out
    for name, _d, lo, hi, _label, _k in FIELDS:
        if name not in raw:
            continue
        try:
            v = float(raw[name])
        except (TypeError, ValueError):
            continue
        if v != v:              # NaN
            continue
        out[name] = max(lo, min(hi, int(round(v)) if isinstance(lo, int) else round(v, 3)))
    return out


def identity(params=None):
    """True when every field sits at its neutral value."""
    p = _clean(params)
    return all(p[k] == DEFAULTS[k] for k in DEFAULTS)


def slug(name):
    """Filesystem-safe stem. Keeps CJK -- preset names are user-facing."""
    keep = []
    for ch in str(name):
        if ch.isalnum() or ch in "-_":
            keep.append(ch)
        elif ch in " .":
            keep.append("-")
    s = "".join(keep).strip("-")
    return s[:64] or "preset"


def _path(name):
    return PRESET_DIR / (slug(name) + ".json")


def save(name, params, note="", lut=""):
    """Write one preset. Overwrites a preset with the same name on purpose --
    re-saving from the panel is the normal way to iterate on a look."""
    PRESET_DIR.mkdir(parents=True, exist_ok=True)
    doc = {
        "name": str(name)[:64],
        "params": _clean(params),
        "lut": str(lut or ""),
        "note": str(note or "")[:200],
    }
    p = _path(name)
    tmp = p.with_suffix(".json.part")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)                 # atomic: a reader never sees half a file
    return doc


def load(name):
    p = _path(name)
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    doc["params"] = _clean(doc.get("params"))
    doc.setdefault("lut", "")
    doc.setdefault("note", "")
    return doc


def delete(name):
    try:
        _path(name).unlink()
        return True
    except OSError:
        return False


def listing():
    """Every preset, sorted by name. Bad files are skipped, not fatal: one
    hand-edited broken JSON must not hide the other nineteen."""
    out = []
    if not PRESET_DIR.is_dir():
        return out
    for p in sorted(PRESET_DIR.glob("*.json")):
        if p.name.startswith("."):
            continue              # ._x.json from exFAT, and our own .part files
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        doc["params"] = _clean(doc.get("params"))
        doc.setdefault("name", p.stem)
        doc.setdefault("lut", "")
        doc.setdefault("note", "")
        doc["stem"] = p.stem
        out.append(doc)
    return out


def import_cube(src, name=""):
    """Copy a .cube into lut/ and return the stored file's stem.

    Stored under its own name rather than as a slot number: a user LUT is not
    one of the 18 camera looks, and forcing it into a slot-shaped filename
    would make it get picked up as look data by cube_for(). The preset then
    refers to it by stem.
    """
    src = Path(src).expanduser()
    if not src.is_file():
        raise ValueError(f"{src} is not a file")
    if src.suffix.lower() != ".cube":
        raise ValueError("only .cube files are supported")
    data = src.read_bytes()
    return import_cube_bytes(data, name or src.stem)


def import_cube_bytes(data, name):
    """Same as import_cube() but from raw bytes, for a browser upload.

    A browser can only hand over file *contents*, never a server-side path, so
    the upload endpoint needs this entry point. The parse is done through the
    real loader before anything is written: a file that is not a usable LUT
    should be rejected while it is still a request, not after it has become a
    file that every later render has to fail on.
    """
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ValueError("empty upload")
    if len(data) > 32 * 1024 * 1024:
        raise ValueError("LUT too large (32 MB max)")

    import cube as cube_mod
    import tempfile

    # Validate by actually loading it. tempfile rather than a path in lut/ so a
    # bad file never becomes visible to the render path.
    with tempfile.NamedTemporaryFile(suffix=".cube", delete=False) as tmp:
        tmp.write(data)
        tmppath = Path(tmp.name)
    try:
        lut = cube_mod.load_any(tmppath)
        # load_any() returns None for a file that parses as neither 1D nor 3D
        # -- it does not raise. Trusting it and reading .size turned a bad
        # upload into an AttributeError, which the request handler did not
        # catch, so the connection was dropped instead of answered with a 400
        # and the page just saw "failed" with no reason.
        if lut is None:
            raise ValueError("no usable LUT data in this file")
    except (OSError, ValueError) as exc:
        raise ValueError(f"not a usable .cube: {exc}")
    finally:
        try:
            tmppath.unlink()
        except OSError:
            pass

    LUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = slug(name or "lut")
    dst = LUT_DIR / (stem + ".cube")
    tmp2 = dst.with_suffix(".cube.part")
    tmp2.write_bytes(bytes(data))
    tmp2.replace(dst)              # atomic: no render ever sees half a LUT
    return {"stem": stem, "size": lut.size}


def lut_path(stem):
    if not stem:
        return None
    p = LUT_DIR / (slug(stem) + ".cube")
    return p if p.is_file() else None


# ---------------------------------------------------------------------------
# Portable form: one .json holding the params plus the LUT bytes inline.
#
# A preset is only half a look if it names a LUT that lives in someone else's
# lut/ directory -- send the .json to another machine and the colour is gone.
# So the export carries the LUT inside as base64. That makes a single file you
# can mail, commit, or drop back in, and it is why import accepts both forms:
# a bare .cube (just the curve) and a bundled preset (curve + params).
# ---------------------------------------------------------------------------

EXPORT_FORMAT = "a7c-look-preset/1"


def export_doc(name):
    """Bundle one saved preset into a self-contained dict, or None."""
    doc = load(name)
    if doc is None:
        return None
    out = {
        "format": EXPORT_FORMAT,
        "name": doc.get("name") or name,
        "params": doc["params"],
        "note": doc.get("note", ""),
        "lut": "",
        "lut_data": "",
    }
    stem = doc.get("lut") or ""
    p = lut_path(stem)
    if p is not None:
        import base64
        out["lut"] = stem
        out["lut_data"] = base64.b64encode(p.read_bytes()).decode("ascii")
    return out


def import_doc(doc, rename=""):
    """Restore a bundled preset. Returns (preset doc, stored lut stem).

    The LUT is written first and only through import_cube_bytes(), so a bundle
    with a corrupt curve is rejected before the preset that points at it is
    created. Order matters: a preset naming a missing LUT is a broken row in
    the library that the user has to work out how to fix.
    """
    if not isinstance(doc, dict):
        raise ValueError("not a preset file")
    fmt = doc.get("format") or ""
    if not fmt.startswith("a7c-look-preset/"):
        raise ValueError("格式不符（缺少 a7c-look-preset 标记）")

    stem = ""
    if doc.get("lut_data"):
        import base64
        raw = base64.b64decode(doc["lut_data"] + "=" * (-len(doc["lut_data"]) % 4))
        stem = import_cube_bytes(raw, doc.get("lut") or "lut")["stem"]

    name = (rename or doc.get("name") or "导入的预设").strip()[:64]
    saved = save(name, doc.get("params"), doc.get("note", ""), stem)
    return saved, stem


# ---------------------------------------------------------------------------
# Two-target export.
#
# The on-camera format for a custom LUT is not known yet ("later it will be
# supported"). What IS known, from look_menu.h / look_ui.c, is the word the
# overlay already pushes: five fields at -9..+9 / 0..9 plus strength 1..10.
# So a preset is saved with BOTH halves every time:
#
#   params      everything, including the host-only fields
#   .cube       the rendered grade, so no colour intent is lost
#
# and to_camera_params() reports exactly which part the body can take right
# now. That way, when the import format shows up, nothing has to be re-graded
# -- the numbers are already in the camera's own ranges.
# ---------------------------------------------------------------------------

def to_camera_params(params):
    """The subset the camera can accept today, in kernel order.

    Now that the panel only exposes camera fields, `dropped` is normally empty;
    it still reports anything an older preset file carried that the body has no
    bits for, so the answer stays honest rather than becoming "always ready".
    """
    p = _clean(params)
    values = tuple(p[k] for k in CAMERA_FIELD_ORDER)
    dropped = [k for k in LEGACY_HOST_FIELDS
               if k in params and params.get(k) not in (None, 0, 0.0)]
    return values, dropped


def kernel_word(params):
    """The 32-bit word apply_now() writes to 0x7E5D, built here so the panel can
    show what would actually be sent. Bit layout copied from look_ui.c:

        0..4 contrast+9   5..9 saturation+9   10..14 highlight+9
        15..19 shadow+9   20..23 fade         24..27 strength
    """
    p = _clean(params)
    w = 0
    for i, k in enumerate(CAMERA_FIELD_ORDER[:4]):
        w |= ((int(p[k]) + 9) & 0x1F) << (5 * i)
    w |= (int(p["fade"]) & 0x0F) << 20
    w |= (int(p["strength"]) & 0x0F) << 24
    return w


def camera_ready(params):
    """True when the preset needs no host-side work to reach the body."""
    _values, dropped = to_camera_params(params)
    return not dropped
