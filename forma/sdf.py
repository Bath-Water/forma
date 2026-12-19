# -*- coding: utf-8 -*-
"""SDF（有符号距离场）几何内核。

选 SDF-CSG 作为参考内核的原因是它"结构性诚实"：
  * 布尔运算就是对场的 min/max，语义与语法一一对应；
  * 不需要拓扑命名（B-rep 里最容易失效、AI 最难写对的东西）；
  * 求值是纯函数，天然可复现、可哈希。
代价是曲面精度受采样分辨率限制——这一点在 SPEC 中显式声明为 v0.1 的取舍。
"""

from __future__ import annotations

import numpy as np

from .errors import FormaError


def as_vec(x, n=3, what="参数"):
    a = np.asarray(x, dtype=np.float64).ravel()
    if a.size != n:
        raise FormaError("%s 需要 %d 个分量，收到 %d 个" % (what, n, a.size), code="E_TYPE")
    return a


def _fmt(x):
    return ("%.6g" % float(x))


# ---------------------------------------------------------------- 基类
class Node:
    kind = "node"

    def __call__(self, P: np.ndarray) -> np.ndarray:  # pragma: no cover - 抽象
        raise NotImplementedError

    def bounds(self):  # pragma: no cover - 抽象
        raise NotImplementedError

    def sig(self) -> str:  # pragma: no cover - 抽象
        raise NotImplementedError

    # 供 outline / 调试用的结构描述
    def shape(self) -> dict:
        return {"op": self.kind}

    def summary(self) -> str:
        """压成一行的结构描述（给模型读的摘要）。"""
        return _summ(self.shape(), 0)

    def eval1(self, x: float, y: float, z: float) -> float:
        """标量单点求值：给逐点回调的内核（如 Manifold level_set）用。

        语义必须与向量化 __call__ 一致，只是避开了每次调用的 numpy 开销。
        """
        return _scalar_eval(self, x, y, z)

    def __repr__(self):
        return "<%s %s>" % (type(self).__name__, self.sig()[:40])


def _g(x):
    s = ("%.4f" % float(x)).rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def _summ(s: dict, depth: int) -> str:
    op = s.get("op")
    if op == "box":
        r = "" if not s.get("r") else ",r=%s" % _g(s["r"])
        return "box(%sx%sx%s%s)" % (_g(s["w"]), _g(s["d"]), _g(s["h"]), r)
    if op == "prism":
        r = "" if not s.get("r") else ",r=%s" % _g(s["r"])
        return "prism(%dpt,h=%s%s)" % (s["points"], _g(s["h"]), r)
    if op in ("cyl", "cone", "sphere", "torus", "revolve"):
        return "%s(%dpt)" % (op, s["points"])
    if op == "offset":
        return "(offset %s %s)" % (_g(s["d"]), _summ(s["children"][0], depth + 1))
    if op == "shell":
        return "(shell %s %s)" % (_g(s["t"]), _summ(s["children"][0], depth + 1))
    if op == "xform":
        return _summ(s["children"][0], depth)
    if op in ("+", "-", "&"):
        if depth > 2:
            return "…"
        parts = [_summ(c, depth + 1) for c in s["children"]]
        return "(" + (" %s " % op).join(parts) + ")"
    return op or "?"


class Union(Node):
    kind = "union"

    def __init__(self, items):
        self.items = list(items)

    def __call__(self, P):
        d = self.items[0](P)
        for it in self.items[1:]:
            d = np.minimum(d, it(P))
        return d

    def bounds(self):
        lo = np.full(3, np.inf)
        hi = np.full(3, -np.inf)
        for it in self.items:
            a, b = it.bounds()
            lo = np.minimum(lo, a)
            hi = np.maximum(hi, b)
        return lo, hi

    def sig(self):
        return "U(" + ",".join(i.sig() for i in self.items) + ")"

    def shape(self):
        return {"op": "+", "children": [i.shape() for i in self.items]}


class Diff(Node):
    kind = "diff"

    def __init__(self, a, b):
        self.a, self.b = a, b

    def __call__(self, P):
        return np.maximum(self.a(P), -self.b(P))

    def bounds(self):
        return self.a.bounds()

    def sig(self):
        return "D(%s,%s)" % (self.a.sig(), self.b.sig())

    def shape(self):
        return {"op": "-", "children": [self.a.shape(), self.b.shape()]}


class Inter(Node):
    kind = "inter"

    def __init__(self, a, b):
        self.a, self.b = a, b

    def __call__(self, P):
        return np.maximum(self.a(P), self.b(P))

    def bounds(self):
        (alo, ahi), (blo, bhi) = self.a.bounds(), self.b.bounds()
        return np.maximum(alo, blo), np.minimum(ahi, bhi)

    def sig(self):
        return "I(%s,%s)" % (self.a.sig(), self.b.sig())

    def shape(self):
        return {"op": "&", "children": [self.a.shape(), self.b.shape()]}


