# -*- coding: utf-8 -*-
"""后端对比：体积精度、三角面数、耗时、拓扑（genus）。

用法：python bench/backends.py
"""

from __future__ import annotations

import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass

import forma  # noqa: E402
from forma.backend import get_backend  # noqa: E402

# 解析体积（与 form 无关的独立计算）
PI = math.pi
REF = {
    "disc": PI * (56 * 56 * 5 - 4 * 4.4**2 * 5 - 4 * 2.8**2 * 5),
    "flange": PI * ((45**2 - 14**2) * 8 + (28**2 - 14**2) * 22) - 6 * PI * 3**2 * 8,
}

CASES = [
    ("disc", "voxel"),
    ("disc", "manifold"),
    ("bracket", "voxel"),
    ("flange", "voxel"),
    ("flange", "manifold"),
]


def run(name, backend):
    path = os.path.join(ROOT, "examples", "%s.forma" % name)
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    t0 = time.time()
    model = forma.evaluate(src)
    r = get_backend(backend).mesh(model.root(), None, model.tol)
    dt = time.time() - t0
    ref = REF.get(name)
    err = abs(r["volume"] - ref) / ref * 100 if ref else None
    return {
        "part": name,
        "backend": backend,
        "volume": r["volume"],
        "ref": ref,
        "err_pct": err,
        "triangles": len(r["T"]),
        "res": r["res"],
        "genus": r.get("genus"),
        "seconds": dt,
        "hash": model.hash(),
    }


def main():
    rows = []
    print("%-9s %-9s %11s %9s %9s %9s %6s" % ("零件", "后端", "体积", "误差%", "面数", "耗时s", "genus"))
    print("-" * 76)
    for name, backend in CASES:
        r = run(name, backend)
        rows.append(r)
        print(
            "%-9s %-9s %11.1f %9s %9s %9.2f %6s"
            % (
                r["part"],
                r["backend"],
                r["volume"],
                ("%.2f" % r["err_pct"]) if r["err_pct"] is not None else "-",
                "%d" % r["triangles"],
                r["seconds"],
                r["genus"] if r["genus"] is not None else "-",
            )
        )
    outp = os.path.join(ROOT, "bench", "backends.json")
    with open(outp, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=2)
    print("\n已写入 %s" % outp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
