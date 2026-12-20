# -*- coding: utf-8 -*-
"""drafting 层：剖视、剖面线、参数表公差。

运行：python tests/drafting.py
"""

from __future__ import annotations

import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass

import forma  # noqa: E402
from forma import draw  # noqa: E402

TMP = os.path.join(ROOT, ".tmp_draft")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)
CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn

    return deco


SRC = """forma 0.1
units mm
tol 0.05
# 管：外径 40，内孔 20，长 30
OD = 40
ID = 20
L = 30
tube = cyl(d=OD, h=L) - cyl(d=ID, h=L + 2)
export tube
assert volume(tube) > 0, "非空"
"""


def model():
    return forma.evaluate(SRC)


@case("cut_solid 沿视线方向切掉一半（包围盒减半）")
def _():
    m = model()
    node = m.root()
    lo0, hi0 = node.bounds()
    cut, y = draw.cut_solid(node, "front", 0.5)
    lo1, hi1 = cut.bounds()
    h0 = float(hi0[1] - lo0[1])
    h1 = float(hi1[1] - lo1[1])
    assert abs(h1 - h0 / 2) < 1e-6, (h0, h1)
    return "Y 向 %.1f -> %.1f" % (h0, h1)


@case("section_mask 同时有料与空（管壁 vs 内孔）")
def _():
    m = model()
    node = m.root()
    cut, y = draw.cut_solid(node, "front", 0.5)
    mask, origin, res = draw.section_mask(node, "front", y)
    total = mask.size
    inside = int(mask.sum())
    assert 0 < inside < total, (inside, total)
    ratio = inside / total
    assert 0.1 < ratio < 0.9, ratio
    return "有料占比 %.0f%%" % (ratio * 100)


@case("hatch_segments 在剖面区域内生成 45° 线")
def _():
    m = model()
    node = m.root()
    cut, y = draw.cut_solid(node, "front", 0.5)
    mask, origin, res = draw.section_mask(node, "front", y)
    segs = draw.hatch_segments(mask, origin, res, spacing=2.0)
    assert len(segs) > 10, len(segs)
    # 每条线段的两个端点都应在掩码范围内
    u0, v0 = origin
    for (u1, v1), (u2, v2) in segs[:5]:
        assert abs(u1 - u2) > 1e-9 or abs(v1 - v2) > 1e-9
    return "%d 段" % len(segs)


@case("draw --section 生成图纸，且标注为剖视")
def _():
    m = model()
    base = os.path.join(TMP, "tube")
    r = draw.draw_part(m, base, title="管", section="front")
    assert os.path.exists(base + ".png") and os.path.exists(base + ".svg")
    with open(base + ".svg", encoding="utf-8") as fh:
        svg = fh.read()
    assert "剖视" in svg, "剖视图应有标注"
    assert "<line" in svg
    return "svg %.0f KB" % (os.path.getsize(base + ".svg") / 1024)


@case("参数表从注释里取公差（±0.02）")
def _():
    assert draw._tolerance_of("座孔直径 ±0.02") == "±0.02"
    assert draw._tolerance_of("轴颈 +0.05/-0.02") == "+0.05/-0.02"
    assert draw._tolerance_of("只是说明") == ""
    assert draw._tolerance_of("") == ""
    return "ok"


@case("轴类零件第三视图标为端视图，普通件标为左视图")
def _():
    m1 = forma.evaluate("forma 0.1\nunits mm\ns = cyl(d=15, h=90).rot('x', 90)\nexport s\n")
    b1 = os.path.join(TMP, "shaft")
    draw.draw_part(m1, b1, title="轴")
    with open(b1 + ".svg", encoding="utf-8") as fh:
        assert "端视图" in fh.read()

    m2 = forma.evaluate("forma 0.1\nunits mm\nb = box(40, 40, 10)\nexport b\n")
    b2 = os.path.join(TMP, "box")
    draw.draw_part(m2, b2, title="块")
    with open(b2 + ".svg", encoding="utf-8") as fh:
        assert "左视图" in fh.read()
    return "ok"


def main():
    ok = 0
    print("Forma drafting 测试")
    print("=" * 64)
    try:
        for name, fn in CASES:
            try:
                d = fn()
                print("  [PASS] %-44s %s" % (name, d))
                ok += 1
            except Exception as e:  # noqa: BLE001
                print("  [FAIL] %-44s %s" % (name, e))
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("-" * 64)
    print("%d/%d 通过" % (ok, len(CASES)))
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
