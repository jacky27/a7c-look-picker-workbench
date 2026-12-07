"""Dump every label in adjust mode with its y position, to see what overlaps."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from simlib import Sim   # noqa: E402


def main():
    s = Sim()
    s.open_overlay()
    s.wake_touch()
    s.tap(70, 210)          # pick a look
    sc = s.scene()
    print("mode before card tap:", sc["menu"]["mode"])

    # bottom card -> adjust
    s.tap(100, 448)
    sc = s.scene()
    m = sc["menu"]
    print("mode after  card tap:", m["mode"], " field:", m["field"])
    print("adj_count:", s.model()["adj_count"])
    print("field names:", [f["name"] for f in s.model()["fields"]])
    print()

    sc = s.scene()
    print("scene keys:", list(sc.keys()))
    nodes = sc["nodes"]
    print("node count:", len(nodes))
    if nodes:
        print("node[0] =", json.dumps(nodes[0], ensure_ascii=False))
    print()

    labels = []
    for n in nodes:
        t = n.get("text") or n.get("t") or ""
        y = n.get("y")
        if t and isinstance(y, (int, float)):
            labels.append((round(y, 1), round(n.get("h", 0), 1), round(n.get("x", 0), 1), t))
    labels.sort()
    print("%8s %6s %6s  %s" % ("y", "h", "x", "text"))
    for y, h, x, t in labels:
        print("%8.1f %6.1f %6.1f  %s" % (y, h, x, t))


if __name__ == "__main__":
    main()
