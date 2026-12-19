# -*- coding: utf-8 -*-
"""输出层：STL / OBJ / 3MF / PNG，零第三方依赖（仅用标准库 + Pillow 画图）。"""

from __future__ import annotations

import os
import struct
import zipfile
from io import BytesIO

import numpy as np

from .errors import FormaError


# ---------------------------------------------------------------- 网格
def write_stl(path, m):
    V, T = m["V"], m["T"]
    tri = V[T]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(n, axis=1)
    ln[ln == 0] = 1.0
    n = n / ln[:, None]
    with open(path, "wb") as fh:
        fh.write(b"forma binary stl".ljust(80, b" "))
        fh.write(struct.pack("<I", len(T)))
        rec = np.concatenate([n, tri[:, 0], tri[:, 1], tri[:, 2]], axis=1).astype("<f4")
        attr = np.zeros((len(T), 1), dtype="<u2")
        arr = np.concatenate([rec.view(np.uint8).reshape(len(T), 48), attr.view(np.uint8).reshape(len(T), 2)], axis=1)
        fh.write(arr.tobytes())


def stl_bytes(m) -> bytes:
    """二进制 STL 的内存形态（打包用）。"""
    V, T = m["V"], m["T"]
    tri = V[T]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(n, axis=1)
    ln[ln == 0] = 1.0
    n = n / ln[:, None]
    rec = np.concatenate([n, tri[:, 0], tri[:, 1], tri[:, 2]], axis=1).astype("<f4")
    attr = np.zeros((len(T), 1), dtype="<u2")
    arr = np.concatenate(
        [rec.view(np.uint8).reshape(len(T), 48), attr.view(np.uint8).reshape(len(T), 2)], axis=1
    )
    return b"forma binary stl".ljust(80, b" ") + struct.pack("<I", len(T)) + arr.tobytes()


def write_obj(path, m):
    V, T = m["V"], m["T"]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# forma export\n")
        for v in V:
            fh.write("v %.4f %.4f %.4f\n" % (v[0], v[1], v[2]))
        for t in T:
            fh.write("f %d %d %d\n" % (t[0] + 1, t[1] + 1, t[2] + 1))


def three_mf_bytes_multi(items, name="assembly") -> bytes:
    """把多个零件写进一个 3MF（每个零件一个 object，保留零件边界）。"""
    if not items:
        raise FormaError("3MF 没有可写入的零件", code="E_EMPTY")
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>\n',
        '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n',
        "<metadata name=\"Title\">%s</metadata>\n" % _xml(name),
        "<resources>\n",
    ]
    for idx, (obj_name, m) in enumerate(items, start=1):
        V, T = m["V"], m["T"]
        parts.append('<object id="%d" name="%s" type="model"><mesh><vertices>\n' % (idx, _xml(obj_name)))
        parts += ['<vertex x="%.5f" y="%.5f" z="%.5f"/>\n' % (v[0], v[1], v[2]) for v in V]
        parts.append("</vertices><triangles>\n")
        parts += ['<triangle v1="%d" v2="%d" v3="%d"/>\n' % (t[0], t[1], t[2]) for t in T]
        parts.append("</triangles></mesh></object>\n")
    parts.append("</resources>\n<build>\n")
    for idx in range(1, len(items) + 1):
        parts.append('<item objectid="%d"/>\n' % idx)
    parts.append("</build>\n</model>\n")
    model = "".join(parts)

    ct = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
    )
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for cname, data in (
            ("[Content_Types].xml", ct),
            ("_rels/.rels", rels),
            ("3D/3dmodel.model", model),
        ):
            info = zipfile.ZipInfo(cname, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return buf.getvalue()


def three_mf_bytes(m, name="part") -> bytes:
    return three_mf_bytes_multi([(name, m)], name)


def write_3mf(path, m, name="part"):
    with open(path, "wb") as fh:
        fh.write(three_mf_bytes(m, name))


def _xml(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ---------------------------------------------------------------- 渲染
def _basis(fwd, up_hint):
    f = np.asarray(fwd, float)
    f = f / np.linalg.norm(f)
    r = np.cross(up_hint, f)
    r = r / np.linalg.norm(r)
    u = np.cross(f, r)
    return f, r, u


VIEWS = [
    ((0.72, -1.0, 0.55), (0.0, 0.0, 1.0)),
    ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
]


def render_panels(m, panel=520, ss=2):
    from PIL import Image, ImageDraw

    V, T = m["V"], m["T"]
    gap = 6
    W = panel * 3 + gap * 2
    canvas = Image.new("RGB", (W, panel), (255, 255, 255))
    light = None

    for vi, (fwd, up) in enumerate(VIEWS):
        f, r, u = _basis(fwd, up)
        px = V @ r
        py = V @ u
        pz = V @ f
        mnx, mxx = float(px.min()), float(px.max())
        mny, mxy = float(py.min()), float(py.max())
        ext = max(mxx - mnx, mxy - mny, 1e-9)
        size = panel * ss
        scale = size * (1 - 0.12) / ext
        cx, cy = (mnx + mxx) / 2, (mny + mxy) / 2
        sx = (px - cx) * scale + size / 2
        sy = size / 2 - (py - cy) * scale

        tri = V[T]
        nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        ln = np.linalg.norm(nrm, axis=1)
        ln[ln == 0] = 1.0
        nrm = nrm / ln[:, None]
        light = (f + np.array([0.25, 0.30, 0.45]))
        light = light / np.linalg.norm(light)
        lam = np.abs(nrm @ light)
        shade = 0.30 + 0.70 * lam

        depth = pz[T].mean(axis=1)
        order = np.argsort(depth)

        img = Image.new("RGB", (size, size), (250, 250, 250))
        dr = ImageDraw.Draw(img)
        base = np.array([176.0, 186.0, 196.0])
        pts = np.stack([sx, sy], axis=1)
        for i in order:
            t = T[i]
            col = tuple(int(min(255, c)) for c in base * shade[i])
            dr.polygon([tuple(pts[t[0]]), tuple(pts[t[1]]), tuple(pts[t[2]])], fill=col)
        img = img.resize((panel, panel), Image.LANCZOS)
        canvas.paste(img, (vi * (panel + gap), 0))
    return canvas


def write_png(path, m, panel=520):
    img = render_panels(m, panel)
    img.save(path)


def png_bytes(m, panel=320) -> bytes:
    img = render_panels(m, panel)
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def export(path, m, fmt, name="part"):
    fmt = fmt.strip().lower()
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    if fmt == "stl":
        write_stl(path, m)
    elif fmt == "obj":
        write_obj(path, m)
    elif fmt == "3mf":
        write_3mf(path, m, name)
    elif fmt == "png":
        write_png(path, m)
    else:
        raise FormaError("未知导出格式 %r" % fmt, code="E_ARG", hint="可用：stl / 3mf / obj / png")
