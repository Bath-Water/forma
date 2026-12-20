# -*- coding: utf-8 -*-
"""GB 制图规范档：图框、线宽、字号、标题栏。

运行：python tests/drafting_gb.py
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
from forma import drafting  # noqa: E402
from forma.draw import Sheet, draw_part  # noqa: E402

TMP = os.path.join(ROOT, ".tmp_gb")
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
# 板厚 ±0.1
T = 8
b = box(60, 40, T, r=3)
export b
"""
GBN = {"gb": drafting.GB, "iso": drafting.ISO}


@case("GB 档：留边 25/5、线宽 2:1、标题栏 180×56、三档字高")
def _():
    g = drafting.get_profile("gb")
    assert g.margin_bind == 25.0 and g.margin_other == 5.0, (g.margin_bind, g.margin_other)
    assert abs(g.thick / g.thin - 2.0) < 1e-9, (g.thick, g.thin)
    assert (g.title_w, g.title_h) == (180.0, 56.0)
    sizes = {g.h_text, g.h_title, g.h_name}
    assert sizes == {3.5, 5.0, 7.0}, sizes
    return "0.7/0.35, 3.5/5/7"


@case("ISO 档与 GB 档在图幅留边上有差异")
def _():
    gb, iso = drafting.get_profile("gb"), drafting.get_profile("iso")
    assert gb.margin_bind != iso.margin_bind
    assert gb.thick != iso.thick
    return "GB 25/5 vs ISO 20/10"


@case("图纸包含内框（左留装订边）与 2:1 两档线宽")
def _():
    m = forma.evaluate(SRC)
    base = os.path.join(TMP, "gb")
    draw_part(m, base, title="板", standard="gb")
    with open(base + ".svg", encoding="utf-8") as fh:
        svg = fh.read()
    assert 'x1="25.00"' in svg, "应存在 x=25 的内框线"
    assert 'y1="5.00"' in svg, "应存在 y=5 的内框线"
    assert 'stroke-width="0.70"' in svg and 'stroke-width="0.35"' in svg
    return "ok"


@case("标题栏贴在右下角内框线上")
def _():
    m = forma.evaluate(SRC)
    base = os.path.join(TMP, "tb")
    draw_part(m, base, title="板", size="a3", standard="gb")
    g = drafting.GB
    # A3: 420×297；标题栏左上角 = (420-5-180, 297-5-56) = (235, 236)
    with open(base + ".svg", encoding="utf-8") as fh:
        svg = fh.read()
    assert 'x1="235.00"' in svg or 'x2="235.00"' in svg, "标题栏左边线应在 x=235"
    assert 'y1="236.00"' in svg or 'y2="236.00"' in svg, "标题栏上边线应在 y=236"
    assert g.title_w == 180.0
    return "235,236"


@case("切换 --standard iso 会改变图框位置")
def _():
    m = forma.evaluate(SRC)
    base = os.path.join(TMP, "iso")
    draw_part(m, base, title="板", standard="iso")
    with open(base + ".svg", encoding="utf-8") as fh:
        svg = fh.read()
    assert 'x1="20.00"' in svg, "ISO 装订边 20mm"
    assert 'x1="25.00"' not in svg
    return "iso 20/10"


@case("Sheet 图元模型：线宽与字号按档位写入")
def _():
    s = Sheet(420, 297, 6.0)
    s.line(0, 0, 10, 10, 0.7)
    s.text(5, 5, "文字", 3.5)
    out = s.to_svg()
    assert 'stroke-width="0.70"' in out
    assert 'font-size="3.50"' in out
    return "ok"


def main():
    ok = 0
    print("Forma GB 制图规范测试")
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
