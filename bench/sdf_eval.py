# -*- coding: utf-8 -*-
"""SDF 求值模式的对照实验：tree / codegen / grid。

只测**求值**本身（同样的点集），不掺入网格化的开销，
这样能看清瓶颈到底在哪一层。

用法：python bench/sdf_eval.py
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

import numpy as np  # noqa: E402

import forma  # noqa: E402
from forma.fastpath import make_evaluator  # noqa: E402

REF = {"disc": 47551.0}


def sample_points(node, n=120_000, seed=7):
    lo, hi = node.bounds()
    rng = np.random.default_rng(seed)
    return lo + (hi - lo) * rng.random((n, 3))


def time_points(fn, pts):
    """pts 是 (x, y, z) Python 元组列表，避免把 numpy 取值开销算进来。"""
    t0 = time.perf_counter()
    acc = 0.0
    for x, y, z in pts:
        acc += fn(x, y, z)
    return time.perf_counter() - t0, acc


def main():
    src_path = os.path.join(ROOT, "examples", "disc.forma")
    with open(src_path, encoding="utf-8") as fh:
        model = forma.evaluate(fh.read())
    node = model.root()

    arr = sample_points(node)
    # 一次性转成 Python 元组，后面只测求值本身
    pts = [(float(a), float(b), float(c)) for a, b, c in arr]
    # 预热（编译代码、构建采样场）
    evs = {
        "tree": make_evaluator(node, "tree"),
        "codegen": make_evaluator(node, "codegen"),
        "grid": make_evaluator(node, "grid", res=0.8),
    }

    print("SDF 求值对照（%d 个随机点，disc 零件）" % len(pts))
    print("=" * 74)
    print("%-10s %10s %12s %14s" % ("模式", "总耗时 s", "单点 µs", "与 tree 的差"))
    print("-" * 74)

    # 基线：纯循环 + 函数调用开销
    base_dt, _ = time_points(lambda x, y, z: 0.0, pts)
    print("%-10s %10.3f %12.2f %14s" % ("(循环开销)", base_dt, base_dt / len(pts) * 1e6, "-"))

    base = None
    ref_val = None
    rows = []
    for name, fn in evs.items():
        dt, acc = time_points(fn, pts)
        if base is None:
            base = dt
        maxdiff = 0.0
        if ref_val is not None:
            for x, y, z in pts[:2000]:
                a = evs["tree"](x, y, z)
                b = fn(x, y, z)
                maxdiff = max(maxdiff, abs(a - b))
        else:
            ref_val = acc
        net = max(dt - base_dt, 1e-9)
        rows.append({"mode": name, "seconds": dt, "net_seconds": net, "us_per_point": net / len(pts) * 1e6})
        print("%-10s %10.3f %12.2f %14s" % (name, dt, net / len(pts) * 1e6,
                                            "-" if name == "tree" else "max|Δ| = %.4f mm" % maxdiff))

    print("-" * 74)
    # 推算 manifold 端到端：disc 那次 34s 里绝大部分是回调
    calls = 6_200_000
    print("推算 level_set 端到端（约 %.1f 百万次回调）：" % (calls / 1e6))
    for r in rows:
        print("  %-10s ≈ %5.1f s" % (r["mode"], r["us_per_point"] * calls / 1e6))

    outp = os.path.join(ROOT, "bench", "sdf_eval.json")
    with open(outp, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=2)
    print("\n已写入 %s" % outp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
