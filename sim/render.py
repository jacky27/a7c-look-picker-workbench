"""Turn the simulator's scene JSON into pixels.

The C side only knows geometry, colour and text -- which is exactly what the
real overlay hands to Sony's compositor. Font metrics and alpha blending happen
here, so the picture is an approximation of the camera screen, not a pixel-exact
copy. Layout, hit areas and state, on the other hand, are the real ones.

`live_view()` is also served to the browser simulator as /live.png; the page
then grades it per look so the picture really changes when you pick one.
"""
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 640, 480
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhl.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]


def _font(size):
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _vgrad(w, h, top, bottom):
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        k = y / max(1, h - 1)
        d.line([(0, y), (w, y)],
               fill=tuple(int(top[i] + (bottom[i] - top[i]) * k) for i in range(3)))
    return img


def _ball(size, core, edge, light=(-0.32, -0.34)):
    """A shaded sphere built from concentric ovals (no numpy needed)."""
    s = size * 2
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = cy = size
    for r in range(size, 0, -1):
        t = 1.0 - r / size                       # 0 at rim, 1 at centre
        c = tuple(int(edge[i] + (core[i] - edge[i]) * (t ** 0.62)) for i in range(3))
        ox = light[0] * (size - r)
        oy = light[1] * (size - r)
        d.ellipse([cx - r + ox, cy - r + oy, cx + r + ox, cy + r + oy], fill=c + (255,))
    # specular highlight
    hr = size * 0.22
    hx = cx + light[0] * size * 1.1
    hy = cy + light[1] * size * 1.1
    d.ellipse([hx - hr, hy - hr, hx + hr, hy + hr], fill=(255, 252, 240, 90))
    return img


