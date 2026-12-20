# -*- coding: utf-8 -*-
"""装配约束：mate 与 axis 的语义。

运行：python tests/assembly.py
"""

from __future__ import annotations

import os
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
from forma.errors import FormaError  # noqa: E402
from forma.frames import axis_of  # noqa: E402

CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn

    return deco


BASE = """forma 0.1
units mm
# 一个环（内 Ø15 / 外 Ø35 / 宽 11）
ring = cyl(r=17.5, h=11) - cyl(r=7.5, h=13)
# 座：座孔 Ø35，轴线沿 Y，中心高 40
seat = cyl(r=27.5, h=26).rot("x", 90).move([0, 0, 40]) - cyl(r=17.5, h=40).rot("x", 90).move([0, 0, 40])
"""


def model(extra=""):
    return forma.evaluate(BASE + extra)


def bbox(node):
    lo, hi = node.bounds()
    return [round(float(x), 3) for x in lo] + [round(float(x), 3) for x in hi]


@case("mate 把环的轴线对到座孔轴线上")
def _():
    m = model("placed = mate(ring, seat)\n")
    got = bbox(m.get("placed"))
    want = [-17.5, -5.5, 22.5, 17.5, 5.5, 57.5]
    assert got == want, (got, want)
    return "bbox 正确"


@case("mate 后两轴共线（axis 规范化后数值相同）")
def _():
    m = model("placed = mate(ring, seat)\nb = axis(placed)\nh = axis(seat)\n")
    b, h = m.get("b"), m.get("h")
    assert all(abs(x - y) < 1e-6 for x, y in zip(b, h)), (b, h)
    return "[%s]" % ", ".join("%.2f" % v for v in b)


@case("offset 沿轴线平移，不改变方向")
def _():
    m = model("p0 = mate(ring, seat)\np1 = mate(ring, seat, offset=5)\n")
    lo0 = m.get("p0").bounds()[0]
    lo1 = m.get("p1").bounds()[0]
    d = [round(float(a - b), 3) for a, b in zip(lo1, lo0)]
    assert d == [0.0, 5.0, 0.0], d
    return "沿 +Y 偏移 5"


@case("flip 反转方向（轴向 ±11）")
def _():
    # 圆锥沿轴向不对称：翻转后形心会移到轴线另一侧
    m = model(
        "cone1 = cone(r1=17.5, r2=2, h=11)\n"
        "a = mate(cone1, seat)\nf = mate(cone1, seat, flip=1)\n"
        "ca = centroid(a)\ncf = centroid(f)\n"
    )
    ca, cf = m.get("ca"), m.get("cf")
    dy = abs(ca[1] - cf[1])
    assert dy > 1.0, "翻转后形心应沿轴移动，实测 Δy=%.2f" % dy
    return "形心 Δy=%.2f" % dy


@case("a 没有回转轴 → E_MATE")
def _():
    m = model("p = box(10, 10, 10)\nplaced = mate(p, seat)\n") if False else None
    try:
        forma.evaluate(BASE + "p2 = box(10, 10, 10)\nplaced = mate(p2, seat)\n")
    except FormaError as e:
        assert e.code == "E_MATE", e.code
        assert "回转轴" in e.msg
        return e.code
    raise AssertionError("没有报错")


@case("b 没有回转轴 → E_MATE")
def _():
    try:
        forma.evaluate(BASE + "p3 = box(10, 10, 10)\nplaced = mate(ring, p3)\n")
    except FormaError as e:
        assert e.code == "E_MATE", e.code
        return e.code
    raise AssertionError("没有报错")


@case("axis 规范化：同一根轴的不同表达给出同样数值")
def _():
    a = model("c1 = cyl(r=5, h=10).move([0, 0, 30])\nn1 = axis(c1)\n").get("n1")
    b = model("c2 = cyl(r=5, h=10).move([0, 0, -7])\nn2 = axis(c2)\n").get("n2")
    assert all(abs(x - y) < 1e-9 for x, y in zip(a, b)), (a, b)
    return "[%s]" % ", ".join("%.2f" % v for v in a)


@case("axis 对非回转体报 E_MATE")
def _():
    try:
        forma.evaluate(BASE + "bb = box(1, 1, 1)\nn = axis(bb)\n")
    except FormaError as e:
        assert e.code == "E_MATE", e.code
        return e.code
    raise AssertionError("没有报错")


@case("组合体（板 + 座体）也能识别出唯一轴线")
def _():
    src = (
        BASE
        + "seat2 = (box(60, 40, 8) + cyl(r=27.5, h=26).rot('x', 90).move([0, 0, 40])) - cyl(r=17.5, h=40).rot('x', 90).move([0, 0, 40])\n"
        + "n = axis(seat2)\n"
    )
    n = forma.evaluate(src).get("n")
    assert n is not None
    return "[%s]" % ", ".join("%.2f" % v for v in n)


def main():
    ok = 0
    print("Forma 装配约束测试")
    print("=" * 64)
    for name, fn in CASES:
        try:
            d = fn()
            print("  [PASS] %-44s %s" % (name, d))
            ok += 1
        except Exception as e:  # noqa: BLE001
            print("  [FAIL] %-44s %s" % (name, e))
    print("-" * 64)
    print("%d/%d 通过" % (ok, len(CASES)))
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
