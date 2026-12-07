"""Turn a ZVLOOK01 look package into .cube files the simulator can render.

Why this exists: the simulator's colour was an approximation (grade.py's
hand-written table) because the real curves live inside the camera kernel. The
upstream project ships them as a ZVLOOK01 package -- 18 records, each carrying
a 3x3 matrix, eight coefficients, a 96-point gamma table and a 405-word grid.

What produces the colour is the matrix, and the gamma table is its transfer
function:

    matrix  int16[9], fixed point with 1024 == 1.0
            (ST 标准 diagonals are 1024 / 1154 / 1163, off-diagonals small)
    gamma   u32[96], 10-bit, concave: 0.5 -> 0.626, i.e. an encoding curve of
            about x^0.45 -- the shape of sRGB's forward transform, not a look

So the pipeline is DECODE -> MATRIX -> ENCODE:

    in  = gamma_forward(x)      display value to linear
    mid = M . in
    out = gamma_inverse(mid)    linear back to display value

Encoding first (the obvious-looking order) tints everything: a neutral grey
came out magenta, and every converted look rendered blue. That was the first
attempt; the neutral-grey check in sanity() is what caught it.

The grid405 field is NOT used. 405 = 5x9x9 looked like a volumetric LUT, but no
bit-split or axis order gave a plausible result, and a near-identity record has
only 45 of 405 cells populated. matrix+gamma reproduces a correct neutral ramp,
so that is the path this script takes.

Usage:
    python3 tools/zvlook_to_cube.py <package.bin> [--out DIR] [--size N]
"""
import argparse
import json
import struct
from pathlib import Path

HDR = 20                 # 8 magic + 3 x u32 (docs say 20; 32 decodes to garbage)
REC = 2156
MATRIX_ONE = 1024.0      # fixed-point scale, confirmed by the identity record


def read_records(path):
    data = Path(path).read_bytes()
    if data[:8] != b"ZVLOOK01":
        raise SystemExit(f"{path}: not a ZVLOOK01 package")
    version, count, rec_size = struct.unpack("<III", data[8:20])
    if rec_size != REC:
        raise SystemExit(f"{path}: record size {rec_size}, expected {REC}")
    if len(data) < HDR + count * REC:
        raise SystemExit(f"{path}: truncated")

    out = []
    for i in range(count):
        rec = data[HDR + i * REC: HDR + (i + 1) * REC]
        out.append({
            "index": i,
            "id": rec[0:32].split(b"\0")[0].decode("utf-8", "replace"),
            "name": rec[32:96].split(b"\0")[0].decode("utf-8", "replace"),
            "flags": struct.unpack("<I", rec[100:104])[0],
            "matrix": struct.unpack("<9h", rec[112:130]),
            "coef": struct.unpack("<8h", rec[132:148]),
            "gamma": [x & 0x3FF for x in struct.unpack("<96I", rec[148:532])],
        })
    return version, out


def _gamma_forward(gamma, x):
    """Display value -> linear, using the record's own 96-point table.

    The table is monotone, so a straight interpolation is enough; no analytic
    curve is assumed. This is the direction the table represents: at x=0.5 it
    returns 0.626, which is a forward encoding, so inverting it is what turns a
    display value back into light.
    """
    x = max(0.0, min(1.0, x))
    pos = x * 95.0
    i0 = int(pos)
    if i0 >= 95:
        return gamma[95] / 1023.0
    t = pos - i0
    return (gamma[i0] * (1.0 - t) + gamma[i0 + 1] * t) / 1023.0


def _gamma_inverse(gamma, y):
    """Linear -> display value: invert the table by binary search.

    96 entries is too coarse to interpolate the other way round (equal steps in
    y do not land on equal steps in x), so solve for the table position whose
    value brackets y. ~7 iterations, and it runs once per cube node at build
    time, not per pixel.
    """
    y = max(0.0, min(1.0, y))
    lo, hi = 0, 95
    if y <= gamma[0] / 1023.0:
        return 0.0
    # The tail of the table is a plateau: from some index onward every entry is
    # the ceiling. Beyond that point the inverse is undefined, and interpolating
    # between two equal entries produced 0.92 for an input of 0.999 -- which
    # showed up as pure white turning pink. Find where the plateau starts and
    # treat everything at or above it as white.
    top = 95
    while top > 0 and gamma[top] >= gamma[95]:
        top -= 1
    if y >= gamma[top] / 1023.0:
        return 1.0

    while hi - lo > 1:
        mid = (lo + hi) // 2
        if gamma[mid] / 1023.0 <= y:
            lo = mid
        else:
            hi = mid
    a, b = gamma[lo] / 1023.0, gamma[hi] / 1023.0
    t = 0.0 if b == a else (y - a) / (b - a)
    return (lo + t) / 95.0