class Offset(Node):
    kind = "offset"

    def __init__(self, a, d):
        self.a, self.d = a, float(d)

    def __call__(self, P):
        return self.a(P) - self.d

    def bounds(self):
        lo, hi = self.a.bounds()
        return lo - self.d, hi + self.d

    def sig(self):
        return "O(%s,%.6g)" % (self.a.sig(), self.d)

    def shape(self):
        return {"op": "offset", "d": self.d, "children": [self.a.shape()]}


class Shell(Node):
    kind = "shell"

    def __init__(self, a, t):
        self.a, self.t = a, float(t)

    def __call__(self, P):
        d = self.a(P)
        return np.maximum(d, -d - self.t)

    def bounds(self):
        return self.a.bounds()

    def sig(self):
        return "S(%s,%.6g)" % (self.a.sig(), self.t)

    def shape(self):
        return {"op": "shell", "t": self.t, "children": [self.a.shape()]}


class Xform(Node):
    """刚体（可选均匀缩放）变换：把世界坐标拉回局部坐标求值。"""

    kind = "xform"

    def __init__(self, a, R=None, t=None, s=1.0):
        self.a = a
        self.R = np.eye(3) if R is None else np.asarray(R, dtype=np.float64)
        self.t = np.zeros(3) if t is None else np.asarray(t, dtype=np.float64)
        self.s = float(s)

    def __call__(self, P):
        Q = (P - self.t) @ self.R
        if self.s != 1.0:
            Q = Q / self.s
        d = self.a(Q)
        return d * self.s if self.s != 1.0 else d

    def bounds(self):
        lo, hi = self.a.bounds()
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        if self.s != 1.0:
            corners = corners * self.s
        w = corners @ self.R.T + self.t
        return w.min(axis=0), w.max(axis=0)

    def sig(self):
        return "X(%s|%s|%s|%.6g)" % (
            self.a.sig(),
            ",".join(_fmt(v) for v in self.R.ravel()),
            ",".join(_fmt(v) for v in self.t),
            self.s,
        )

    def shape(self):
        return {"op": "xform", "children": [self.a.shape()]}


# ---------------------------------------------------------------- 基本体
class Box(Node):
    """圆角长方体（精确 SDF），尺寸为全长，中心在原点。"""

    kind = "box"

    def __init__(self, w, d, h, r=0.0):
        self.w, self.d, self.h, self.r = float(w), float(d), float(h), float(r)
        if min(self.w, self.d, self.h) <= 0:
            raise FormaError("box 的宽/深/高必须为正", code="E_GEOM")
        if self.r < 0 or 2 * self.r > min(self.w, self.d, self.h):
            raise FormaError(
                "box 的圆角 r=%.3g 超出尺寸范围（需 0 ≤ 2r ≤ 最短边 %.3g）" % (self.r, min(self.w, self.d, self.h)),
                hint="减小 r，或改用 prism 描述轮廓",
                code="E_GEOM",
            )

    def __call__(self, P):
        h = np.array([self.w, self.d, self.h]) / 2.0 - self.r
        q = np.abs(P) - h
        out = np.linalg.norm(np.maximum(q, 0.0), axis=1) + np.minimum(np.max(q, axis=1), 0.0)
        return out - self.r if self.r else out

    def bounds(self):
        b = np.array([self.w, self.d, self.h]) / 2.0
        return -b, b

    def sig(self):
        return "B(%s,%s,%s,%s)" % (_fmt(self.w), _fmt(self.d), _fmt(self.h), _fmt(self.r))

    def shape(self):
        return {"op": "box", "w": self.w, "d": self.d, "h": self.h, "r": self.r}


class Prism(Node):
    """轮廓沿 Z 拉伸。轮廓为 XY 平面闭合多边形，中心高度在原点。"""

    kind = "prism"

    def __init__(self, pts, h, r=0.0):
        p = np.asarray(pts, dtype=np.float64)
        if p.ndim != 2 or p.shape[1] != 2:
            raise FormaError("prism 的轮廓必须是 [[x,y], ...] 二维点列", code="E_TYPE")
        if p.shape[0] < 3:
            raise FormaError("prism 轮廓至少需要 3 个点", code="E_GEOM")
        # 统一成逆时针
        area = 0.5 * np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])
        if abs(area) < 1e-12:
            raise FormaError("prism 轮廓面积为 0", code="E_GEOM")
        if area < 0:
            p = p[::-1]
        self.pts = p
        self.h = float(h)
        self.r = float(r)
        self.inner = None
        if self.r > 0:
            self.inner = _inset_convex(p, self.r)

    def _poly(self, xy):
        d = poly_sdf(xy, self.pts)
        if self.inner is not None:
            d = poly_sdf(xy, self.inner) - self.r
        return d

    def __call__(self, P):
        d2 = self._poly(P[:, :2])
        dz = np.abs(P[:, 2]) - self.h / 2.0
        return np.maximum(d2, dz)

    def bounds(self):
        lo = np.array([self.pts[:, 0].min(), self.pts[:, 1].min(), -self.h / 2])
        hi = np.array([self.pts[:, 0].max(), self.pts[:, 1].max(), self.h / 2])
        return lo, hi

    def sig(self):
        return "P(%s,%s,%s)" % (";".join("%s,%s" % (_fmt(a), _fmt(b)) for a, b in self.pts), _fmt(self.h), _fmt(self.r))

    def shape(self):
        return {"op": "prism", "points": len(self.pts), "h": self.h, "r": self.r}


