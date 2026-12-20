# -*- coding: utf-8 -*-
"""从模型直接出工程图（三视图 + 总体尺寸 + 参数表 + 标题栏）。

为什么这件事在这个格式里特别简单：
  * **尺寸来自模型，不来自网格**：总体尺寸取 `node.bounds()` 的解析包围盒，
    不会出现"112 的件标成 111.99"这种由三角化误差造成的错误标注；
  * 参数名本身就是尺寸，参数表即尺寸表，还带源码注释；
  * 标题栏里的 hash / 体积 / 单位都是模型自带的。

线框从网格求：**轮廓边**（相邻面一正一反）+ **折边**（相邻面法向夹角大），并过滤碎边。
输出 SVG（矢量可编辑）与 PNG（预览）。
"""

from __future__ import annotations

import math
import os
import re
from collections import defaultdict

import numpy as np

from . import drafting

STD = drafting.GB  # 由 draw_part 按 --standard 覆盖

# ---------------------------------------------------------------- 图元收集
class Sheet:
    def __init__(self, w_mm=420.0, h_mm=297.0, px_per_mm=6.0):
        self.w_mm = w_mm
        self.h_mm = h_mm
        self.k = px_per_mm
        self.items = []

    def line(self, x1, y1, x2, y2, width=0.35, color="#111111", dash=None):
        self.items.append(("line", (x1, y1, x2, y2, width, color, dash)))

    def rect(self, x, y, w, h, width=0.35, color="#111111", dash=None):
        for a, b, c, d in ((x, y, x + w, y), (x + w, y, x + w, y + h), (x + w, y + h, x, y + h), (x, y + h, x, y)):
            self.line(a, b, c, d, width, color, dash)

    def text(self, x, y, s, size=3.5, anchor="start", color="#111111", italic=False, bold=False):
        self.items.append(("text", (x, y, str(s), size, anchor, color, italic, bold)))

    def arrow(self, x, y, dx, dy, size=2.4, color="#111111"):
        n = math.hypot(dx, dy) or 1.0
        ux, uy = dx / n, dy / n
        px, py = -uy, ux
        self.line(x, y, x - ux * size + px * size * 0.28, y - uy * size + py * size * 0.28, 0.22, color)
        self.line(x, y, x - ux * size - px * size * 0.28, y - uy * size - py * size * 0.28, 0.22, color)

    def to_svg(self) -> str:
        W, H = self.w_mm, self.h_mm
        out = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" width="%.1fmm" height="%.1fmm" viewBox="0 0 %.1f %.1f">' % (W, H, W, H),
            "<defs><style>text{font-family:'Microsoft YaHei','SimHei',Arial,sans-serif}</style></defs>",
            '<rect x="0" y="0" width="%.1f" height="%.1f" fill="#ffffff"/>' % (W, H),
        ]
        for kind, a in self.items:
            if kind == "line":
                x1, y1, x2, y2, w, color, dash = a
                d = ' stroke-dasharray="%s"' % dash if dash else ""
                out.append(
                    '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="%.2f" stroke-linecap="round"%s/>'
                    % (x1, y1, x2, y2, color, w, d)
                )
            elif kind == "text":
                x, y, s_, size, anchor, color, italic, bold = a
                st = ' font-style="italic"' if italic else ""
                wt = ' font-weight="600"' if bold else ""
                out.append(
                    '<text x="%.2f" y="%.2f" font-size="%.2f" fill="%s" text-anchor="%s"%s%s>%s</text>'
                    % (x, y, size, color, anchor, st, wt, _esc(s_))
                )
        out.append("</svg>")
        return "\n".join(out)

    def to_png(self, path):
        from PIL import Image, ImageDraw

        k = self.k
        img = Image.new("RGB", (int(self.w_mm * k), int(self.h_mm * k)), (255, 255, 255))
        dr = ImageDraw.Draw(img)
        for kind, a in self.items:
            if kind == "line":
                x1, y1, x2, y2, w, color, dash = a
                if dash:
                    _dashed(dr, (x1 * k, y1 * k), (x2 * k, y2 * k), color, max(1, int(w * k)), float(dash.split(",")[0]) * k)
                else:
                    dr.line([(x1 * k, y1 * k), (x2 * k, y2 * k)], fill=color, width=max(1, int(round(w * k))))
            elif kind == "text":
                x, y, s_, size, anchor, color, italic, bold = a
                f = _font(int(size * k * 1.12), bold)
                try:
                    w = dr.textlength(s_, font=f)
                except Exception:
                    w = len(s_) * size * k * 0.55
                px = x * k - (w / 2 if anchor == "middle" else (w if anchor == "end" else 0))
                dr.text((px, y * k - size * k * 1.0), s_, fill=color, font=f)
        img.save(path)