def _shadow(w, h, alpha=120):
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)
    d.ellipse([4, h * 0.30, w - 4, h * 0.86], fill=alpha)
    return img.filter(ImageFilter.GaussianBlur(max(4, h // 10)))


def live_view(w=W, h=H):
    """A still life, so a look actually has colour to work on.

    Deliberately saturated (red / orange / green / blue) and lit from the upper
    left: ClassicChrome should drain it, Velvia should blow it up, and the
    strength slider should move it continuously between the two.
    """
    img = _vgrad(w, h, (46, 48, 52), (86, 72, 58)).convert("RGBA")

    # table: a warm sweep across the lower third
    table = _vgrad(w, int(h * 0.42), (74, 58, 44), (34, 28, 24))
    mask = Image.new("L", (w, int(h * 0.42)), 0)
    ImageDraw.Draw(mask).ellipse([-w * 0.3, 0, w * 1.3, h * 0.30], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(3))
    img.paste(table, (0, int(h * 0.60)), mask)

    # No cloth anywhere near the edges.
    #
    # There used to be a saturated blue fold in the lower left. The overlay's
    # list column is ~30% opaque black, so the blue showed through the rows and
    # read as blue rectangles behind the menu -- it looked like the overlay was
    # failing to repaint. Moving it to the lower right only moved the problem:
    # it then sat under the 下一页 key and the page readout.
    #
    # The real constraint: the bottom 44 px and the left ~196 px of viewfinder
    # are covered by translucent chrome. Keep them low-saturation, and put the
    # colour in the props in the middle instead -- that is what the looks are
    # being judged on anyway.
    # shadows under the props: soft ellipses, alpha-blended (never a hard box)
    shade = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ds = ImageDraw.Draw(shade)
    for (cx, cy, rw, rh) in ((0.40, 0.745, 0.115, 0.030), (0.565, 0.772, 0.085, 0.024),
                             (0.685, 0.787, 0.062, 0.019), (0.815, 0.800, 0.048, 0.016)):
        ds.ellipse([w * (cx - rw), h * (cy - rh), w * (cx + rw), h * (cy + rh)],
                   fill=(14, 9, 6, 150))
    shade = shade.filter(ImageFilter.GaussianBlur(9))
    img.alpha_composite(shade)

    # the props: apple, orange, lime, and a small dark plum for shadow detail
    for (cx, cy, r, core, edge) in (
        (0.40, 0.66, 0.088, (198, 42, 34), (72, 12, 12)),      # apple
        (0.565, 0.705, 0.070, (238, 138, 30), (108, 46, 6)),   # orange
        (0.685, 0.735, 0.052, (118, 168, 56), (34, 62, 18)),   # lime
        (0.815, 0.760, 0.040, (86, 70, 116), (28, 22, 44)),    # plum
    ):
        size = int(min(w, h) * r)
        ball = _ball(size, core, edge)
        img.alpha_composite(ball, (int(w * cx) - size, int(h * cy) - size))

    # a warm key light glow in the top right, so highlights have a source
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dg = ImageDraw.Draw(glow)
    dg.ellipse([w * 0.55, -h * 0.35, w * 1.25, h * 0.35], fill=(255, 226, 168, 46))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(26)))

    # vignette
    vig = Image.new("L", (w, h), 0)
    dv = ImageDraw.Draw(vig)
    dv.ellipse([-w * 0.18, -h * 0.22, w * 1.18, h * 1.22], fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(40))
    dark = Image.new("RGBA", (w, h), (6, 6, 7, 255))
    img = Image.composite(img, Image.alpha_composite(img, dark), vig)

    return img.convert("RGB")


# ---------------------------------------------------------------------------
# Built-in plates: three real photographs, cycled with one click.
#
# These replaced the drawn still life (four saturated balls). The balls were
# controllable, which was the point, and useless as a test: no skin, no sky
# gradient, no neutral grey. ClassicChrome draining colour, Velvia blowing it
# up, a white-balance shift -- none of it is visible on plastic spheres. All
# three are SONY NEX-5N originals, 4:3, one subject each (see plates/CREDITS.md).
#
# Order is by filename so adding a fourth plate needs no code change.
# ---------------------------------------------------------------------------
PLATES_DIR = Path(__file__).resolve().parent / "plates"
PLATE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def plates() -> list:
    if not PLATES_DIR.is_dir():
        return []
    return sorted(p for p in PLATES_DIR.iterdir()
                  if p.is_file() and p.suffix.lower() in PLATE_SUFFIXES)


PLATE_INDEX = 0            # which built-in plate is on screen


def plate_index():
    return PLATE_INDEX


def plate_count():
    return len(plates())


def current_plate():
    """(path or None, display name)."""
    got = plates()
    if not got:
        return None, ""
    i = PLATE_INDEX % len(got)
    return got[i], got[i].stem


def cycle_plate(step=1):
    """Advance the built-in plate, wrap around.

    Also drops any uploaded photo: the upload and the built-in set are two ways
    of answering the same question, and a click on 「底图」 is a clear statement
    that the caller wants the built-in ones back.
    """
    global PLATE_INDEX
    n = plate_count()
    if n:
        PLATE_INDEX = (PLATE_INDEX + step) % n
    clear_user_plate()
    return PLATE_INDEX


def set_plate_index(i):
    global PLATE_INDEX
    n = plate_count()
    PLATE_INDEX = (int(i) % n) if n else 0
    return PLATE_INDEX


# ---------------------------------------------------------------------------
# User-supplied plate: "load my own photo and switch looks on it".
#
# Set once from the page (POST /upload) and every look is then re-graded from
# that photo instead of the built-in plate. Kept as a module-level path so
# both the HTTP handler and the PNG renderer see the same picture.
# ---------------------------------------------------------------------------
USER_PLATE = None          # absolute path to the uploaded image, or None
USER_PLATE_NAME = ""       # original filename, for the UI


def set_user_plate(path, name=""):
    global USER_PLATE, USER_PLATE_NAME
    USER_PLATE = str(path) if path else None
    USER_PLATE_NAME = name or ""
    return USER_PLATE


def clear_user_plate():
    return set_user_plate(None)


def cover(img, w=W, h=H):
    """Scale-to-fill and centre-crop, so any aspect ratio lands on 640x480."""
    img = img.convert("RGB")
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return Image.new("RGB", (w, h), (20, 20, 22))
    scale = max(w / iw, h / ih)
    nw, nh = max(w, int(iw * scale + 0.5)), max(h, int(ih * scale + 0.5))
    img = img.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - w) // 2, (nh - h) // 2
    return img.crop((left, top, left + w, top + h))


