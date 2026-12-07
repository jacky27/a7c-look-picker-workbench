"""Turn the simulator's scene JSON into pixels.

The C side only knows geometry, colour and text -- which is exactly what the
real overlay hands to Sony's compositor. Font metrics and alpha blending happen
here, so the picture is an approximation of the camera screen, not a pixel-exact
copy. Layout, hit areas and state, on the other hand, are the real ones.

`live_view()` is also served to the browser simulator as /live.png; the page
then grades it per look so the picture really changes when you pick one.
"""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

W, H = 640, 480
FONT_CANDIDATES = [
    # macOS first. This list used to be Windows-only, so on a Mac every CJK
    # glyph fell back to Pillow's bitmap font and rendered as a tofu box -- the
    # overlay looked structurally right and completely unreadable.
    # Names verified on this machine; PingFang is absent here, Hiragino is not.
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    # Windows
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhl.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    # Linux
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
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
# User-supplied plate: "load my own photo and switch looks on it".
#
# Set once from the page (POST /upload) and every look is then re-graded from
# that photo instead of the built-in still life. Kept as a module-level path so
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


PLATES_DIR = Path(__file__).resolve().parent / "plates"
BUILTIN_PLATE = "plate.jpg"


def builtin_plate(index=0):
    """Path to the bundled frame, or None when it is missing.

    One frame, not a set: a look that shifts colour needs something honest to
    shift. Drawn balls had no skin tone, no sky gradient and no neutral grey,
    so the difference between looks was invisible. A real frame -- environmental
    portrait, Straight-out-of-camera Standard -- makes it visible.
    """
    p = PLATES_DIR / BUILTIN_PLATE
    if p.exists():
        return p
    hits = sorted(PLATES_DIR.glob("*.jpg")) + sorted(PLATES_DIR.glob("*.png"))
    return hits[0] if hits else None


def base_image(w=W, h=H, index=0):
    """The ungraded frame, most specific first: the selected library photo, the
    bundled photo, then the drawn still life as a last resort.

    The library photo comes from sim/media.py, which owns the selection and
    persists it -- so reloading the page shows the same frame it showed before,
    without this module holding any state of its own."""
    try:
        import media
        sel = media.selected_path()
    except Exception:
        sel = None
    if sel is not None:
        try:
            return cover(Image.open(sel), w, h)
        except Exception:
            pass        # unreadable file: fall back rather than 500 the page

    if USER_PLATE and Path(USER_PLATE).exists():
        try:
            return cover(Image.open(USER_PLATE), w, h)
        except Exception:
            pass
    p = builtin_plate(index)
    if p:
        try:
            return cover(Image.open(p), w, h)
        except Exception:
            pass
    return live_view(w, h)


def render(scene, live=True, size=(W, H), slot=0, strength=10, base=None):
    if live:
        base_img = base if base is not None else base_image(*size)
        base = base_img.convert("RGBA")
        if slot:
            import grade
            base = grade.grade(base_img.convert("RGB"), slot, strength).convert("RGBA")
    else:
        base = Image.new("RGBA", size, (24, 27, 31, 255))
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    for n in scene.get("nodes", []):
        x, y, w, h = n["x"], n["y"], n["w"], n["h"]
        r, g, b, a = n["c"]
        if w <= 0 or h <= 0:
            continue
        box = [round(x), round(y), round(x + w - 1), round(y + h - 1)]
        if n["k"] == 1:                       # GEN_Panel
            d.rectangle(box, fill=(r, g, b, a))
            continue

        # GEN_Label
        text = n.get("t") or ""
        if not text:
            continue
        # Font size from the body's measured metrics, not a guess.
        #
        # docs/28 §2-§3 in the main project measured a CJK glyph's INK at
        # ~22 px on the camera, inside a 24 px text box. So the body's font
        # fills its box almost completely (22/24 = 92%). This used to be
        # h * 0.62 (~15 px at h=24), which drew every label visibly smaller
        # than the camera does and made the whole panel look airy compared
        # to the real screen.
        #
        # Aim for ink == 0.9 * box height, capped so a tall box does not
        # produce an absurd size. Pillow's CJK ink tracks the point size
        # closely for this face (22 px font -> 22 px ink for 标/准), so the
        # point size can be taken straight from the target ink.
        target_ink = h * 0.9
        fs = max(9, min(26, int(round(target_ink))))
        f = _font(fs)
        tb = d.textbbox((0, 0), text, font=f)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]

        # Alignment. The body has two rules and they are not the same:
        #   default   box < 60 -> centred, box >= 60 -> left-aligned
        #   explicit  set_halign(1) -> centred whatever the box width
        # The overlay uses the explicit form for list rows (row_text() does
        # place -> set_text -> set_halign(1)), so ignoring "halign" drew every
        # row left-aligned while the camera centres it -- the biggest single
        # visual difference from the body. An older dylib has no halign field,
        # in which case -1 falls through to the default rule, which is what
        # that build actually did.
        halign = n.get("halign", -1)
        if halign == 1:
            tx = x + (w - tw) / 2 - tb[0]
        elif halign == 2:
            tx = x + w - tw - tb[0]
        elif halign == 0:
            tx = x - tb[0]
        elif w < 60:
            tx = x + (w - tw) / 2 - tb[0]
        else:
            tx = x - tb[0]
        ty = y + (h - th) / 2 - tb[1]

        # Clip horizontally to the box, because the body does. docs/28: "overflow
        # is a hard cut, not padding" -- GEN_Label cuts at the box edge instead
        # of leaving the glyph whole. Drawing unclipped made an over-long name
        # look fine here and chopped on the camera, which is what sent seven
        # rounds of "fix the font width" in the wrong direction. Reproducing the
        # cut means a name that overflows is visibly wrong in the preview before
        # it ever reaches the body.
        #
        # Vertical extent is NOT clipped: the box is 24 px and CJK glyphs
        # legitimately ride a little outside it on the body.
        if tx < x or tx + tw > x + w:
            tile = Image.new("RGBA", layer.size, (0, 0, 0, 0))
            ImageDraw.Draw(tile).text((tx, ty), text, font=f, fill=(r, g, b, a))
            crop = Image.new("L", layer.size, 0)
            ImageDraw.Draw(crop).rectangle(box, fill=255)
            tile.putalpha(ImageChops.multiply(tile.getchannel("A"), crop))
            layer.alpha_composite(tile)
        else:
            d.text((tx, ty), text, font=f, fill=(r, g, b, a))

    return Image.alpha_composite(base, layer).convert("RGB")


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
