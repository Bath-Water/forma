# -*- coding: utf-8 -*-
"""import 跨文件复用：绑定规则、路径解析、循环检测、哈希传播。

运行：python tests/imports.py
"""

from __future__ import annotations

import hashlib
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
from forma.errors import FormaError  # noqa: E402

TMP = os.path.join(ROOT, ".tmp_import")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)
CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn

    return deco


def write(name, text):
    p = os.path.join(TMP, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return p


def load(name):
    with open(os.path.join(TMP, name), encoding="utf-8") as fh:
        return forma.evaluate(fh.read(), base_dir=TMP)


PLATE = """forma 0.1
units mm
tol 0.05
L = 60
W = 40
T = 5
plate = box(L, W, T).at([-L/2, -W/2, 0])
export plate
"""

TWO = """forma 0.1
units mm
a = box(10, 10, 10)
b = cyl(r=4, h=10)
export a
export b
"""


@case("import 单个导出：直接绑定到别名")
def _():
    write("plate.forma", PLATE)
    write("use1.forma", 'forma 0.1\nunits mm\nimport "plate.forma" as plate\np2 = plate.move([0,0,20])\nexport p2\n')
    m = load("use1.forma")
    assert m.get("plate") is not None, "别名应绑定实体"
    assert abs(m.mesh(m.root())["volume"] - 60 * 40 * 5) < 200
    return "ok"


@case("import 多个导出：绑定成 别名_零件名")
def _():
    write("two.forma", TWO)
    write("use2.forma", 'forma 0.1\nunits mm\nimport "two.forma" as t\np = t_a + t_b\nexport p\n')
    m = load("use2.forma")
    assert m.get("t_a") is not None and m.get("t_b") is not None
    return "t_a, t_b"


@case("缺省别名 = 文件名主干")
def _():
    write("named.forma", PLATE)
    write("use3.forma", 'forma 0.1\nunits mm\nimport "named.forma"\np = named.move([0,0,10])\nexport p\n')
    m = load("use3.forma")
    assert m.get("named") is not None
    return "ok"


@case("路径相对于引用者所在目录（子目录也能找到）")
def _():
    write("parts/deep.forma", PLATE)
    write("use4.forma", 'forma 0.1\nunits mm\nimport "parts/deep.forma" as d\np = d\nexport p\n')
    m = load("use4.forma")
    assert m.get("d") is not None
    return "ok"


@case("文件不存在 → E_IMPORT")
def _():
    write("use5.forma", 'forma 0.1\nunits mm\nimport "nope.forma" as x\nexport x\n')
    try:
        load("use5.forma")
    except FormaError as e:
        assert e.code == "E_IMPORT", e.code
        return e.code
    raise AssertionError("没有报错")


@case("循环 import → E_IMPORT")
def _():
    write("a.forma", 'forma 0.1\nunits mm\nimport "b.forma" as b\nexport b\n')
    write("b.forma", 'forma 0.1\nunits mm\nimport "a.forma" as a\nexport a\n')
    try:
        load("a.forma")
    except FormaError as e:
        assert e.code == "E_IMPORT" and "循环" in e.msg, e.msg
        return e.code
    raise AssertionError("没有报错")


@case("被引用文件没有 export → E_IMPORT")
def _():
    write("noexp.forma", "forma 0.1\nunits mm\nx = box(1,1,1)\n")
    write("use6.forma", 'forma 0.1\nunits mm\nimport "noexp.forma" as n\nexport n\n')
    try:
        load("use6.forma")
    except FormaError as e:
        assert e.code == "E_IMPORT" and "export" in (e.msg + (e.hint or ""))
        return e.code
    raise AssertionError("没有报错")


@case("导入内容变化会改变外层 hash（缓存不会骗人）")
def _():
    write("v.forma", PLATE)
    write("use7.forma", 'forma 0.1\nunits mm\nimport "v.forma" as v\nexport v\n')
    h1 = load("use7.forma").hash()
    write("v.forma", PLATE.replace("T = 5", "T = 8"))
    h2 = load("use7.forma").hash()
    assert h1 != h2, (h1, h2)
    return "%s -> %s" % (h1[:8], h2[:8])


@case("import 的参数不外泄（封装）")
def _():
    write("enc.forma", PLATE)
    write("use8.forma", 'forma 0.1\nunits mm\nimport "enc.forma" as e\np = e\nexport p\n')
    m = load("use8.forma")
    assert m.get("L") is None, "被引用文件的参数不应出现在外层"
    return "ok"


def main():
    ok = 0
    print("Forma import 测试")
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
