# -*- coding: utf-8 -*-
"""SDF 采样 + surface nets：产出水密三角网格与度量。

关键点：四边形朝向由**场梯度**决定（梯度指向外），
这样不依赖手工推导线方向，盒体、球、布尔结果都能一致朝外。
"""

from __future__ import annotations

import numpy as np

from .errors import FormaError

MAX_CORNERS = 7_000_000
TARGET_DIV = 140.0


def auto_res(node) -> float:
    lo, hi = node.bounds()
    ext = float(np.max(hi - lo))
    if ext <= 1e-9:
        return 0.5
    return max(ext / TARGET_DIV, 1e-3)


def sample_field(node, res: float, pad: float = 3.0):
    lo0, hi0 = node.bounds()
    res = float(res)
    if res <= 0:
        raise FormaError("res 必须为正", code="E_RES")
    lo = lo0 - pad * res
    hi = hi0 + pad * res

    # 半格偏移：让等值面尽量落在网格单元内部而不是正好穿过格点，
    # 否则 F≈0 处的符号翻转会制造毛刺（体积偏差与线框噪点都来自这里）。
    lo = lo + 0.5 * res

    def dims():
        return np.maximum(np.ceil((hi - lo) / res).astype(np.int64) + 1, 3)

    n = dims()
    while int(n[0]) * int(n[1]) * int(n[2]) > MAX_CORNERS:
        res *= 1.25
        n = dims()

    nx, ny, nz = int(n[0]), int(n[1]), int(n[2])
    F = np.empty((nx, ny, nz), dtype=np.float32)
    ys = lo[1] + res * np.arange(ny)
    zs = lo[2] + res * np.arange(nz)
    slab = max(1, int(2_500_000 // max(1, ny * nz)))
    for i0 in range(0, nx, slab):
        i1 = min(nx, i0 + slab)
        xs = lo[0] + res * np.arange(i0, i1)
        X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
        P = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
        F[i0:i1] = node(P).reshape(i1 - i0, ny, nz)
    return F, lo, res


def surface_nets(F, lo, res):
    nx, ny, nz = F.shape
    cnx, cny, cnz = nx - 1, ny - 1, nz - 1
    ncell = cnx * cny * cnz
    acc = np.zeros((ncell, 3))
    cnt = np.zeros(ncell)
    quads = []  # (cell_ids (m,4), base (m,3))

    ins = F < 0.0

    def cid(i, j, k):
        return (i.astype(np.int64) * cny + j.astype(np.int64)) * cnz + k.astype(np.int64)

    def emit(ii, jj, kk, axis, okmask, offs):
        pts = None
        if axis == 0:
            f0 = F[ii, jj, kk].astype(np.float64)
            f1 = F[ii + 1, jj, kk].astype(np.float64)
            t = f0 / (f0 - f1)
            pts = np.stack([lo[0] + res * (ii + t), lo[1] + res * jj, lo[2] + res * kk], axis=1)
        elif axis == 1:
            f0 = F[ii, jj, kk].astype(np.float64)
            f1 = F[ii, jj + 1, kk].astype(np.float64)
            t = f0 / (f0 - f1)
            pts = np.stack([lo[0] + res * ii, lo[1] + res * (jj + t), lo[2] + res * kk], axis=1)
        else:
            f0 = F[ii, jj, kk].astype(np.float64)
            f1 = F[ii, jj, kk + 1].astype(np.float64)
            t = f0 / (f0 - f1)
            pts = np.stack([lo[0] + res * ii, lo[1] + res * jj, lo[2] + res * (kk + t)], axis=1)
        ii, jj, kk, pts = ii[okmask], jj[okmask], kk[okmask], pts[okmask]
        ids = np.stack([cid(ii + di, jj + dj, kk + dk) for di, dj, dk in offs], axis=1)
        _scatter(acc, cnt, ids, pts)
        base = np.stack([ii, jj, kk], axis=1)
        quads.append((ids, base))

    # X 向边
    e = ins[:-1, :, :] != ins[1:, :, :]
    ii, jj, kk = np.nonzero(e)
    if ii.size:
        ok = (jj >= 1) & (jj <= cny - 1) & (kk >= 1) & (kk <= cnz - 1)
        emit(ii, jj, kk, 0, ok, [(0, -1, -1), (0, 0, -1), (0, 0, 0), (0, -1, 0)])

    # Y 向边
    e = ins[:, :-1, :] != ins[:, 1:, :]
    ii, jj, kk = np.nonzero(e)
    if ii.size:
        ok = (ii >= 1) & (ii <= cnx - 1) & (kk >= 1) & (kk <= cnz - 1)
        emit(ii, jj, kk, 1, ok, [(-1, 0, -1), (-1, 0, 0), (0, 0, 0), (0, 0, -1)])

    # Z 向边
    e = ins[:, :, :-1] != ins[:, :, 1:]
    ii, jj, kk = np.nonzero(e)
    if ii.size:
        ok = (ii >= 1) & (ii <= cnx - 1) & (jj >= 1) & (jj <= cny - 1)
        emit(ii, jj, kk, 2, ok, [(-1, -1, 0), (0, -1, 0), (0, 0, 0), (-1, 0, 0)])

    if not quads:
        raise FormaError("采样分辨率下没有捕捉到表面", code="E_EMPTY", hint="减小 res 或检查实体尺寸")

    have = cnt > 0
    vid = np.full(ncell, -1, dtype=np.int64)
    vid[have] = np.arange(int(have.sum()))
    V = acc[have] / cnt[have][:, None]

    ids = np.concatenate([q[0] for q in quads], axis=0)
    base = np.concatenate([q[1] for q in quads], axis=0)
    valid = np.all(ids >= 0, axis=1) & np.all(vid[np.maximum(ids, 0)] >= 0, axis=1)
    ids, base = ids[valid], base[valid]
    T4 = vid[ids]

    # 朝向：法向与场梯度同向
    g = _grad(F, base, nx, ny, nz)
    p0, p1, p2 = V[T4[:, 0]], V[T4[:, 1]], V[T4[:, 2]]
    nrm = np.cross(p1 - p0, p2 - p0)
    dot = np.einsum("ij,ij->i", nrm, g)
    flip = dot < 0

    a, b, c, d = T4[:, 0], T4[:, 1], T4[:, 2], T4[:, 3]
    t1 = np.where(flip[:, None], np.stack([a, c, b], 1), np.stack([a, b, c], 1))
    t2 = np.where(flip[:, None], np.stack([a, d, c], 1), np.stack([a, c, d], 1))
    T = np.concatenate([t1, t2], axis=0)
    # 鞍点附近可能出现重复四边形：去重后消除非流形边（同一棱被 4 个面共享）
    key = np.sort(T, axis=1)
    _, keep = np.unique(key, axis=0, return_index=True)
    T = T[np.sort(keep)]
    return V, T


def _scatter(acc, cnt, ids, pts):
    ncell = acc.shape[0]
    lin = ids.ravel()
    cnt += np.bincount(lin, minlength=ncell)
    for d in range(3):
        w = np.repeat(pts[:, d], ids.shape[1])
        acc[:, d] += np.bincount(lin, weights=w, minlength=ncell)


def _grad(F, base, nx, ny, nz):
    ii, jj, kk = base[:, 0], base[:, 1], base[:, 2]
    ip = np.minimum(ii + 1, nx - 1)
    im = np.maximum(ii - 1, 0)
    jp = np.minimum(jj + 1, ny - 1)
    jm = np.maximum(jj - 1, 0)
    kp = np.minimum(kk + 1, nz - 1)
    km = np.maximum(kk - 1, 0)
    gx = F[ip, jj, kk].astype(np.float64) - F[im, jj, kk].astype(np.float64)
    gy = F[ii, jp, kk].astype(np.float64) - F[ii, jm, kk].astype(np.float64)
    gz = F[ii, jj, kp].astype(np.float64) - F[ii, jj, km].astype(np.float64)
    return np.stack([gx, gy, gz], axis=1)


def build(node, res=None, tol=0.02, backend=None):
    """按后端生成网格。

    后端由 `FORMA_BACKEND` 选择：auto（默认）在 manifold 可用时用它，
    否则回落到纯 numpy 的 surface nets。
    """
    from .backend import get_backend

    return get_backend(backend).mesh(node, res, tol)


def build_voxel(node, res=None, tol=0.02):
    """纯 numpy 路径（保留为可显式调用的参考实现）。"""
    if res is None:
        res = auto_res(node)
    res = float(res)
    if tol and tol > 0 and res > tol * 20.0:
        res = tol * 20.0
    F, lo, res = sample_field(node, res)
    V, T = surface_nets(F, lo, res)

    v0, v1, v2 = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    cr = np.cross(v1 - v0, v2 - v0)
    area = 0.5 * float(np.linalg.norm(cr, axis=1).sum())
    tv = np.einsum("ij,ij->i", v0, np.cross(v1, v2)) / 6.0
    volume = float(tv.sum())
    vol_abs = float(np.abs(tv).sum())
    if volume < 0:
        T = T[:, ::-1]
        volume = -volume
        tv = -tv
    cen = (V[T].mean(axis=1) * tv[:, None]).sum(axis=0) / volume if volume > 1e-12 else np.zeros(3)
    lo_b, hi_b = node.bounds()
    return {
        "V": V,
        "T": T,
        "volume": volume,
        "vol_abs": vol_abs,
        "area": area,
        "centroid": cen,
        "bbox": (lo_b, hi_b),
        "res": res,
    }