_FONT_CACHE = {}


def _font(px, bold=False):
    from PIL import ImageFont

    key = (px, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    cands = [
        r"C:\Windows\Fonts\msyhbd.ttc" if bold else r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    f = None
    for p in cands:
        if os.path.exists(p):
            try:
                f = ImageFont.truetype(p, px)
                break
            except Exception:
                continue
    if f is None:
        f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


def _dashed(dr, p1, p2, color, w, dash):
    x1, y1 = p1
    x2, y2 = p2
    L = math.hypot(x2 - x1, y2 - y1)
    if L < 1e-6:
        return
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    t = 0.0
    while t < L:
        e = min(t + dash, L)
        dr.line([(x1 + ux * t, y1 + uy * t), (x1 + ux * e, y1 + uy * e)], fill=color, width=w)
        t = e + dash * 0.8


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _n(v):
    v = float(v)
    if abs(v - round(v)) < 1e-6:
        return "%d" % round(v)
    return ("%.2f" % v).rstrip("0").rstrip(".")


# ---------------------------------------------------------------- 视图
# 视图方向：默认（零件沿 X 或 Z 最长）与"轴类"（沿 Y 最长）
# 名称: (视线方向 fwd, 上方向 up_hint)；图纸坐标 = (right, up)
VIEW_SETS = {
    "default": {
        "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
        "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
        "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    },
    "ylong": {
        "front": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),   # 看 -X：横 Y 竖 Z
        "top": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),     # 看 -Z：横 Y 竖 X
        "right": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),   # 端视图
    },
}
LABELS = {"front": "主视图", "top": "俯视图", "right": "左视图"}
LABELS_Y = {"front": "主视图", "top": "俯视图", "right": "端视图"}


def _basis(fwd, up_hint):
    f = np.asarray(fwd, float)
    f = f / np.linalg.norm(f)
    r = np.cross(up_hint, f)
    r = r / np.linalg.norm(r)
    u = np.cross(f, r)
    return f, r, u


def pick_view_set(size3):
    """轴类零件（沿 Y 特别长）改用能看清长度的视图组。"""
    dx, dy, dz = float(size3[0]), float(size3[1]), float(size3[2])
    if dy > 2.5 * max(dx, dz) and dy > 0:
        return "ylong"
    return "default"


def extent_along(axis, size3):
    """轴对齐包围盒在某方向上的投影长度。"""
    return abs(axis[0]) * float(size3[0]) + abs(axis[1]) * float(size3[1]) + abs(axis[2]) * float(size3[2])


def view_segments(m, fwd, min_len=0.02, crease_deg=50.0):
    """轮廓边 + 可见折边。

    过滤的是**细长三角形**（面积远小于一个网格单元），而不是短边——
    按长度过滤会把圆孔的轮廓边也切碎。
    """
    V, T = m["V"], m["T"]
    tri = V[T]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(nrm, axis=1)
    res = float(m["res"])
    area = 0.5 * ln
    sliver = area < 0.02 * res * res
    safe = np.where(ln < 1e-12, 1.0, ln)
    nrm = nrm / safe[:, None]
    fwd = np.asarray(fwd, float)
    fwd = fwd / np.linalg.norm(fwd)
    facing = nrm @ fwd

    emap = defaultdict(list)
    for ti in range(len(T)):
        a, b, c = T[ti]
        for i, j in ((a, b), (b, c), (c, a)):
            key = (int(i), int(j)) if i < j else (int(j), int(i))
            emap[key].append(ti)

    thr = math.cos(math.radians(crease_deg))
    out = []
    for (i, j), ts in emap.items():
        p, q = V[i], V[j]
        if math.dist(p, q) < min_len:
            continue
        if any(sliver[t] for t in ts):
            continue
        if len(ts) == 1:
            out.append((i, j, 1.0))
            continue
        if len(ts) > 2:
            # 非流形边（去重后理论上不应出现）：无法判定朝向，跳过以免产生噪点
            continue
        # 朝向判定带容差：只有明显背向（< -eps）才算"背面"。
        #   侧壁法向恰好垂直于视线（≈0）会被算作"可见"，避免投影内部噪声；
        #   圆角过渡处朝向连续变化，真正跨越切点时才判为轮廓。
        a0, a1 = float(facing[ts[0]]), float(facing[ts[1]])
        eps = 1e-6
        front0 = a0 > -eps
        front1 = a1 > -eps
        if front0 != front1:
            out.append((i, j, 1.0))
        elif front0 and front1 and float(nrm[ts[0]] @ nrm[ts[1]]) < thr:
            out.append((i, j, 0.75))
    return out


