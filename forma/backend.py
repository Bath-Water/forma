# -*- coding: utf-8 -*-
"""可插拔的网格后端。

`SPEC §5` 只约束"语义"，不约束"如何三角化"。因此后端可替换：

  voxel     纯 numpy：SDF 采样 + surface nets，零外部依赖（默认兜底）
  manifold  Manifold 的 level_set：保证流形输出、三角化质量更好、更快

选择方式：环境变量 `FORMA_BACKEND=voxel|manifold|auto`，auto 时优先 manifold。
"""

from __future__ import annotations

import os

import numpy as np

from .errors import FormaError


def _auto_res(node):
    from .mesh import auto_res

    return auto_res(node)


def _metrics(V, T, res, vol_abs=None):
    """由三角网格算体积/面积/质心（散度定理）。"""
    v0, v1, v2 = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    cr = np.cross(v1 - v0, v2 - v0)
    area = 0.5 * float(np.linalg.norm(cr, axis=1).sum())
    tv = np.einsum("ij,ij->i", v0, np.cross(v1, v2)) / 6.0
    volume = float(tv.sum())
    va = float(np.abs(tv).sum()) if vol_abs is None else vol_abs
    if volume < 0:
        T = T[:, ::-1]
        volume = -volume
        tv = -tv
    cen = (V[T].mean(axis=1) * tv[:, None]).sum(axis=0) / volume if volume > 1e-12 else np.zeros(3)
    return volume, area, cen, va, T


# ---------------------------------------------------------------- voxel
class VoxelBackend:
    name = "voxel"

    @staticmethod
    def available() -> bool:
        return True

    def mesh(self, node, res=None, tol=0.02) -> dict:
        from . import mesh as meshmod

        if res is None:
            res = meshmod.auto_res(node)
        res = float(res)
        if tol and tol > 0 and res > tol * 20.0:
            res = tol * 20.0
        F, lo, res = meshmod.sample_field(node, res)
        V, T = meshmod.surface_nets(F, lo, res)
        volume, area, cen, va, T = _metrics(V, T, res)
        lo_b, hi_b = node.bounds()
        return {
            "V": V, "T": T, "volume": volume, "vol_abs": va, "area": area,
            "centroid": cen, "bbox": (lo_b, hi_b), "res": res, "backend": "voxel",
        }


# ---------------------------------------------------------------- manifold
class ManifoldBackend:
    name = "manifold"

    @staticmethod
    def available() -> bool:
        try:
            import manifold3d  # noqa: F401

            return True
        except Exception:
            return False

    def mesh(self, node, res=None, tol=0.02) -> dict:
        try:
            import manifold3d as m3d
        except Exception as exc:  # pragma: no cover - 取决于安装
            raise FormaError(
                "manifold 后端不可用：%s" % exc, code="E_BACKEND",
                hint="pip install manifold3d，或设 FORMA_BACKEND=voxel",
            )

        if res is None:
            res = _auto_res(node)
        res = float(res)
        if tol and tol > 0 and res > tol * 20.0:
            res = tol * 20.0

        lo, hi = node.bounds()
        pad = 3.0 * res
        bmin = (float(lo[0] - pad), float(lo[1] - pad), float(lo[2] - pad))
        bmax = (float(hi[0] + pad), float(hi[1] + pad), float(hi[2] + pad))

        # Manifold 约定：外正内负，与 Forma 一致；但其 level_set 把 f>0 视为实体，
        # 因此这里取反（实测：r=10 的球取反后体积 4177，误差 0.3%）。
        #
        # level_set 是**逐点回调**（disc 实测约 59 万次），求值方式决定总耗时：
        #   grid     预采样 + 三线性插值，4.6s，体积误差 0.20%
        #   codegen  展开成直线代码，15.2s，误差 0.14%（与 tree 完全一致）
        #   tree     解释实体树，34.3s，误差 0.14%
        # 默认 grid；需要"逐点精确"时用 FORMA_SDF=codegen。
        from .fastpath import make_evaluator

        mode = os.environ.get("FORMA_SDF", "grid")
        ev = make_evaluator(node, mode, res=res)

        def sdf(x, y, z):
            return -ev(x, y, z)

        man = m3d.Manifold.level_set(sdf, [bmin[0], bmin[1], bmin[2], bmax[0], bmax[1], bmax[2]], res, 0.0)
        if man.is_empty():
            raise FormaError("采样分辨率下没有捕捉到表面", code="E_EMPTY", hint="减小 res 或检查实体尺寸")

        m = man.to_mesh()
        V = np.array(m.vert_properties, dtype=np.float64)[:, :3]
        T = np.array(m.tri_verts, dtype=np.int64)
        if T.size == 0:
            raise FormaError("后端返回了空网格", code="E_EMPTY")

        volume, area, cen, va, T = _metrics(V, T, res)
        return {
            "V": V, "T": T, "volume": volume, "vol_abs": va, "area": area,
            "centroid": cen, "bbox": (lo, hi), "res": res, "backend": "manifold",
            "genus": int(man.genus()), "manifold": bool(man.status().name == "NoError"),
        }


# ---------------------------------------------------------------- 选择
_BACKENDS = {"voxel": VoxelBackend, "manifold": ManifoldBackend}


def get_backend(name=None):
    name = (name or os.environ.get("FORMA_BACKEND") or "auto").lower()
    if name in _BACKENDS:
        return _BACKENDS[name]()
    if name == "auto":
        # 实测（examples/disc.forma，res=0.8）：
        #   voxel     0.8s  vol 47287（-0.56%）  90948 tri
        #   manifold 34.1s  vol 47484（-0.14%） 138160 tri  genus=8
        # 逐点 Python 回调是瓶颈，因此默认用 voxel；manifold 作为"高精度/流形保证"可选后端。
        return VoxelBackend()
    raise FormaError(
        "未知后端 %r" % name, code="E_BACKEND",
        hint="可用：auto / voxel / manifold（环境变量 FORMA_BACKEND）",
    )