class Revolve(Node):
    """母线绕 Z 轴旋转。(rho, z) 剖面多边形，rho ≥ 0。"""

    kind = "revolve"

    def __init__(self, profile, r=0.0, name="revolve"):
        p = np.asarray(profile, dtype=np.float64)
        if p.ndim != 2 or p.shape[1] != 2 or p.shape[0] < 3:
            raise FormaError("revolve 的母线必须是 [[rho,z], ...] 且至少 3 点", code="E_TYPE")
        if (p[:, 0] < 0).any():
            raise FormaError("revolve 母线的 rho 不能为负", code="E_GEOM")
        area = 0.5 * np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])
        if area < 0:
            p = p[::-1]
        self.profile = p
        self.r = float(r)
        self.name = name
        self.inner = _inset_convex(p, self.r) if self.r > 0 else None

    def __call__(self, P):
        # 轴线上的点对 2D 绕数判定是退化的，给一个极小偏移消除歧义
        rho = np.maximum(np.hypot(P[:, 0], P[:, 1]), 1e-9)
        Q = np.stack([rho, P[:, 2]], axis=1)
        d = poly_sdf(Q, self.inner) - self.r if self.inner is not None else poly_sdf(Q, self.profile)
        return d

    def bounds(self):
        rmax = self.profile[:, 0].max()
        return np.array([-rmax, -rmax, self.profile[:, 1].min()]), np.array([rmax, rmax, self.profile[:, 1].max()])

    def sig(self):
        return "R(%s,%s,%s)" % (
            ";".join("%s,%s" % (_fmt(a), _fmt(b)) for a, b in self.profile),
            _fmt(self.r),
            self.name,
        )

    def shape(self):
        return {"op": self.name, "points": len(self.profile), "r": self.r}


