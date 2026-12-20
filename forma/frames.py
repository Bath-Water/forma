# -*- coding: utf-8 -*-
"""装配约束：用"回转轴"作为几何谓词，而不是面/边选择。

为什么是轴：
  * 轴承、轴、座孔这类配合，本质是两段回转面同轴；
  * 回转轴可以从**构造**推出来（revolve 的局部 Z 轴经变换传下去），
    不需要拓扑编号，也不会因为改一处参数就失效——正好符合 P3（不做拓扑选择）。

约束形式刻意做得极简：
    mate(a, b[, offset=0][, flip=false])   把 a 的回转轴对到 b 的回转轴上
"""

from __future__ import annotations

import numpy as np

from . import sdf
from .errors import FormaError

TOL = 1e-6


# ---------------------------------------------------------------- 轴提取
def _from_xform(node, p, d):
    """把子节点的轴从局部坐标变换到世界坐标。"""
    s = node.s
    R = node.R
    t = node.t
    # Xform: local = ((p - t) @ R) / s  =>  p = (local * s) @ R^-1 + t
    Ri = R.T
    pw = (np.asarray(p, float) * s) @ Ri + t
    dw = (np.asarray(d, float) * s) @ Ri
    n = np.linalg.norm(dw)
    return (pw, dw / n) if n > TOL else None


def axis_of(node):
    """返回 (point, dir) 世界坐标下的回转轴；推不出则 None。"""
    if isinstance(node, sdf.Revolve):
        return np.zeros(3), np.array([0.0, 0.0, 1.0])

    if isinstance(node, sdf.Xform):
        inner = axis_of(node.a)
        if inner is None:
            return None
        return _from_xform(node, inner[0], inner[1])

    if isinstance(node, (sdf.Offset, sdf.Shell)):
        return axis_of(node.a)

    if isinstance(node, sdf.Diff):
        return axis_of(node.a) or axis_of(node.b)

    if isinstance(node, sdf.Inter):
        return axis_of(node.a) or axis_of(node.b)

    if isinstance(node, sdf.Union):
        axes = [axis_of(it) for it in node.items]
        axes = [a for a in axes if a is not None]
        if not axes:
            return None
        base = axes[0]
        for p, d in axes[1:]:
            if not _same_line(base[0], base[1], p, d):
                return None
        return base

    return None


def _same_line(p1, d1, p2, d2, tol=1e-4):
    if abs(abs(float(np.dot(d1, d2))) - 1.0) > 1e-5:
        return False
    v = np.asarray(p2, float) - np.asarray(p1, float)
    off = np.linalg.norm(np.cross(v, d1))
    return off < tol


def canonical_dir(d):
    """方向的规范表示：主分量取正。让"同一条轴"总得到同一个方向。"""
    d = np.asarray(d, float)
    d = d / np.linalg.norm(d)
    k = int(np.argmax(np.abs(d)))
    return -d if d[k] < 0 else d


# ---------------------------------------------------------------- 对齐
def rotation_between(u, v):
    """返回把方向 u 转到 v 的最小旋转矩阵（列向量约定）。"""
    u = np.asarray(u, float)
    v = np.asarray(v, float)
    u = u / np.linalg.norm(u)
    v = v / np.linalg.norm(v)
    c = float(np.dot(u, v))
    if c > 1 - 1e-12:
        return np.eye(3)
    if c < -1 + 1e-12:
        # 反向：绕任意垂直轴转 180°
        tmp = np.array([1.0, 0.0, 0.0])
        if abs(float(np.dot(tmp, u))) > 0.9:
            tmp = np.array([0.0, 1.0, 0.0])
        axis = np.cross(u, tmp)
        axis = axis / np.linalg.norm(axis)
        return 2.0 * np.outer(axis, axis) - np.eye(3)
    k = np.cross(u, v)
    s = np.linalg.norm(k)
    k = k / s
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    th = np.arccos(max(-1.0, min(1.0, c)))
    return np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * (K @ K)


def mate_coaxial(a, b, offset=0.0, flip=False, line=0):
    """把实体 a 的回转轴对到实体 b 的回转轴上，返回变换后的 a。"""
    ax_a = axis_of(a)
    ax_b = axis_of(b)
    if ax_a is None:
        raise FormaError(
            "mate 需要 a 有回转轴（由 revolve/cyl/cone/sphere/torus 构成）", line, code="E_MATE",
            hint="平板、棱柱没有回转轴；改用显式 .rot()/.move() 定位",
        )
    if ax_b is None:
        raise FormaError(
            "mate 需要 b 有回转轴", line, code="E_MATE", hint="通常 b 是带座孔的零件"
        )
    pa, da = ax_a
    pb = np.asarray(ax_b[0], float)
    # 统一用规范方向，offset 的正负才有确定含义（沿规范轴向为正）
    da = canonical_dir(da)
    db = canonical_dir(ax_b[1])
    if flip:
        db = -db

    R = rotation_between(da, db)
    # 先绕世界原点旋转，再把轴线平移到 b 的轴线上
    pa2 = R.T @ pa
    t_on_b = pb + db * float(np.dot(pa2 - pb, db))
    shift = (t_on_b - pa2) + db * float(offset)

    from . import sdf as _sdf

    rotated = _sdf.Xform(a, R, None)
    return _sdf.Xform(rotated, None, shift)


def axis_info(node, line=0):
    """供断言/调试：返回**规范化**的 [px,py,pz, dx,dy,dz]。

    同一条直线的"代表点"有无穷多个、方向也有正负两种，直接比数值会误判。
    这里统一成：
      * 代表点 = 直线上离原点最近的点；
      * 方向 = 主分量取正。
    这样两条共线的轴必然得到同一组数值。
    """
    ax = axis_of(node)
    if ax is None:
        raise FormaError("该实体没有回转轴", line, code="E_MATE", hint="axis() 只对回转体有效")
    p, d = ax
    d = canonical_dir(d)
    p = np.asarray(p, float)
    p = p - d * float(np.dot(p, d))
    p[np.abs(p) < 1e-9] = 0.0
    d[np.abs(d) < 1e-12] = 0.0
    return [float(x) for x in p] + [float(x) for x in d]
