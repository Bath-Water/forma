# -*- coding: utf-8 -*-
"""校验导出的 3D 文件：STL 三角数、3MF 对象数、包围盒、体积一致性。

用法：python tests/verify_models.py
"""

from __future__ import annotations

import os
import struct
import sys
import zipfile
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass

import numpy as np  # noqa: E402

OUT = os.path.join(ROOT, "out", "bearing")
NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"

EXPECT = {
    "bearing-6202": {"volume": 8577.493, "bbox": [[-17.5, -17.5, -5.5], [17.5, 17.5, 5.5]]},
    "bearing-housing": {"volume": 129716.858, "bbox": [[-60.0, -40.0, 0.0], [60.0, 40.0, 67.5]]},
    "shaft": {"volume": 25496.288, "bbox": [[-11.0, -83.0, -11.0], [11.0, 7.0, 11.0]]},
}


def read_stl(path):
    with open(path, "rb") as fh:
        head = fh.read(84)
        n = struct.unpack("<I", head[80:84])[0]
        data = np.frombuffer(fh.read(), dtype=np.uint8)
    assert data.size == n * 50, "STL 字节数与头部三角数不符"
    rec = data.reshape(n, 50)[:, :48].copy().view("<f4").reshape(n, 12)
    tris = rec[:, 3:].reshape(n, 3, 3).astype(np.float64)
    return n, tris


def read_3mf(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        assert "3D/3dmodel.model" in names, names
        root = ET.fromstring(z.read("3D/3dmodel.model"))
    objs = root.findall(".//%sobject" % NS)
    items = root.findall(".//%sitem" % NS)
    total_t = sum(len(o.findall(".//%striangle" % NS)) for o in objs)
    total_v = sum(len(o.findall(".//%svertex" % NS)) for o in objs)
    return {
        "objects": [o.get("name") or o.get("id") for o in objs],
        "items": len(items),
        "triangles": total_t,
        "vertices": total_v,
    }


def main():
    ok = True
    print("3D 模型校验")
    print("=" * 78)
    for name, exp in EXPECT.items():
        sp = os.path.join(OUT, name + ".stl")
        mp = os.path.join(OUT, name + ".3mf")
        n, tris = read_stl(sp)
        lo = tris.reshape(-1, 3).min(axis=0)
        hi = tris.reshape(-1, 3).max(axis=0)
        vol = float(np.einsum("ij,ij->i", tris[:, 0], np.cross(tris[:, 1], tris[:, 2])).sum() / 6.0)
        m = read_3mf(mp)
        vol_ok = abs(vol - exp["volume"]) / exp["volume"] < 0.005
        # STL 是 float32，且表面按步长离散，包围盒与解析值可差半个步长左右
        bb_ok = np.allclose(lo, exp["bbox"][0], atol=0.08) and np.allclose(hi, exp["bbox"][1], atol=0.08)
        tri_ok = m["triangles"] == n
        good = vol_ok and bb_ok and tri_ok
        ok &= good
        print("%-16s STL %7d 三角  %5.2f MB   3MF %d 对象 %7d 三角  %5.2f MB  [%s]"
              % (name, n, os.path.getsize(sp) / 1e6, len(m["objects"]), m["triangles"],
                 os.path.getsize(mp) / 1e6, "PASS" if good else "FAIL"))
        print("   体积 %.1f mm³    bbox %s..%s" % (vol, np.round(lo, 1).tolist(), np.round(hi, 1).tolist()))
    print("-" * 78)
    ap = os.path.join(OUT, "assembly.3mf")
    m = read_3mf(ap)
    good = m["objects"] == ["bearing", "housing", "shaft"] and m["items"] == 3
    ok &= good
    print("assembly.3mf    对象 = %s   build items = %d   总三角 %d   [%s]"
          % (m["objects"], m["items"], m["triangles"], "PASS" if good else "FAIL"))
    print("=" * 78)
    print("全部通过" if ok else "有失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