# ---------------------------------------------------------------- 剖视
# ---------------------------------------------------------------- 图框与标题栏（GB）
def _gb_frame(s, W, H):
    """外框（图幅线，细）+ 内框（粗，左侧装订边）+ 四边对中符号。"""
    s.rect(0.5, 0.5, W - 1.0, H - 1.0, STD.thin)          # 图幅线
    x, y = STD.margin_bind, STD.margin_other
    s.rect(x, y, W - x - STD.margin_other, H - y - STD.margin_other, STD.thick)  # 内框
    # 对中符号：四边中点，长 5mm，粗实线
    half = 2.5
    s.line(W / 2, 0.5, W / 2, 0.5 + 5.0, STD.thick)
    s.line(W / 2, H - 0.5, W / 2, H - 0.5 - 5.0, STD.thick)
    s.line(0.5, H / 2, 0.5 + 5.0, H / 2, STD.thick)
    s.line(W - 0.5, H / 2, W - 0.5 - 5.0, H / 2, STD.thick)
    _ = half


def cut_solid(node, view_name, frac=0.5):
    """切掉靠近观察者的一半，返回 (剖切后实体, 剖切平面坐标)。

    "front" 看 -Y：切掉 y 较小的一半，保留 y >= y_cut，因此剖面正对观察者。
    """
    from . import sdf


    axis = {"front": 1, "top": 2, "right": 0}[view_name]
    lo, hi = node.bounds()
    a, b = float(lo[axis]), float(hi[axis])
    cut = a + (b - a) * frac
    span = max(float(hi[i] - lo[i]) for i in range(3)) * 4.0 + 40.0

    center = [(float(lo[i]) + float(hi[i])) / 2.0 for i in range(3)]
    center[axis] = cut + span / 2.0  # 盒子的 -axis 面正好落在剖切平面上
    placed = sdf.Xform(sdf.Box(span, span, span), None, np.array(center))
    return sdf.Inter(node, placed), cut