_BASE_CACHE = {}           # (path, stat stamp, w, h) -> RGB image


def base_image(w=W, h=H):
    """The ungraded frame: uploaded photo, else the current built-in plate.

    `live_view()` is still the last resort -- if sim/plates/ is missing (a fresh
    clone that ignored it, or someone deleted it) the drawn still life keeps the
    page working instead of showing a black frame.

    Decoding a 1280x960 JPEG takes ~12 ms, and one cold load grades 19 looks, so
    the decoded frame is cached by (path, size, mtime). Editing a plate file in
    place changes its stat stamp and is picked up without a restart.
    """
    global _BASE_CACHE
    src = None
    if USER_PLATE and Path(USER_PLATE).exists():
        src = USER_PLATE
    else:
        path, _name = current_plate()
        if path is not None:
            src = str(path)
    if src:
        try:
            st = os.stat(src)
            key = (src, st.st_size, st.st_mtime_ns, w, h)
            hit = _BASE_CACHE.get(key)
            if hit is not None:
                return hit
            img = cover(Image.open(src), w, h)
            # One entry is all that is ever needed: a switch replaces it.
            _BASE_CACHE = {key: img}
            return img
        except Exception:
            pass        # broken/unreadable plate: fall back rather than 500
    return live_view(w, h)


def render(scene, live=True, size=(W, H), slot=0, strength=10, base=None):
    if live:
        base_img = base if base is not None else live_view(*size)
        base = base_img.convert("RGBA")
        if slot:
            import grade
            base = grade.grade(base_img.convert("RGB"), slot, strength).convert("RGBA")
    else:
        base = Image.new("RGBA", size, (24, 27, 31, 255))
    # 每个 node 单独合成（v3.50 修正）。
    #
    # 为什么不能全画在同一层上：PIL 的 ImageDraw 在 RGBA 上是**覆盖**，
    # 不是混合。往同一层连画两个 (0,0,0,77) 的矩形，结果是 (0,0,0,77) ——
    # 第二块完全"消失"，alpha 没有累积。
    #
    # 后果很严重：这个仿真器**一直在低报层叠效果**。C_BG 和 C_CELL 都是
    # 30% 黑，真机上"行底板叠在条带背景上"会变成 51% 黑（肉眼可见的硬边色块），
    # 而仿真器渲染出来两块一模一样 —— 于是我们照着仿真器说"看着没问题"。
    # 用户第一次上机就看到了那些边缘。
    #
    # 现在每个 node 画到自己的一层再 alpha_composite，层叠关系与真机一致。
    out = base.convert("RGBA")
    for n in scene.get("nodes", []):
        x, y, w, h = n["x"], n["y"], n["w"], n["h"]
        r, g, b, a = n["c"]
        if w <= 0 or h <= 0:
            continue
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        box = [round(x), round(y), round(x + w - 1), round(y + h - 1)]
        if n["k"] == 1:                       # GEN_Panel
            d.rectangle(box, fill=(r, g, b, a))
        else:                                 # GEN_Label
            text = n.get("t") or ""
            if not text:
                continue
            fs = max(11, min(17, int(round(h * 0.62))))
            f = _font(fs)
            tb = d.textbbox((0, 0), text, font=f)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            if w < 60:                        # small key: centre the glyph
                tx = x + (w - tw) / 2 - tb[0]
            else:
                tx = x - tb[0]
            ty = y + (h - th) / 2 - tb[1]
            d.text((tx, ty), text, font=f, fill=(r, g, b, a))
        out = Image.alpha_composite(out, layer)

    return out.convert("RGB")


def save_png(scene, out, slot=0, strength=10):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    render(scene, slot=slot, strength=strength).save(out)
    return out


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "--live":
        out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("sim/build/live.png")
        out.parent.mkdir(parents=True, exist_ok=True)
        live_view().save(out)
        print("wrote", out)
    else:
        import json

        scene = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")) if len(sys.argv) > 1 else {"nodes": []}
        print(save_png(scene, "sim/build/preview.png"))
