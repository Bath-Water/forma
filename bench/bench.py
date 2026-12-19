# -*- coding: utf-8 -*-
"""实证：同一个零件，不同表示形式的"模型阅读成本"。

度量口径（全部可复现，不依赖分词器）：
  * chars  ：UTF-8 字符数（客观）
  * tokens ：空白切分的词元数（下界）
  * est    ：chars / 3.2 的粗略估计（英语/代码的经验值，仅作量级参考）
"""

from __future__ import annotations

import json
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
from forma import out  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = os.path.dirname(ROOT)


def measure(text: str) -> dict:
    return {
        "chars": len(text),
        "bytes": len(text.encode("utf-8")),
        "tokens": len(text.split()),
        "est_tokens": int(len(text) / 3.2),
        "lines": text.count("\n") + 1,
    }


def ascii_stl(m) -> str:
    import numpy as np

    tri = m["V"][m["T"]]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(n, axis=1)
    ln[ln == 0] = 1
    n = n / ln[:, None]
    out_lines = ["solid forma"]
    for i in range(len(tri)):
        out_lines.append(" facet normal %.6e %.6e %.6e" % tuple(n[i]))
        out_lines.append("  outer loop")
        for k in range(3):
            out_lines.append("   vertex %.6e %.6e %.6e" % tuple(tri[i, k]))
        out_lines.append("  endloop")
        out_lines.append(" endfacet")
    out_lines.append("endsolid forma")
    return "\n".join(out_lines)


def main():
    src_path = os.path.join(ROOT, "examples", "disc.forma")
    with open(src_path, "r", encoding="utf-8") as fh:
        src = fh.read()

    model = forma.evaluate(src)
    node = model.root()

    # outline：给模型的"先读摘要"视图
    prog = forma.parse(src)
    from forma.eval import Evaluator

    ev = Evaluator(prog)
    ev.run()
    ev.check()

    rows = []
    rows.append(("Forma 源码（完整）", measure(src)))
    rows.append(("Forma outline（摘要）", measure(outline_like(model))))

    m = model.mesh(node)
    rows.append(("STL 三角网格（ASCII）", measure(ascii_stl(m))))

    obj = ["# forma export"]
    for v in m["V"]:
        obj.append("v %.4f %.4f %.4f" % (v[0], v[1], v[2]))
    for t in m["T"]:
        obj.append("f %d %d %d" % (t[0] + 1, t[1] + 1, t[2] + 1))
    rows.append(("OBJ 顶点+面", measure("\n".join(obj))))

    dxf = os.path.join(WS, "disc-part.dxf")
    if os.path.exists(dxf):
        with open(dxf, "r", encoding="utf-8", errors="ignore") as fh:
            rows.append(("DXF 二维图纸（同一零件的工程图）", measure(fh.read())))

    print("同一个零件的不同表示 —— 阅读成本对比")
    print("=" * 86)
    print("%-38s %9s %9s %9s %8s" % ("表示", "chars", "tokens", "est", "行数"))
    print("-" * 86)
    for name, r in rows:
        print("%-38s %9d %9d %9d %8d" % (name, r["chars"], r["tokens"], r["est_tokens"], r["lines"]))
    base = rows[0][1]["chars"]
    print("-" * 86)
    for name, r in rows[1:]:
        print("  %-36s 相对源码 %.1fx" % (name, r["chars"] / base if base else 0))

    # ---- 增量修改：改一个参数
    edited = src.replace("T  = 5", "T  = 8").replace("T = 5", "T = 8")
    if edited == src:
        edited = src.replace("T  = 5\n", "T  = 8\n")
    changed_lines = sum(1 for a, b in zip(src.splitlines(), edited.splitlines()) if a != b)
    m2 = forma.evaluate(edited)
    v1, v2 = m["volume"], m2.mesh(m2.root())["volume"]

    print("\n增量修改：板厚 T 5mm -> 8mm")
    print("  改动的行数：%d" % changed_lines)
    print("  体积：%.1f -> %.1f mm³（+%.1f%%）" % (v1, v2, (v2 - v1) / v1 * 100))
    print("  孔位/孔数/外径等其余特征无需重写（由参数与构造式保证一致）")
    print("  hash：%s -> %s" % (model.hash(), m2.hash()))

    result = {
        "representations": {name: r for name, r in rows},
        "edit": {"changed_lines": changed_lines, "volume_before": v1, "volume_after": v2},
    }
    outp = os.path.join(ROOT, "bench", "results.json")
    os.makedirs(os.path.dirname(outp), exist_ok=True)
    with open(outp, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print("\n已写入 %s" % outp)
    return 0


def outline_like(model) -> str:
    """与 `forma outline` 等价的最小摘要文本。"""
    lines = ["%s forma 0.1 units=%s hash=%s" % ("disc", model.units, model.hash())]
    for n, v in model.params():
        lines.append("%s=%g" % (n, v))
    for n, node in model.features():
        d = node.bounds()[1] - node.bounds()[0]
        lines.append("%s %s [%.1f,%.1f,%.1f]" % (n, node.summary(), d[0], d[1], d[2]))
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
