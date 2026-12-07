"""Base material for the preview: the photos the grading is judged against.

Kept separate from the uploaded-plate path that used to exist, because the two
answer different questions. That one was "show me this look on my own photo"
and held a single image; this one is a small library you can flip between while
grading, so it has to survive a page reload, be listed, and remember which one
was selected.

Why files on disk rather than state in memory: a reload must lose nothing. The
selection, the grading params and the images themselves all live on the server,
so Cmd+R (or a dropped websocket, or a new browser tab) comes back exactly where
it was. Everything under sim/media/ is scratch state, and clearable.

Nothing here runs on the camera. These are the *viewfinder stand-ins* -- the
body's live view is replaced by whichever of these is selected, so a colour
change can be judged against a face, a sky and a grey wall instead of one
sample.
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
MEDIA_DIR = HERE / "media"
STATE_PATH = MEDIA_DIR / "state.json"

ALLOWED = {".jpg", ".jpeg", ".png", ".webp"}
MAX_BYTES = 24 * 1024 * 1024
# Long side of the stored copy. A 6000 px photo is 40 ms to decode for every
# look, and the screen is 640 px wide -- storing a smaller copy keeps the
# 19-plate prefetch usable without throwing away what the frame can show.
STORE_LONG_SIDE = 1600


def _ensure():
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)


def _slug(name):
    """Filesystem-safe stem, CJK kept: these are the user's own filenames and
    showing them mangled makes the list hard to scan."""
    keep = []
    for ch in str(name):
        if ch.isalnum() or ch in "-_":
            keep.append(ch)
        elif ch in " .":
            keep.append("-")
    s = "".join(keep).strip("-")
    return (s[:48] or "photo")


def _state():
    try:
        doc = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    doc.setdefault("selected", "")
    return doc


def _save_state(doc):
    _ensure()
    tmp = STATE_PATH.with_suffix(".json.part")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_PATH)


def add(data, name):
    """Store one image, downscaled. Returns its item dict.

    Re-encoded through PIL rather than written raw: it normalises a JPEG that
    carries an EXIF rotation, rejects anything that is not actually an image,
    and keeps the decode cost of the prefetch bounded. `ImageOps.exif_transpose`
    matters more than it sounds -- a phone photo that displays upright in the
    browser would otherwise be sideways in the viewfinder and the two would
    disagree about the same file.
    """
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ValueError("empty upload")
    if len(data) > MAX_BYTES:
        raise ValueError(f"图片太大（上限 {MAX_BYTES // (1024 * 1024)} MB）")

    from PIL import Image, ImageOps
    import io

    try:
        img = Image.open(io.BytesIO(bytes(data)))
        img = ImageOps.exif_transpose(img)
        img = img.convert("RGB")
    except Exception as exc:
        raise ValueError(f"不是可用的图片：{exc}")

    # Downscale the long side, keeping the aspect. Upscaling never happens:
    # a small photo stays small rather than being smeared to the store size.
    w, h = img.size
    long_side = max(w, h)
    if long_side > STORE_LONG_SIDE:
        k = STORE_LONG_SIDE / long_side
        img = img.resize((max(1, int(w * k)), max(1, int(h * k))), Image.LANCZOS)

    _ensure()
    stem = _slug(Path(str(name or "photo")).stem)
    dst = MEDIA_DIR / (stem + ".jpg")
    n = 2
    while dst.exists():
        dst = MEDIA_DIR / f"{stem}-{n}.jpg"       # never silently overwrite
        n += 1
    tmp = dst.with_suffix(".jpg.part")
    img.save(tmp, "JPEG", quality=92)
    tmp.replace(dst)

    item = {"id": dst.stem, "name": str(name or dst.name)[:80],
            "w": img.size[0], "h": img.size[1]}
    return item


def listing():
    """Every stored photo, newest-mtime first so an upload shows up on top."""
    _ensure()
    out = []
    for p in MEDIA_DIR.glob("*.jpg"):
        if p.name.startswith("."):
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        out.append({"id": p.stem, "name": p.stem, "mtime": st.st_mtime,
                    "size": st.st_size})
    out.sort(key=lambda d: -d["mtime"])
    return out


def path_of(item_id):
    if not item_id:
        return None
    p = MEDIA_DIR / (_slug_or_id(item_id) + ".jpg")
    return p if p.is_file() else None


def _slug_or_id(item_id):
    # The id IS the stem, so it must survive a round trip unchanged. Re-slugging
    # would turn "photo-2" into itself but could mangle anything a user typed.
    s = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]", "", str(item_id))
    return s[:64]


def select(item_id):
    doc = _state()
    doc["selected"] = item_id if path_of(item_id) else ""
    _save_state(doc)
    return doc["selected"]


def selected():
    doc = _state()
    sid = doc.get("selected") or ""
    return sid if path_of(sid) else ""


def selected_path():
    return path_of(selected())


def delete(item_id):
    p = path_of(item_id)
    if p is None:
        return False
    try:
        p.unlink()
    except OSError:
        return False
    doc = _state()
    if doc.get("selected") == item_id:
        # Fall back to whatever is left rather than leaving the screen blank.
        rest = listing()
        doc["selected"] = rest[0]["id"] if rest else ""
        _save_state(doc)
    return True