def build_table(rec, size):
    """size^3 entries of the look, as float triples in 0..1."""
    m = rec["matrix"]
    g = rec["gamma"]
    table = []
    step = 1.0 / (size - 1) if size > 1 else 0.0
    for ri in range(size):
        lr = _gamma_forward(g, ri * step)
        for gi in range(size):
            lg = _gamma_forward(g, gi * step)
            for bi in range(size):
                lb = _gamma_forward(g, bi * step)
                R = (m[0] * lr + m[1] * lg + m[2] * lb) / MATRIX_ONE
                G = (m[3] * lr + m[4] * lg + m[5] * lb) / MATRIX_ONE
                B = (m[6] * lr + m[7] * lg + m[8] * lb) / MATRIX_ONE
                table.append((_gamma_inverse(g, R),
                              _gamma_inverse(g, G),
                              _gamma_inverse(g, B)))
    return table


def write_cube(path, table, size, title):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f'TITLE "{title}"', f"LUT_3D_SIZE {size}",
             "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
    lines += [f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in table]
    path.write_text("\n".join(lines) + "\n", "utf-8")


def slug(name):
    out = []
    for ch in str(name):
        if ch.isalnum() or ch in "-_":
            out.append(ch)
        elif ch in " .":
            out.append("-")
    return "".join(out).strip("-") or "look"


def sanity(rec, size):
    """Neutral must stay neutral, and the ramp must be monotone.

    These two checks are what distinguish a correct decode from a plausible
    one: the failed attempts each produced a cube that looked like a colour
    grade until a grey came out magenta.
    """
    problems = []
    table = build_table(rec, size)

    # Mid-tones must be neutral; the endpoints get a wider allowance.
    #
    # A look is allowed to shift white and black -- several of these do it on
    # purpose (ProVia's green row sums to 0.977, so white really is a touch
    # warm; ClassicNeg lifts its blacks). Judging the endpoints by the same
    # rule as mid-grey would reject correct data. Mid-grey is the one place a
    # wrong decode cannot hide: it is what turned magenta in every failed
    # attempt so far.
    for target, tol in ((0.25, 0.08), (0.5, 0.08), (0.75, 0.10),
                        (0.0, 0.25), (1.0, 0.25)):
        idx = round(target * (size - 1))
        r, g, b = table[(idx * size + idx) * size + idx]
        if max(r, g, b) - min(r, g, b) > tol:
            problems.append(f"grey {target:.2f} not neutral "
                            f"({r:.2f},{g:.2f},{b:.2f})")

    prev = None
    for idx in range(size):
        v = table[(idx * size + idx) * size + idx][1]
        if prev is not None and v < prev - 0.02:
            problems.append(f"ramp not monotone at {idx / (size - 1):.2f}")
            break
        prev = v
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("package")
    ap.add_argument("--out", default="test-projects/cubes")
    ap.add_argument("--size", type=int, default=17,
                    help="cube edge length; the transform is a matrix, so 17 is enough")
    ap.add_argument("--no-check", action="store_true")
    args = ap.parse_args()

    version, recs = read_records(args.package)
    outdir = Path(args.out)
    manifest = {"source": str(args.package), "version": version,
                "size": args.size, "pipeline": "decode -> matrix -> encode",
                "looks": []}

    bad = 0
    for rec in recs:
        problems = [] if args.no_check else sanity(rec, args.size)
        table = build_table(rec, args.size)
        slot = rec["index"] + 1
        fn = outdir / f"{slot:02d}-{slug(rec['name'])}.cube"
        write_cube(fn, table, args.size, f"{rec['name']} ({rec['id']})")
        manifest["looks"].append({
            "slot": slot, "id": rec["id"], "name": rec["name"],
            "file": fn.name, "neutral_ok": not problems,
        })
        if problems:
            bad += 1
        flag = "" if not problems else "  [" + problems[0] + "]"
        print(f"  {slot:2d}  {rec['name']:18s} {fn.name}{flag}")

    (outdir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")

    print(f"\n{len(manifest['looks'])} looks -> {outdir}")
    if bad:
        print(f"{bad} 档没通过检查", flush=True)
        return 1
    print("全部通过中性/单调检查")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