# ---------------------------------------------------------------- 2D 工具
def poly_sdf(p: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """闭合多边形的有符号距离（内部为负），向量化实现。"""
    n = len(pts)
    d2 = np.full(p.shape[0], np.inf)
    inside = np.zeros(p.shape[0], dtype=bool)
    for i in range(n):
        a = pts[i]
        b = pts[(i + 1) % n]
        e = b - a
        w = p - a
        ee = float(e @ e)
        t = np.clip((w @ e) / ee, 0.0, 1.0) if ee > 0 else np.zeros(p.shape[0])
        q = w - e[None, :] * t[:, None]
        # 母线里落在回转轴（rho=0）上的边不是真实表面，不能参与距离
        if not (a[0] == 0.0 and b[0] == 0.0):
            d2 = np.minimum(d2, np.einsum("ij,ij->i", q, q))
        c1 = p[:, 1] >= a[1]
        c2 = p[:, 1] < b[1]
        c3 = e[0] * w[:, 1] > e[1] * w[:, 0]
        flip = (c1 & c2 & c3) | (~c1 & ~c2 & ~c3)
        inside ^= flip
    return np.sqrt(d2) * np.where(inside, -1.0, 1.0)


def _is_convex(pts: np.ndarray) -> bool:
    n = len(pts)
    sign = 0.0
    for i in range(n):
        a, b, c = pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        cr = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if abs(cr) < 1e-12:
            continue
        if sign == 0:
            sign = cr
        elif cr * sign < 0:
            return False
    return True


def _inset_convex(pts: np.ndarray, r: float) -> np.ndarray:
    """凸多边形向内偏移 r；圆角 = 内偏多边形 ⊕ 圆盘。凹多边形明确报错。"""
    if not _is_convex(pts):
        raise FormaError(
            "r>0 的圆角仅支持凸轮廓（该轮廓为凹多边形）",
            hint="把轮廓拆成多个凸块后用 + 合并，或设 r=0",
            code="E_GEOM",
        )
    n = len(pts)
    lines = []
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        e = b - a
        ln = np.hypot(*e)
        if ln < 1e-12:
            raise FormaError("轮廓存在重合点", code="E_GEOM")
        nrm = np.array([e[1], -e[0]]) / ln  # CCW 的外法线
        lines.append((a - nrm * r, e / ln))
    out = []
    for i in range(n):
        (p1, d1) = lines[(i - 1) % n]
        (p2, d2) = lines[i]
        den = d1[0] * d2[1] - d1[1] * d2[0]
        if abs(den) < 1e-12:
            out.append(p2)
            continue
        t = ((p2[0] - p1[0]) * d2[1] - (p2[1] - p1[1]) * d2[0]) / den
        out.append(p1 + d1 * t)
    return np.array(out)


# ---------------------------------------------------------------- 标量快路径
def _poly_sdf1(px: float, py: float, pts) -> float:
    """poly_sdf 的标量版，语义完全一致。"""
    n = len(pts)
    d2 = float("inf")
    inside = False
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        ax, ay = float(a[0]), float(a[1])
        bx, by = float(b[0]), float(b[1])
        ex, ey = bx - ax, by - ay
        wx, wy = px - ax, py - ay
        ee = ex * ex + ey * ey
        t = (wx * ex + wy * ey) / ee if ee > 0 else 0.0
        if t < 0.0:
            t = 0.0
        elif t > 1.0:
            t = 1.0
        qx, qy = wx - ex * t, wy - ey * t
        if not (ax == 0.0 and bx == 0.0):
            v = qx * qx + qy * qy
            if v < d2:
                d2 = v
        c1 = py >= ay
        c2 = py < by
        c3 = ex * wy > ey * wx
        if (c1 and c2 and c3) or ((not c1) and (not c2) and (not c3)):
            inside = not inside
    d = d2**0.5 if d2 != float("inf") else float("inf")
    return -d if inside else d


def _scalar_eval(node, x, y, z) -> float:
    if isinstance(node, Box):
        hx = node.w / 2.0 - node.r
        hy = node.d / 2.0 - node.r
        hz = node.h / 2.0 - node.r
        qx = abs(x) - hx
        qy = abs(y) - hy
        qz = abs(z) - hz
        ox = qx if qx > 0 else 0.0
        oy = qy if qy > 0 else 0.0
        oz = qz if qz > 0 else 0.0
        out = (ox * ox + oy * oy + oz * oz) ** 0.5
        m = qx if qx > qy else qy
        if qz > m:
            m = qz
        return out + (m if m < 0 else 0.0) - node.r

    if isinstance(node, Prism):
        pts = node.inner if node.inner is not None else node.pts
        d2 = _poly_sdf1(x, y, pts) - (node.r if node.inner is not None else 0.0)
        dz = abs(z) - node.h / 2.0
        return d2 if d2 > dz else dz

    if isinstance(node, Revolve):
        rho = (x * x + y * y) ** 0.5
        if rho < 1e-9:
            rho = 1e-9
        pts = node.inner if node.inner is not None else node.profile
        d = _poly_sdf1(rho, z, pts)
        return d - node.r if node.inner is not None else d

    if isinstance(node, Union):
        d = float("inf")
        for it in node.items:
            v = _scalar_eval(it, x, y, z)
            if v < d:
                d = v
        return d

    if isinstance(node, Diff):
        return max(_scalar_eval(node.a, x, y, z), -_scalar_eval(node.b, x, y, z))

    if isinstance(node, Inter):
        return max(_scalar_eval(node.a, x, y, z), _scalar_eval(node.b, x, y, z))

    if isinstance(node, Offset):
        return _scalar_eval(node.a, x, y, z) - node.d

    if isinstance(node, Shell):
        d = _scalar_eval(node.a, x, y, z)
        return max(d, -d - node.t)

    if isinstance(node, Xform):
        m = getattr(node, "_rf", None)
        if m is None:
            flat = node.R.ravel()
            m = (float(flat[0]), float(flat[1]), float(flat[2]),
                 float(flat[3]), float(flat[4]), float(flat[5]),
                 float(flat[6]), float(flat[7]), float(flat[8]))
            t = (float(node.t[0]), float(node.t[1]), float(node.t[2]))
            node._rf = m
            node._tf = t
        t = node._tf
        px, py, pz = x - t[0], y - t[1], z - t[2]
        qx = px * m[0] + py * m[3] + pz * m[6]
        qy = px * m[1] + py * m[4] + pz * m[7]
        qz = px * m[2] + py * m[5] + pz * m[8]
        s = node.s
        if s != 1.0:
            qx /= s
            qy /= s
            qz /= s
        d = _scalar_eval(node.a, qx, qy, qz)
        return d * s if s != 1.0 else d

    return float(node(np.array([[x, y, z]], dtype=float))[0])
