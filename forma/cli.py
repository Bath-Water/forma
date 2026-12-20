# -*- coding: utf-8 -*-
"""forma 命令行（Python 参考实现），与 rust 版行为一致。"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import sys

from . import draw as drawmod
from . import spec as specmod
from . import edit as editmod
from . import out
from . import pack as packmod
from .errors import FormaError
from .eval import Evaluator
from .parser import Assert, Bind, Export  # noqa: F401
from .parser import parse


def _read(path):
    """读 .forma，或直接从 .fma 里取源码。"""
    return packmod.read_source(path)


def _num(v):
    if v == int(v) and abs(v) < 1e15:
        return "%d" % int(v)
    s = ("%.4f" % v).rstrip("0").rstrip(".")
    return s


def _base_dir(path):
    """import ??????????????????"""
    return os.path.dirname(os.path.abspath(path)) if path else None


def load_model(src, base_dir=None):
    prog = parse(src)
    ev = Evaluator(prog, base_dir=base_dir)
    model = ev.run()
    return model, ev


# ---------------------------------------------------------------- 子命令
def cmd_check(args):
    if getattr(args, "backend", None):
        os.environ["FORMA_BACKEND"] = args.backend
    src = _read(args.file)
    model, ev = load_model(src, _base_dir(args.file))
    results = ev.check()
    fails = sum(1 for r in results if not r["ok"])
    if args.json:
        print(
            json.dumps(
                {
                    "ok": fails == 0,
                    "file": args.file,
                    "hash": model.hash(),
                    "errors": [],
                    "asserts": [
                        {
                            "line": r["line"],
                            "text": r["text"],
                            "ok": r["ok"],
                            "actual": (
                                {"lhs": round(r["lhs"], 4), "rhs": round(r["rhs"], 4)}
                                if r["lhs"] is not None
                                else None
                            ),
                            "message": r["msg"],
                        }
                        for r in results
                    ],
                },
                ensure_ascii=False,
            )
        )
    else:
        print("%s  hash=%s" % (args.file, model.hash()))
        for r in results:
            mark = "PASS" if r["ok"] else "FAIL"
            line = "  [%s] line %3d  %s" % (mark, r["line"], r["text"])
            if r["lhs"] is not None:
                line += "   (%s vs %s)" % (_num(r["lhs"]), _num(r["rhs"]))
            if r["msg"]:
                line += "   # %s" % r["msg"]
            if r["err"]:
                line += "   ! %s" % r["err"]
            print(line)
        if not results:
            print("  （没有断言）")
    return 1 if fails else 0


def cmd_outline(args):
    if getattr(args, "backend", None):
        os.environ["FORMA_BACKEND"] = args.backend
    src = _read(args.file)
    model, ev = load_model(src, _base_dir(args.file))
    ev.check()
    if args.json:
        print(
            json.dumps(
                {
                    "format": "forma",
                    "version": "0.1",
                    "file": args.file,
                    "units": model.units,
                    "hash": model.hash(),
                    "params": [{"name": n, "value": v} for n, v in model.params()],
                    "features": [
                        {
                            "name": n,
                            "summary": node.summary(),
                            "size": [round(float(x), 3) for x in (node.bounds()[1] - node.bounds()[0])],
                            "bbox_min": [round(float(x), 3) for x in node.bounds()[0]],
                        }
                        for n, node in model.features()
                    ],
                    "asserts": [{"line": r["line"], "text": r["text"], "ok": r["ok"]} for r in model.asserts],
                    "roots": [n for n, _ in model.roots()],
                },
                ensure_ascii=False,
            )
        )
        return 0
    s = []
    s.append(
        "%s  forma 0.1  units=%s  tol=%s  hash=%s"
        % (args.file, model.units, _num(model.tol), model.hash())
    )
    params = model.params()
    s.append("# params (%d)" % len(params))
    for n, v in params:
        doc = model.docs.get(n)
        s.append("  %s = %s%s" % (n, _num(v), ("   # " + doc) if doc else ""))
    feats = model.features()
    s.append("# features (%d)" % len(feats))
    for n, node in feats:
        lo, hi = node.bounds()
        d = hi - lo
        doc = model.docs.get(n)
        s.append(
            "  %-10s %s   size=[%s, %s, %s]%s"
            % (n, node.summary(), _num(d[0]), _num(d[1]), _num(d[2]), ("   # " + doc) if doc else "")
        )
    n_asserts = sum(1 for st in model.program.stmts if isinstance(st, Assert))
    if n_asserts:
        s.append("# asserts (%d)" % n_asserts)
        for r in model.asserts:
            s.append("  line %-3d %s" % (r["line"], r["text"]))
    s.append("# roots: %s" % ", ".join(n for n, _ in model.roots()))
    if getattr(model, "imports", None):
        s.append("# imports (%d)" % len(model.imports))
        for alias, path, h in model.imports:
            s.append("  %-12s %s  @%s" % (alias, path, h[:8]))
    print("\n".join(s))
    return 0


def cmd_build(args):
    if getattr(args, "backend", None):
        os.environ["FORMA_BACKEND"] = args.backend
    src = _read(args.file)
    model, ev = load_model(src, _base_dir(args.file))
    results = ev.check()
    fails = [r for r in results if not r["ok"]]
    if fails and getattr(args, "require_pass", False):
        detail = "；".join("line %d: %s" % (r["line"], r["text"]) for r in fails[:3])
        raise FormaError(
            "有 %d 条断言未通过，已按 --require-pass 拒绝导出：%s" % (len(fails), detail),
            code="E_ASSERT",
            hint="修好模型，或去掉 --require-pass 明确接受当前几何",
        )
    if fails:
        print("警告：%d 条断言未通过，仍然导出（加 --require-pass 可拦截）" % len(fails), file=sys.stderr)
    roots = model.roots()
    if not roots:
        raise FormaError("模型里没有可输出的实体", code="E_EMPTY")
    os.makedirs(args.out, exist_ok=True)
    stem = os.path.splitext(os.path.basename(args.file))[0]
    formats = [f.strip() for f in args.formats.split(",") if f.strip()]
    only_assembly = getattr(args, "only_assembly", False)
    built = []
    for name, node in roots:
        base = stem if len(roots) == 1 else name
        m = model.mesh(node)
        built.append((base, m))
        if only_assembly:
            continue
        lo, hi = node.bounds()
        for f in formats:
            out.export(os.path.join(args.out, "%s.%s" % (base, f)), m, f, base)
        print(
            json.dumps(
                {
                    "part": name,
                    "volume": round(m["volume"], 3),
                    "vol_abs": round(m["vol_abs"], 3),
                    "area": round(m["area"], 3),
                    "triangles": int(len(m["T"])),
                    "res": round(m["res"], 4),
                    "backend": m.get("backend", "voxel"),
                    "genus": m.get("genus"),
                    "bbox": [[round(float(x), 3) for x in lo], [round(float(x), 3) for x in hi]],
                    "hash": model.hash(),
                }
            )
        )
    if getattr(args, "assembly", False) and len(built) >= 1:
        # 一个 3MF 里放多个 object：保留零件边界，也能整体预览
        path = os.path.join(args.out, "%s.3mf" % stem)
        with open(path, "wb") as fh:
            fh.write(out.three_mf_bytes_multi(built, name=stem))
        print(
            json.dumps(
                {"assembly": path, "objects": [b[0] for b in built], "total_triangles": sum(len(b[1]["T"]) for b in built)}
            )
        )
    return 0


def cmd_diff(args):
    ma, _ = load_model(_read(args.a), _base_dir(args.a))
    mb, _ = load_model(_read(args.b), _base_dir(args.b))
    items = []
    for n, va in ma.params():
        vb = mb.get(n)
        if isinstance(vb, float):
            if abs(va - vb) > 1e-12:
                items.append({"kind": "param", "name": n, "from": va, "to": vb})
        else:
            items.append({"kind": "param_removed", "name": n})
    for n, vb in mb.params():
        if ma.get(n) is None:
            items.append({"kind": "param_added", "name": n, "to": vb})
    for n, na in ma.features():
        nb = mb.get(n)
        if hasattr(nb, "sig"):
            if na.sig() != nb.sig():
                items.append({"kind": "feature", "name": n, "from": na.summary(), "to": nb.summary()})
        else:
            items.append({"kind": "feature_removed", "name": n})
    for n, _ in mb.features():
        if ma.get(n) is None:
            items.append({"kind": "feature_added", "name": n})
    if args.json:
        print(json.dumps({"changed": len(items), "diffs": items}, ensure_ascii=False))
    elif not items:
        print("两个模型的语义结构相同")
    else:
        for it in items:
            if it["kind"] == "param":
                print("[参数] %-6s %s -> %s" % (it["name"], _num(it["from"]), _num(it["to"])))
            elif it["kind"] == "feature":
                print("[特征] %-6s %s  =>  %s" % (it["name"], it["from"], it["to"]))
            else:
                print("[%s] %s" % (it["kind"], it["name"]))
    return 0


def cmd_spec(args):
    """输出面向 agent 的紧凑语言参考（这是 agent 唯一需要先读的文档）。"""
    if args.gbnf:
        sys.stdout.write(specmod.gbnf_text())
        return 0
    text = specmod.main_text()
    if args.json:
        print(json.dumps({"spec": text, "chars": len(text), "est_tokens": int(len(text) / 3.2)},
                         ensure_ascii=False))
    else:
        sys.stdout.write(text)
    return 0


def cmd_patch(args):
    src = _read(args.file)
    ops = []
    for s in args.set or []:
        name, val = editmod.parse_assignment(s)
        ops.append({"op": "set", "name": name, "value": val})
    if not ops:
        raise FormaError("patch 至少需要一个操作", code="E_ARG", hint="例如 --set T=8")
    new_src = editmod.apply_ops(src, ops)
    out = {"file": args.file, "changed": new_src != src}
    try:
        model, ev = load_model(new_src, _base_dir(args.file))
        results = ev.check() if not args.no_check else []
        out["check"] = {
            "ok": all(r["ok"] for r in results) if results else True,
            "asserts": [
                {"line": r["line"], "text": r["text"], "ok": r["ok"], "err": r["err"]} for r in results
            ],
        }
        out["hash"] = model.hash()
    except FormaError as e:
        out["check"] = {"ok": False, "error": str(e)}
    out["diff"] = "".join(difflib.unified_diff(src.splitlines(True), new_src.splitlines(True),
                                               fromfile="before", tofile="after"))
    if args.write:
        with open(args.file, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(new_src)
        out["written"] = args.file
    if args.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(out["diff"].rstrip())
        chk = out["check"]
        if chk.get("error"):
            print("\n求值失败: %s" % chk["error"])
        else:
            bad = [a for a in chk["asserts"] if not a["ok"]]
            print("\n断言: %s" % ("全部通过" if not bad else "%d 条失败" % len(bad)))
            for a in bad:
                print("  [FAIL] line %-3d %s" % (a["line"], a["text"]))
        if args.write:
            print("已写回 %s" % args.file)
        else:
            print("（未写回；加 --write 保存）")
    return 0 if out["check"].get("ok") else 1


def cmd_draw(args):
    if getattr(args, "backend", None):
        os.environ["FORMA_BACKEND"] = args.backend
    else:
        # 工程图依赖线框质量，而线框质量直接取决于网格质量：
        # 默认用 manifold 后端（有则用，无则回落 voxel）。
        from .backend import ManifoldBackend

        os.environ["FORMA_BACKEND"] = "manifold" if ManifoldBackend.available() else "voxel"
    src = _read(args.file)
    model, ev = load_model(src, _base_dir(args.file))
    ev.check()
    stem = os.path.splitext(os.path.basename(args.file))[0]
    base = args.output or os.path.join(args.out or ".", stem)
    base = os.path.splitext(base)[0]
    r = drawmod.draw_part(model, base, title=args.title, size=args.sheet,
                          section=args.section, frac=args.section_at, standard=args.standard)
    if args.json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        print("%s.svg  %s.png   比例=1:%s  视图=%s" % (base, base, _num(r["scale"]), "/".join(r["views"])))
    return 0


def cmd_pack(args):
    src = _read(args.file)
    out_path = args.output or os.path.splitext(args.file)[0] + ".fma"
    name = os.path.splitext(os.path.basename(out_path))[0]
    r = packmod.pack(src, out_path, name=name, geometry=not args.no_geometry,
                     thumb=not (args.no_geometry or args.no_thumb))
    if args.json:
        print(json.dumps({"file": r["file"], "hash": r["hash"], "members": r["members"]}, ensure_ascii=False))
    else:
        size = os.path.getsize(out_path)
        print("%s  (%d bytes)  hash=%s" % (out_path, size, r["hash"]))
        for m in r["members"]:
            print("  - %s" % m)
    return 0


def cmd_open(args):
    r = packmod.open_fma(args.file, args.out)
    if args.json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        print("%s  hash=%s" % (r["file"], r["hash"]))
        print("  缓存%s" % ("已重建（源码变化或缺失）" if r["rebuilt"] else "有效，直接复用"))
        for p in r["written"]:
            print("  -> %s" % p)
    return 0


def cmd_verify(args):
    r = packmod.verify(args.file)
    if args.json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        print("%s" % r["file"])
        print("  源码哈希一致: %s" % ("是" if r["source_matches"] else "否"))
        print("  语义哈希一致: %s" % ("是" if r.get("hash_matches") else "否"))
        for k, v in r["cache"].items():
            print("  %-14s %s" % (k, v))
        if r.get("error"):
            print("  错误: %s" % r["error"])
    return 0 if (r["ok"] and not r["stale_cache"]) else 1


def normalize(src):
    lines = [ln.rstrip() for ln in src.splitlines()]
    out, blank = [], 0
    for ln in lines:
        if not ln:
            blank += 1
            if blank > 1:
                continue
        else:
            blank = 0
        out.append(ln)
    return "\n".join(out).strip("\n") + "\n"


def cmd_fmt(args):
    src = _read(args.file)
    parse(src)
    text = normalize(src)
    if args.write:
        with open(args.file, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print("%s 已规范化" % args.file)
    else:
        sys.stdout.write(text)
    return 0


def main(argv=None):
    # Windows 控制台默认 GBK，强制 UTF-8 以免中文/Ø 等字符报错
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass
    p = argparse.ArgumentParser(prog="forma", description="Forma 0.1 —— 以程序表达几何的 CAD 格式（Python 参考实现）")
    sub = p.add_subparsers(dest="cmd")

    c = sub.add_parser("check", help="解析 + 求值 + 跑断言")
    c.add_argument("file")
    c.add_argument("--json", action="store_true")
    c.add_argument("--backend", default=None, help="auto / voxel / manifold")
    c.set_defaults(fn=cmd_check)

    o = sub.add_parser("outline", help="输出语义摘要")
    o.add_argument("file")
    o.add_argument("--json", action="store_true")
    o.add_argument("--backend", default=None, help="auto / voxel / manifold")
    o.set_defaults(fn=cmd_outline)

    b = sub.add_parser("build", help="导出网格")
    b.add_argument("file")
    b.add_argument("--out", default=".")
    b.add_argument("--formats", default="stl,3mf,png")
    b.add_argument("--backend", default=None, help="auto / voxel / manifold")
    b.add_argument("--assembly", action="store_true", help="把所有根实体写进一个多对象 3MF")
    b.add_argument("--only-assembly", action="store_true", help="只写多对象 3MF，不写单件文件")
    b.add_argument("--require-pass", action="store_true", help="断言不通过时拒绝导出（推荐用于交付）")
    b.set_defaults(fn=cmd_build)

    dr = sub.add_parser("draw", help="出工程图（三视图 + 尺寸 + 参数表 + 标题栏）")
    dr.add_argument("file")
    dr.add_argument("-o", "--output", default=None, help="输出主干路径，不含扩展名")
    dr.add_argument("--out", default=".", help="输出目录（未给 -o 时用）")
    dr.add_argument("--sheet", default="a3", choices=["a3", "a4"])
    dr.add_argument("--title", default=None)
    dr.add_argument("--section", default=None, choices=["front", "top", "right"],
                    help="把该视图画成剖视（默认从中间剖）")
    dr.add_argument("--section-at", dest="section_at", type=float, default=0.5,
                    help="剖切位置：沿视线方向的 0~1 比例，默认 0.5")
    dr.add_argument("--standard", default="gb", choices=["gb", "iso"],
                    help="制图规范：gb（默认，国标）或 iso")
    dr.add_argument("--backend", default=None)
    dr.add_argument("--json", action="store_true")
    dr.set_defaults(fn=cmd_draw)

    pa = sub.add_parser("patch", help="结构化编辑源码并校验（改参数用这个）")
    pa.add_argument("file")
    pa.add_argument("--set", action="append", metavar="NAME=VALUE", help="修改已存在的参数，可重复")
    pa.add_argument("--write", action="store_true", help="写回文件（默认只打印 diff）")
    pa.add_argument("--no-check", action="store_true", help="跳过断言")
    pa.add_argument("--json", action="store_true")
    pa.set_defaults(fn=cmd_patch)

    sp = sub.add_parser("spec", help="输出面向 agent 的语言速查（约 850 token）")
    sp.add_argument("--gbnf", action="store_true", help="输出约束解码文法（llama.cpp GBNF）")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_spec)

    d = sub.add_parser("diff", help="语义差异")
    d.add_argument("a")
    d.add_argument("b")
    d.add_argument("--json", action="store_true")
    d.set_defaults(fn=cmd_diff)

    k = sub.add_parser("pack", help="打包成 .fma（源码 + 可重建缓存）")
    k.add_argument("file")
    k.add_argument("-o", "--output", default=None)
    k.add_argument("--no-geometry", action="store_true", help="只存源码与语义摘要")
    k.add_argument("--no-thumb", action="store_true")
    k.add_argument("--json", action="store_true")
    k.set_defaults(fn=cmd_pack)

    o2 = sub.add_parser("open", help="展开 .fma，并在缓存过期时自愈重建")
    o2.add_argument("file")
    o2.add_argument("--out", default=None)
    o2.add_argument("--json", action="store_true")
    o2.set_defaults(fn=cmd_open)

    v = sub.add_parser("verify", help="校验 .fma 的源码哈希与缓存有效性")
    v.add_argument("file")
    v.add_argument("--json", action="store_true")
    v.set_defaults(fn=cmd_verify)

    f = sub.add_parser("fmt", help="规范化")
    f.add_argument("file")
    f.add_argument("--write", action="store_true")
    f.set_defaults(fn=cmd_fmt)

    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    try:
        return args.fn(args)
    except FormaError as e:
        print(str(e), file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        print("E_IO 文件不存在: %s" % e, file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
