"""Real .cube 3D-LUT support for the simulator.

Why this file exists: `grade.py` fakes the 18 looks with hand-picked numbers.
A `.cube` file is the actual artefact colourists exchange, and applying one is
exact -- trilinear interpolation over the lattice, no guessing. So if a real
LUT for a look is available (from the camera's own preset package, from the
upstream training pipeline, or from a film-simulator), the preview can show the
true transform instead of an approximation.

Scope: this is the *desktop* half of the imaging layer. The camera runs
`zvc_fl4.ko` on the ISP; nothing here is a port of that module.

Format: Resolve / Adobe style .cube, `LUT_3D_SIZE N`, N^3 lines of "r g b" in
the order red fastest, then green, then blue. Only what is needed is parsed.
"""
from pathlib import Path

import numpy as np
from PIL import Image


class CubeLUT:
    """A 3D LUT loaded from a .cube file, applied with trilinear interpolation."""

    def __init__(self, size, table, title=""):
        self.size = size
        self.table = table            # (N, N, N, 3) float32, indexed [b, g, r]
        self.title = title

    @classmethod
    def load(cls, path):
        path = Path(path)
        size = None
        title = ""
        values = []
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                head = s.split(None, 1)[0].upper()
                if head == "TITLE":
                    title = s[len("TITLE"):].strip().strip('"')
                    continue
                if head == "LUT_3D_SIZE":
                    size = int(s.split()[1])
                    continue
                if head in ("DOMAIN_MIN", "DOMAIN_MAX", "LUT_1D_SIZE"):
                    continue        # assumed 0..1; 1D LUTs are not supported
                if head[0].isdigit() or head[0] in "+-.":
                    parts = s.split()
                    if len(parts) >= 3:
                        values.append((float(parts[0]), float(parts[1]), float(parts[2])))
                # anything else is metadata we do not need
        if not size:
            raise ValueError("no LUT_3D_SIZE in " + str(path))
        need = size ** 3
        if len(values) < need:
            raise ValueError(f"{path.name}: expected {need} entries, got {len(values)}")

        arr = np.asarray(values[:need], dtype=np.float32)
        # .cube order: r fastest, then g, then b  ->  reshape to [b, g, r, 3]
        arr = arr.reshape(size, size, size, 3)
        return cls(size, arr, title)

    def apply(self, img, strength=1.0):
        """Apply to a PIL image. strength 1.0 = full LUT, 0.0 = untouched."""
        rgb = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
        out = self._interp(rgb)
        if strength < 1.0:
            k = max(0.0, min(1.0, float(strength)))
            out = rgb * (1.0 - k) + out * k
        out = np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8)
        return Image.fromarray(out, "RGB")

    def _interp(self, rgb):
        """Trilinear interpolation, vectorised over the whole image."""
        n = self.size
        pos = np.clip(rgb, 0.0, 1.0) * (n - 1)          # (H, W, 3)
        i0 = np.floor(pos).astype(np.int32)
        i1 = np.minimum(i0 + 1, n - 1)
        f = pos - i0
        # index order in the table is [b, g, r]
        Bi0, Gi0, Ri0 = i0[..., 2], i0[..., 1], i0[..., 0]
        Bi1, Gi1, Ri1 = i1[..., 2], i1[..., 1], i1[..., 0]
        fr, fg, fb = f[..., 0:1], f[..., 1:2], f[..., 2:3]
        t = self.table

        c000 = t[Bi0, Gi0, Ri0]
        c100 = t[Bi0, Gi0, Ri1]
        c010 = t[Bi0, Gi1, Ri0]
        c110 = t[Bi0, Gi1, Ri1]
        c001 = t[Bi1, Gi0, Ri0]
        c101 = t[Bi1, Gi0, Ri1]
        c011 = t[Bi1, Gi1, Ri0]
        c111 = t[Bi1, Gi1, Ri1]

        c00 = c000 + (c100 - c000) * fr
        c01 = c001 + (c101 - c001) * fr
        c10 = c010 + (c110 - c010) * fr
        c11 = c011 + (c111 - c011) * fr
        c0 = c00 + (c10 - c00) * fg
        c1 = c01 + (c11 - c01) * fg
        return c0 + (c1 - c0) * fb


def load_any(path):
    """Load a .cube, or return None if the file is not one we understand."""
    try:
        return CubeLUT.load(path)
    except Exception:
        return None


if __name__ == "__main__":
    import sys

    lut = CubeLUT.load(sys.argv[1])
    print(f"{Path(sys.argv[1]).name}: {lut.size}^3 grid, title={lut.title!r}")
    src = Image.open(sys.argv[2]) if len(sys.argv) > 2 else None
    if src is not None:
        out = lut.apply(src)
        dst = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("lut-demo-out.png")
        out.save(dst)
        print("wrote", dst)
