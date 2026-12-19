# -*- coding: utf-8 -*-
"""把装配好的三个零件渲染成一张等轴测图（按零件着色，带图例）。

用法：python examples/bearing/render_assembly.py
"""

from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import forma  # noqa: E402
from forma.out import _basis  # noqa: E402

SRC = os.path.join(HERE, "assembly.forma")
OUT = os.path.join(ROOT, "out", "bearing", "assembly.png")

# 三个零件用不同基色，便于区分
COLORS = {
    "housing": (150, 164, 178),   # 钢灰
    "bearing": (214, 170, 86),    # 轴承：黄铜色
    "shaft": (120, 133, 150),     # 轴：深灰
}
SIZE = 900


def main():
    model = forma.load(SRC)
    roots = model.roots()
    meshes = [(n, model.mesh(node)) for n, node in roots]

    f, r, u = _basis((0.78, -1.0, 0.62), (0.0, 0.0, 1.0))

    px_all = np.concatenate([m["V"] @ r for _, m in meshes])
    py_all = np.concatenate([m["V"] @ u for _, m in meshes])
    mnx, mxx = float(px_all.min()), float(px_all.max())
    mny, mxy = float(py_all.min()), float(py_all.max())
    ext = max(mxx - mnx, mxy - mny)
    k = SIZE * 0.82 / ext
    cx, cy = (mnx + mxx) / 2, (mny + mxy) / 2

    img = Image.new("RGB", (SIZE, SIZE), (250, 250, 250))
    dr = ImageDraw.Draw(img)

    # 收集所有三角形：投影坐标、深度、颜色
    tris = []
    for name, m in meshes:
        V, T = m["V"], m["T"]
        sx = (V @ r - cx) * k + SIZE / 2
        sy = SIZE / 2 - (V @ u - cy) * k
        pz = V @ f
        tri = V[T]
        nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        ln = np.linalg.norm(nrm, axis=1)
        ln[ln == 0] = 1.0
        nrm = nrm / ln[:, None]
        light = f + np.array([0.25, 0.30, 0.45])
        light = light / np.linalg.norm(light)
        shade = 0.32 + 0.68 * np.abs(nrm @ light)
        base = np.array(COLORS.get(name, (170, 175, 185)), dtype=float)
        depth = pz[T].mean(axis=1)
        pts = np.stack([sx, sy], axis=1)
        for i in range(len(T)):
            t = T[i]
            c = tuple(int(min(255, x)) for x in base * shade[i])
            tris.append((depth[i], (tuple(pts[t[0]]), tuple(pts[t[1]]), tuple(pts[t[2]])), c))

    # 画家算法：远 → 近
    tris.sort(key=lambda x: x[0])
    for _, poly, c in tris:
        dr.polygon(poly, fill=c)

    # 图例
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 22)
    except Exception:
        font = ImageFont.load_default()
    y = 24
    for name, color in COLORS.items():
        dr.rectangle([24, y, 54, y + 22], fill=color, outline=(60, 60, 60))
        dr.text((64, y - 2), name, fill=(30, 30, 30), font=font)
        y += 30

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    img.save(OUT)
    print("saved", OUT, "triangles", len(tris))
    return 0


if __name__ == "__main__":
    sys.exit(main())
