# -*- coding: utf-8 -*-
"""SPEC §13 一致性用例：任何"符合 Forma 0.1"的实现都应给出相同结果。

运行：python tests/conformance.py
"""

from __future__ import annotations

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass

import forma  # noqa: E402
from forma.errors import FormaError  # noqa: E402

CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn

    return deco


def vol(src, part=None):
    m = forma.evaluate(src)
    node = m.get(part) if part else m.root()
    return m.mesh(node)["volume"]


def rel_err(got, want):
    return abs(got - want) / abs(want)


HDR = "forma 0.1\nunits mm\ntol 0.03\n"


@case("1 box(10,10,10) 体积 = 1000 ±1%")
def _():
    v = vol(HDR + "b = box(10,10,10)\n")
    assert rel_err(v, 1000) < 0.01, v
    return "%.2f" % v


@case("2 cyl(r=5,h=10) 体积 = 785.4 ±1%")
def _():
    v = vol(HDR + "c = cyl(r=5,h=10)\n")
    assert rel_err(v, math.pi * 25 * 10) < 0.01, v
    return "%.2f" % v


@case("3 box - cyl 挖孔 体积 = 1000-339.3 ±2%")
def _():
    v = vol(HDR + "p = box(10,10,10) - cyl(r=3,h=12)\n")
    want = 1000 - math.pi * 9 * 10
    assert rel_err(v, want) < 0.02, v
    return "%.2f" % v


@case("4 sphere(d=20) 体积 = 4188 ±2%")
def _():
    v = vol(HDR + "s = sphere(d=20)\n")
    assert rel_err(v, 4 / 3 * math.pi * 1000) < 0.02, v
    return "%.2f" % v


@case("5 box(10,10,10,r=2) 体积 = 907.7 ±2%（圆角去料）")
def _():
    v = vol(HDR + "b = box(10,10,10,r=2)\n")
    want = 6**3 + 6 * 36 * 2 + 3 * math.pi * 6 * 4 + 4 / 3 * math.pi * 8
    assert rel_err(v, want) < 0.02, v
    return "%.2f" % v


@case("6 polar(cyl(r=1,h=10), n=4, r=10) 体积 = 4×31.4 ±2%")
def _():
    v = vol(HDR + "p = polar(cyl(r=1,h=10), n=4, r=10)\n")
    assert rel_err(v, 4 * math.pi * 10) < 0.02, v
    return "%.2f" % v


@case("7 单位：units in 下 box(1,1,1) 体积 = 1 in³ ±1%")
def _():
    v = vol("forma 0.1\nunits in\ntol 0.002\nb = box(1,1,1)\n")
    assert rel_err(v, 1.0) < 0.01, v
    return "%.4f in³" % v


@case("8 确定性：同源两次求值 hash 与面数一致")
def _():
    src = HDR + "p = box(10,10,10) - cyl(r=2,h=12)\n"
    a, b = forma.evaluate(src), forma.evaluate(src)
    assert a.hash() == b.hash()
    assert len(a.mesh()["T"]) == len(b.mesh()["T"])
    return "%s/%d" % (a.hash(), len(a.mesh()["T"]))


@case("9 错误：box(1,2) → E_ARITY 且 hint 含参数名")
def _():
    try:
        forma.evaluate("forma 0.1\nb = box(1,2)\n")
    except FormaError as e:
        assert e.code == "E_ARITY", e.code
        assert e.hint and "w" in e.hint, e.hint
        return e.code
    raise AssertionError("没有报错")


@case("10 错误：cly(...) → E_FUNC 且 hint 提示 cyl")
def _():
    try:
        forma.evaluate("forma 0.1\nb = cly(r=1,h=1)\n")
    except FormaError as e:
        assert e.code == "E_FUNC", e.code
        assert e.hint and "cyl" in e.hint, e.hint
        return e.code
    raise AssertionError("没有报错")


@case("11 单位后缀：40mm 等价于 40，1in 等价于 25.4")
def _():
    m = forma.evaluate("forma 0.1\nunits mm\na = 40mm\nb = 1in\nc = 40\nd = 2.54cm\n")
    assert abs(m.get("a") - 40) < 1e-9
    assert abs(m.get("b") - 25.4) < 1e-9
    assert abs(m.get("c") - 40) < 1e-9
    assert abs(m.get("d") - 25.4) < 1e-9
    return "ok"


@case("12 断言失败不抛异常，check 返回 ok=False")
def _():
    src = HDR + "b = box(10,10,10)\nassert volume(b) > 2000, \"故意失败\"\n"
    prog = forma.parse(src)
    from forma.eval import Evaluator

    ev = Evaluator(prog)
    ev.run()
    res = ev.check()
    assert len(res) == 1 and res[0]["ok"] is False
    return "ok"


def main():
    ok = 0
    print("Forma 0.1 一致性用例")
    print("=" * 64)
    for name, fn in CASES:
        try:
            detail = fn()
            print("  [PASS] %-46s %s" % (name, detail))
            ok += 1
        except Exception as e:  # noqa: BLE001
            print("  [FAIL] %-46s %s" % (name, e))
    print("-" * 64)
    print("%d/%d 通过" % (ok, len(CASES)))
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