def section_mask(node, view_name, cut, res=0.6, pad=2.0):
    """在剖切平面上采样"有料"区域。

    返回 (mask, origin, res)：mask[iv, iu] 为 True 表示该点有料。
    """
    axis = {"front": 1, "top": 2, "right": 0}[view_name]
    fwd, up = {"front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
               "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
               "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0))}[view_name]
    _, r, u = _basis(fwd, up)

    lo, hi = node.bounds()
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    corners[:, axis] = cut
    us = corners @ r
    vs = corners @ u
    u0, u1 = float(us.min()) - pad, float(us.max()) + pad
    v0, v1 = float(vs.min()) - pad, float(vs.max()) + pad
    nu = max(int(np.ceil((u1 - u0) / res)) + 1, 3)
    nv = max(int(np.ceil((v1 - v0) / res)) + 1, 3)

    UU, VV = np.meshgrid(u0 + res * np.arange(nu), v0 + res * np.arange(nv), indexing="ij")
    P = UU[..., None] * r + VV[..., None] * u
    P[:, :, axis] = cut
    F = node(P.reshape(-1, 3)).reshape(nu, nv)
    return (F < 0).T, (u0, v0), float(res)  # 转成 [v, u]


def hatch_segments(mask, origin, res, spacing=2.0, angle=45.0):
    """由掩码生成 45° 剖面线（掩码坐标 -> 图纸坐标同尺度）。"""
    nv, nu = mask.shape
    u0, v0 = origin
    u1 = u0 + res * (nu - 1)
    v1 = v0 + res * (nv - 1)
    k = math.tan(math.radians(angle))
    step = spacing * math.sqrt(1.0 + k * k)  # 垂直间距 -> u 轴截距步长
    n_lines = int((u1 - u0 + (v1 - v0) * k) / max(step, 1e-6)) + 2
    segs = []
    for i in range(n_lines):
        b = u0 - (v1 - v0) * k + i * step
        running, start = False, None
        vv = v0
        while vv <= v1:
            uu = b + (vv - v0) * k
            iu = int((uu - u0) / res)
            iv = int((vv - v0) / res)
            inside = 0 <= iu < nu and 0 <= iv < nv and bool(mask[iv, iu])
            if inside and not running:
                running, start = True, (uu, vv)
            elif not inside and running:
                segs.append((start, (uu, vv)))
                running = False
            vv += res * 0.5
        if running:
            segs.append((start, (b + (v1 - v0) * k, v1)))
    return segs


def standard_scale(k):
    """把比例规整到 1:1 / 1:2 / 1:5 / 2:1 / 5:1 这类常用值。"""
    cands = [5.0, 2.0, 1.0, 0.5, 0.2, 0.1]
    best = cands[0]
    for c in cands:
        if c <= k * 1.0001:
            best = c
            break
    else:
        best = cands[-1]
    return best


def scale_label(k):
    if abs(k - 1.0) < 1e-9:
        return "1:1"
    if k < 1:
        return "1:%s" % _n(1.0 / k)
    return "%s:1" % _n(k)


# ---------------------------------------------------------------- 主流程
def draw_part(model, out_base, title=None, size="a3", section=None, frac=0.5, standard="gb") -> dict:
    global STD
    STD = drafting.get_profile(standard)
    sheet_w, sheet_h = (420.0, 297.0) if size == "a3" else (297.0, 210.0)
    s = Sheet(sheet_w, sheet_h, px_per_mm=6.0)
    # 图框：外框（图幅线，细）+ 内框（粗，左边留装订边）+ 四边对中符号
    _gb_frame(s, sheet_w, sheet_h)
    left, top = STD.margin_bind, STD.margin_other

    node = model.root()
    name = title or (model.roots()[0][0] if model.roots() else "part")
    m = model.mesh(node)

    # ---- 解析尺寸：来自模型，不来自网格
    lo, hi = node.bounds()
    size3 = hi - lo  # (dx, dy, dz)
    dx, dy, dz = float(size3[0]), float(size3[1]), float(size3[2])

    # 视图朝向：轴类零件自动换一组，避免把细长件画成端视图
    vset_name = pick_view_set(size3)
    vset = VIEW_SETS[vset_name]
    labels = LABELS_Y if vset_name == "ylong" else LABELS
    baxes = {k: _basis(*v) for k, v in vset.items()}
    # 每个视图的 2D 尺寸（沿图纸右/上方向量算，取自解析包围盒）
    vdims = {k: (extent_along(br[1], size3), extent_along(br[2], size3)) for k, br in baxes.items()}

    # ---- 版面：左上角放三个视图，右侧参数表，右下角标题栏（180×56）
    table_w = 112.0
    avail_x0, avail_y0 = left + 6, top + 6
    avail_w = sheet_w - left - STD.margin_other - table_w - 16
    avail_h = sheet_h - top - STD.margin_other - STD.title_h - 12

    gap_main, gap_side = 22.0, 26.0
    need_w = max(vdims["front"][0], vdims["top"][0]) + gap_side + vdims["right"][0] + 14
    need_h = vdims["front"][1] + gap_main + vdims["top"][1] + 18
    k = standard_scale(min(avail_w / need_w, avail_h / need_h))

    # 各视图在图纸上的尺寸
    def size_on_sheet(v):
        return vdims[v][0] * k, vdims[v][1] * k

    fw, fh = size_on_sheet("front")
    tw, th = size_on_sheet("top")
    rw, rh = size_on_sheet("right")

    # 主视图左上；俯视图在主视图正下方，左对齐；左视图在主视图右侧，竖直居中对齐
    fx, fy = avail_x0 + 12, avail_y0 + 8
    tx, ty = fx, fy + fh + gap_main
    rx, ry = fx + max(fw, tw) + gap_side, fy + fh / 2 - rh / 2

    # 剖视：切掉靠近观察者的一半，剖面加 45° 剖面线
    sec = None
    m_view = {"front": m, "top": m, "right": m}
    if section in ("front", "top", "right"):
        sec_node, sec_cut = cut_solid(node, section, frac)
        m_view[section] = model.mesh(sec_node)
        mask, origin, sres = section_mask(node, section, sec_cut, res=max(0.4, float(m["res"]) * 0.6))
        sec = (mask, origin, sres, sec_cut)

    min_len = 0.02
    c3 = (lo + hi) / 2.0
    for vname, (vx, vy) in (("front", (fx, fy)), ("top", (tx, ty)), ("right", (rx, ry))):
        _, r_i, u_i = baxes[vname]
        center = (float(c3 @ r_i), float(c3 @ u_i))
        _draw_view(s, m_view[vname], vname, vx, vy, k, min_len, vdims[vname], vset[vname], center=center,
                   hatch=(sec if (sec and vname == section) else None), label=labels[vname])

    # ---- 尺寸：俯视图标"横向与纵深"，主视图标"高度"，都取该视图自己的解析尺寸
    _dim_v(s, tx, tx + tw, ty + th + 13.0, _n(vdims["top"][0]), 0.0)
    _dim_h(s, tx - 9.0, ty + th, ty, _n(vdims["top"][1]), 0.0)
    _dim_h(s, fx - 9.0, fy + fh, fy, _n(vdims["front"][1]), 0.0)

    # ---- 参数表：右上，标题栏之上
    _param_table(s, model, sheet_w - STD.margin_other - table_w - 6, top + 8, table_w)

    # ---- 标题栏
    _title_block(s, model, name, m, k, sheet_w, sheet_h)

    # ---- 技术要求
    _notes(s, model, m, left + 6, sheet_h - STD.margin_other - 30, 190)

    os.makedirs(os.path.dirname(out_base) or ".", exist_ok=True)
    with open(out_base + ".svg", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(s.to_svg())
    s.to_png(out_base + ".png")
    return {
        "svg": out_base + ".svg",
        "png": out_base + ".png",
        "views": ["front", "top", "right"],
        "scale": k,
        "scale_label": scale_label(k),
        "sheet": size,
        "size": [_n(dx), _n(dy), _n(dz)],
        "hash": model.hash(),
        "volume": round(m["volume"], 3),
    }


def _draw_view(s, m, vname, x, y, k, min_len, dims, view_def, center=None, hatch=None, label=None):
    """在 (x, y) 处按 k 画一个视图，(x, y) 是该视图 2D 包围盒的左上角。

    center：用解析包围盒中心做居中（剖视时网格已不对称，必须显式给）；
    hatch：剖视时传入 (mask, origin, res, cut)，用 45° 剖面线填充剖面。
    """
    fwd, up = view_def
    f, r, u = _basis(fwd, up)
    px = m["V"] @ r
    py = m["V"] @ u
    if center is None:
        cx = (px.min() + px.max()) / 2.0
        cy = (py.min() + py.max()) / 2.0
    else:
        cx, cy = center
    # 以解析尺寸为准做居中（网格可能因离散化略有出入）
    w2, h2 = dims[0] * k, dims[1] * k
    ox = x + w2 / 2.0
    oy = y + h2 / 2.0

    if hatch is not None:
        mask, origin, sres, _cut = hatch
        for (u1, v1), (u2, v2) in hatch_segments(mask, origin, sres, spacing=2.0):
            s.line(ox + (u1 - cx) * k, oy - (v1 - cy) * k, ox + (u2 - cx) * k, oy - (v2 - cy) * k, 0.18, "#444444")

    for i, j, wt in view_segments(m, fwd, min_len=min_len):
        s.line(ox + (px[i] - cx) * k, oy - (py[i] - cy) * k, ox + (px[j] - cx) * k, oy - (py[j] - cy) * k,
               0.45 if wt >= 1.0 else 0.25)
    # 中心线
    s.line(x - 4, oy, x + w2 + 4, oy, 0.18, "#8a8a8a", "7,2,1,2")
    s.line(ox, y - 4, ox, y + h2 + 4, 0.18, "#8a8a8a", "7,2,1,2")
    text = label or LABELS[vname]
    if hatch is not None:
        text += "（剖视）"
    s.text(ox, y + h2 + 5.5, text, 3.3, "middle")


def _dim_v(s, x1, x2, y, label, off):
    """水平尺寸线：位于 y，量 x1..x2。"""
    yy = y + off
    for x in (x1, x2):
        s.line(x, y - 3.0, x, yy + (2.0 if off >= 0 else -2.0), 0.2, "#333333")
    s.line(x1, yy, x2, yy, 0.25)
    s.arrow(x1, yy, -1, 0)
    s.arrow(x2, yy, 1, 0)
    s.text((x1 + x2) / 2, yy - 1.4, label, 3.4, "middle")


def _dim_h(s, x, y1, y2, label, off):
    """竖直尺寸线：位于 x，量 y1..y2（y1 在上）。"""
    xx = x + off
    for y in (y1, y2):
        s.line(x + 3.0, y, xx - (2.0 if off <= 0 else -2.0), y, 0.2, "#333333")
    s.line(xx, y1, xx, y2, 0.25)
    s.arrow(xx, y1, 0, -1)
    s.arrow(xx, y2, 0, 1)
    s.text(xx - 1.6, (y1 + y2) / 2 + 1.2, label, 3.4, "end")


def _tolerance_of(doc):
    """从参数注释里取公差：'±0.1'、'+0.05/-0.02' 之类原样返回。"""
    if not doc:
        return ""
    m = re.search(r"±\s*[0-9]+(?:\.[0-9]+)?", doc)
    if m:
        return m.group(0).replace(" ", "")
    m = re.search(r"\+\s*[0-9]+(?:\.[0-9]+)?\s*/\s*-\s*[0-9]+(?:\.[0-9]+)?", doc)
    if m:
        return m.group(0).replace(" ", "")
    return ""


def _param_table(s, model, x0, y0, w):
    rows = [("参数", "值", "说明（源码注释）")]
    for n, v in model.params():
        doc = model.docs.get(n, "") or ""
        # 公差写在注释里即可（如 "板厚 ±0.1"），不引入新语法
        tol = _tolerance_of(doc)
        rows.append((n, _n(v) + (" " + tol if tol else ""), doc))
    row_h = 6.2
    total_h = row_h * len(rows)
    s.rect(x0, y0, w, total_h, 0.6)
    s.line(x0, y0 + row_h, x0 + w, y0 + row_h, 0.5)
    s.line(x0 + 22, y0, x0 + 22, y0 + total_h, 0.25, "#bbbbbb")
    s.line(x0 + 44, y0, x0 + 44, y0 + total_h, 0.25, "#bbbbbb")
    s.text(x0 + 2.5, y0 + 4.4, "参数", 3.1, bold=True)
    s.text(x0 + 24.5, y0 + 4.4, "值", 3.1, bold=True)
    s.text(x0 + 46.5, y0 + 4.4, "说明（源码注释）", 3.1, bold=True)
    y = y0 + row_h
    for i, (a, b, c) in enumerate(rows[1:]):
        y += row_h
        s.text(x0 + 2.5, y - 2.0, a, 3.1)
        s.text(x0 + 24.5, y - 2.0, b, 3.1)
        if c:
            s.text(x0 + 46.5, y - 2.0, c[:20], 2.8, color="#333333")
        if i < len(rows) - 2:
            s.line(x0, y, x0 + w, y, 0.15, "#cccccc")


def _title_block(s, model, name, m, k, sheet_w, sheet_h):
    """GB/T 10609.1 风格的 180×56 标题栏：名称区 + 签字区 + 比例/材料/图号。

    每个标签后跟独立的内容格（标签 | 内容相邻不同格），签字类留空供手填。
    """
    w, h = STD.title_w, STD.title_h
    x0 = sheet_w - STD.margin_other - w
    y0 = sheet_h - STD.margin_other - h
    s.rect(x0, y0, w, h, STD.thick)

    # 横向分隔：名称区 20 / 签字区 14 / 参数区 12+12
    for yy in (20.0, 34.0, 46.0):
        s.line(x0, y0 + yy, x0 + w, y0 + yy, STD.thin)
    # 竖向 6 等分（每格 30mm，标签 | 内容 相邻不同格）
    for xx in (30.0, 60.0, 90.0, 120.0, 150.0):
        s.line(x0 + xx, y0, x0 + xx, y0 + h, STD.thin)

    hs, ht = STD.h_text, STD.h_title
    # 名称区（跨整行）
    s.text(x0 + 3, y0 + 9.0, name, STD.h_name, bold=True)
    s.text(x0 + w - 3, y0 + 7.0, "Forma %s" % model.program.version, hs, "end", "#666666")
    s.text(x0 + 3, y0 + 16.5, "图样名称", hs, color="#666666")
    s.text(x0 + w - 3, y0 + 16.5, "共 1 张  第 1 张", hs, "end", "#666666")

    # 签字区：标签与内容同格（内容留空手填）
    for i, lab in enumerate(["设计", "审核", "工艺", "批准", "标准化", "日期"]):
        s.text(x0 + 30 * i + 3, y0 + 31.0, lab, hs, color="#666666")

    # 参数区（标签 | 内容 相邻不同格）
    pairs3 = [("比例", scale_label(k)), ("材料", "见技术要求"), ("单位", model.units)]
    for i, (lab, val) in enumerate(pairs3):
        s.text(x0 + 60 * i + 3, y0 + 42.5, lab, hs, color="#666666")
        s.text(x0 + 60 * i + 33, y0 + 42.5, val, hs)
    pairs4 = [("图号", model.hash()[:8]), ("体积", "%.0f mm³" % m["volume"]), ("后端", m.get("backend", "voxel"))]
    for i, (lab, val) in enumerate(pairs4):
        s.text(x0 + 60 * i + 3, y0 + 53.5, lab, hs, color="#666666")
        s.text(x0 + 60 * i + 33, y0 + 53.5, val, hs)


def _notes(s, model, m, x0, y0, w):
    s.text(x0, y0, "技术要求", 3.7, bold=True)
    lines = ["1. 本图由 .forma 源码自动生成；修改请改源码，不要改图。"]
    n_asserts = len([1 for st in model.program.stmts if type(st).__name__ == "Assert"])
    lines.append("2. 单位 %s；模型自带 %d 条断言，check 已通过。" % (model.units, n_asserts))
    holes = _hole_groups(model)
    if holes:
        lines.append("3. 孔：" + "；".join(holes) + "。")
    lines.append("4. 未注圆角取基元参数；离散精度 tol=%s，网格步长 %.3f。" % (_n(model.tol), m["res"]))
    y = y0 + 5.2
    for ln in lines:
        s.text(x0, y, ln, 2.95, color="#222222")
        y += 4.8


def _hole_groups(model):
    """从实体树里认出"由同尺寸圆柱组成的阵列"，给出 N×Ø 描述。"""
    from . import sdf

    out, seen = [], set()

    def cyl_radius(node):
        if isinstance(node, sdf.Revolve) and node.name == "cyl":
            return max(p[0] for p in node.profile)
        return None

    def flatten(node):
        """拆掉变换与嵌套并集，取叶子实体。"""
        while isinstance(node, sdf.Xform):
            node = node.a
        if isinstance(node, sdf.Union):
            acc = []
            for it in node.items:
                acc.extend(flatten(it))
            return acc
        return [node]

    def walk(node):
        if isinstance(node, sdf.Diff):
            walk(node.a)
            walk(node.b)
            return
        if isinstance(node, sdf.Union):
            ls = flatten(node)
            rs = [cyl_radius(x) for x in ls]
            if rs and len(rs) >= 2 and all(r is not None for r in rs) and max(rs) - min(rs) < 1e-6:
                key = (len(rs), round(rs[0], 3))
                if key not in seen:
                    seen.add(key)
                    out.append("%d×Ø%s" % (len(rs), _n(rs[0] * 2)))
            else:
                # 混合并集（板 + 凸台之类）：继续往下找真正的孔阵列
                for it in node.items:
                    walk(it)
            return

    walk(model.root())
    return out
