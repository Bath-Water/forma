# -*- coding: utf-8 -*-
"""面向 agent 的接口：spec 预算、GBNF、`fit()`、`--require-pass` 门槛。

运行：python tests/agent_surface.py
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
from forma import spec as specmod  # noqa: E402
from forma.cli import main as cli_main  # noqa: E402
from forma.errors import FormaError  # noqa: E402

TMP = os.path.join(ROOT, ".tmp_agent")
os.makedirs(TMP, exist_ok=True)
CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn

    return deco


def ev(src):
    return forma.evaluate(src)


@case("spec 速查在预算内（≤900 估算 token）")
def _():
    text = specmod.main_text()
    est = len(text) / 3.2
    assert est <= 900, est
    for key in ("forma 0.1", "box(", "mate(", "fit(", "assert", "import"):
        assert key in text, key
    return "%d 字符 / 约 %.0f token" % (len(text), est)


@case("GBNF 覆盖核心规则且有 root")
def _():
    g = specmod.gbnf_text()
    for rule in ("root", "expr", "primary", "ident", "number"):
        assert rule + " " in g or rule + "\n" in g or ("::=" in g and rule in g), rule
    assert '"-"' in g and "::=" in g
    return "%d 条规则" % len([ln for ln in g.splitlines() if "::=" in ln])


@case("fit 给出命名间隙，且随尺寸增大")
def _():
    m = ev("forma 0.1\nunits mm\na = fit(\"slip\")\nb = fit(\"slip\", 15)\nc = fit(\"slip\", 100)\n")
    a, b, c = m.get("a"), m.get("b"), m.get("c")
    assert abs(a - 0.15) < 1e-9, a
    assert abs(b - 0.18) < 1e-9, b
    assert c > b > a
    return "%.2f / %.2f / %.2f" % (a, b, c)


@case("fit(\"press\") 是过盈（负间隙）")
def _():
    m = ev("forma 0.1\nunits mm\np = fit(\"press\", 15)\n")
    v = m.get("p")
    assert v < 0, v
    return "%.3f" % v


@case("未知配合类型 → E_ARG 且列出可用值")
def _():
    try:
        ev("forma 0.1\nunits mm\nx = fit(\"sloppy\", 10)\n")
    except FormaError as e:
        assert e.code == "E_ARG", e.code
        assert e.hint and "slip" in e.hint, e.hint
        return e.code
    raise AssertionError("没有报错")


@case("build --require-pass 在断言失败时拒绝导出（退出码非 0）")
def _():
    p = os.path.join(TMP, "bad.forma")
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("forma 0.1\nunits mm\nb = box(10, 10, 10)\nexport b\nassert volume(b) > 5000, \"故意失败\"\n")
    out = os.path.join(TMP, "out")
    rc = cli_main(["build", p, "--out", out, "--formats", "stl", "--require-pass"])
    assert rc != 0, rc
    produced = os.listdir(out) if os.path.isdir(out) else []
    assert not produced, produced
    return "rc=%d，未落盘" % rc


@case("不带 --require-pass 时警告但仍然导出")
def _():
    p = os.path.join(TMP, "bad2.forma")
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("forma 0.1\nunits mm\nb = box(10, 10, 10)\nexport b\nassert volume(b) > 5000, \"故意失败\"\n")
    out = os.path.join(TMP, "out2")
    rc = cli_main(["build", p, "--out", out, "--formats", "stl"])
    assert rc == 0, rc
    assert os.path.isdir(out) and os.listdir(out), "应已导出"
    return "rc=0，已导出"


def main():
    ok = 0
    print("Forma agent 接口测试")
    print("=" * 64)
    try:
        for name, fn in CASES:
            try:
                d = fn()
                print("  [PASS] %-46s %s" % (name, d))
                ok += 1
            except Exception as e:  # noqa: BLE001
                print("  [FAIL] %-46s %s" % (name, e))
    finally:
        import shutil

        shutil.rmtree(TMP, ignore_errors=True)
    print("-" * 64)
    print("%d/%d 通过" % (ok, len(CASES)))
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
