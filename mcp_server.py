#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Forma MCP 服务器（stdio，零依赖）。

把 SPEC §10 的工具契约暴露成 agent 可调用的 MCP 工具：

    forma_outline   读：拿摘要（最省 token 的入口）
    forma_check     验：跑断言，拿 PASS/FAIL 与结构化错误
    forma_patch     改：结构化编辑源码，返回新源码 + diff + 校验  ★核心
    forma_diff      比：两个版本的语义差异
    forma_build     出：导出 STL/3MF/OBJ/PNG，返回度量
    forma_render    看：返回三视图 PNG（图像内容块）

协议：JSON-RPC 2.0 over stdio，一行一条消息；stdout 只放协议数据，日志走 stderr。
"""

from __future__ import annotations

import base64
import difflib
import json
import os
import re
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import forma  # noqa: E402
from forma import out as outmod  # noqa: E402
from forma import pack as packmod  # noqa: E402
from forma.errors import FormaError  # noqa: E402
from forma.eval import Evaluator  # noqa: E402
from forma.parser import parse  # noqa: E402

SERVER_INFO = {"name": "forma", "version": forma.__version__}
DEFAULT_PROTOCOL = "2024-11-05"


def log(*a):
    print("[forma-mcp]", *a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- 工具实现
def _load(args):
    """按 source / path 取源码，支持 .forma 与 .fma。"""
    if "source" in args and args["source"]:
        return args["source"], args.get("name", "<inline>")
    path = args.get("path")
    if not path:
        raise FormaError("需要 source 或 path", code="E_ARG", hint="传 source（源码文本）或 path（.forma/.fma 路径）")
    return packmod.read_source(path), path


def _model(src):
    prog = parse(src)
    ev = Evaluator(prog)
    model = ev.run()
    return model, ev


def _safe_stem(name: str) -> str:
    """把文件名净化成安全的输出主干（内联源码没有文件名）。"""
    stem = os.path.splitext(os.path.basename(name or ""))[0]
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("_.")
    return stem or "part"


def tool_outline(args):
    src, name = _load(args)
    model, ev = _model(src)
    ev.check()
    return {
        "file": name,
        "hash": model.hash(),
        "units": model.units,
        "params": [{"name": n, "value": v, "doc": model.docs.get(n)} for n, v in model.params()],
        "features": [
            {
                "name": n,
                "summary": node.summary(),
                "size": [round(float(x), 3) for x in (node.bounds()[1] - node.bounds()[0])],
            }
            for n, node in model.features()
        ],
        "asserts": [{"line": r["line"], "text": r["text"], "ok": r["ok"]} for r in ev.model.asserts],
        "roots": [n for n, _ in model.roots()],
    }


def tool_check(args):
    src, name = _load(args)
    model, ev = _model(src)
    results = ev.check()
    fails = sum(1 for r in results if not r["ok"])
    return {
        "ok": fails == 0,
        "file": name,
        "hash": model.hash(),
        "asserts": [
            {
                "line": r["line"],
                "text": r["text"],
                "ok": r["ok"],
                "actual": ({"lhs": round(r["lhs"], 4), "rhs": round(r["rhs"], 4)} if r["lhs"] is not None else None),
                "message": r["msg"],
                "error": r["err"],
            }
            for r in results
        ],
        "failed": fails,
    }


def tool_diff(args):
    sa, na = _load({"source": args.get("a_source"), "path": args.get("a_path"), "name": "a"})
    sb, nb = _load({"source": args.get("b_source"), "path": args.get("b_path"), "name": "b"})
    ma, _ = _model(sa)
    mb, _ = _model(sb)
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
    for n, na_ in ma.features():
        nb_ = mb.get(n)
        if hasattr(nb_, "sig"):
            if na_.sig() != nb_.sig():
                items.append({"kind": "feature", "name": n, "from": na_.summary(), "to": nb_.summary()})
        else:
            items.append({"kind": "feature_removed", "name": n})
    for n, _ in mb.features():
        if ma.get(n) is None:
            items.append({"kind": "feature_added", "name": n})
    return {"changed": len(items), "diffs": items, "hash_a": ma.hash(), "hash_b": mb.hash()}


# ---------------------------------------------------------------- patch
def _fmt_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return ("%d" % v) if float(v).is_integer() else repr(float(v))
    return str(v)


def _apply_ops(src: str, ops: list) -> str:
    lines = src.splitlines()
    for op in ops:
        kind = op.get("op")
        if kind == "set":
            name = op.get("name")
            if not name:
                raise FormaError("set 需要 name", code="E_ARG", hint='{"op":"set","name":"T","value":8}')
            hits = [i for i, ln in enumerate(lines) if ln.split("=")[0].strip() == name and "=" in ln and not ln.strip().startswith("#")]
            if len(hits) != 1:
                raise FormaError(
                    "没有找到唯一的赋值语句 %r（命中 %d 处）" % (name, len(hits)),
                    code="E_PATCH",
                    hint="只能改已存在的参数名；新增请用 append",
                )
            i = hits[0]
            indent = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
            trail = ""
            if "#" in lines[i]:
                trail = "   " + lines[i][lines[i].index("#") :]
            lines[i] = "%s%s = %s%s" % (indent, name, _fmt_value(op.get("value")), trail)
        elif kind == "append":
            text = (op.get("text") or "").rstrip("\n")
            if not text:
                raise FormaError("append 需要 text", code="E_ARG")
            lines.append(text)
        elif kind == "replace":
            find = op.get("find")
            new = op.get("with", "")
            if not find:
                raise FormaError("replace 需要 find", code="E_ARG")
            joined = "\n".join(lines)
            cnt = joined.count(find)
            if cnt != 1:
                raise FormaError(
                    "replace 的 find 命中 %d 处（要求恰好 1 处）" % cnt,
                    code="E_PATCH",
                    hint="把 find 写得更具体，或改用 set 改参数值",
                )
            lines = joined.replace(find, new).splitlines()
        elif kind == "delete":
            name = op.get("name")
            hits = [i for i, ln in enumerate(lines) if ln.split("=")[0].strip() == name and "=" in ln]
            if len(hits) != 1:
                raise FormaError("delete 找不到唯一的 %r" % name, code="E_PATCH")
            del lines[hits[0]]
        else:
            raise FormaError("未知 op %r" % kind, code="E_ARG", hint="可用：set / append / replace / delete")
    return "\n".join(lines) + ("\n" if not "\n".join(lines).endswith("\n") else "")


def tool_patch(args):
    src, name = _load(args)
    ops = args.get("ops") or []
    if not ops:
        raise FormaError("patch 需要 ops", code="E_ARG", hint='ops=[{"op":"set","name":"T","value":8}]')
    new_src = _apply_ops(src, ops)
    result = {"file": name, "source": new_src}
    # 语法/语义校验：失败也要把新源码与错误一起返回，agent 才能修
    try:
        model, ev = _model(new_src)
        results = ev.check() if args.get("check", True) else []
        result["check"] = {
            "ok": all(r["ok"] for r in results) if results else True,
            "asserts": [{"line": r["line"], "text": r["text"], "ok": r["ok"]} for r in results],
        }
        result["hash"] = model.hash()
        result["changed_lines"] = sum(
            1 for a, b in zip(src.splitlines(), new_src.splitlines()) if a != b
        ) + abs(len(src.splitlines()) - len(new_src.splitlines()))
    except FormaError as e:
        result["check"] = {"ok": False, "error": e.to_dict() if hasattr(e, "to_dict") else str(e)}
    result["diff"] = "".join(
        difflib.unified_diff(src.splitlines(True), new_src.splitlines(True), fromfile="before", tofile="after")
    )
    return result


def tool_build(args):
    src, name = _load(args)
    model, ev = _model(src)
    ev.check()
    formats = [f.strip() for f in (args.get("formats") or "3mf").split(",") if f.strip()]
    outdir = args.get("out") or os.path.join(HERE, "out")
    os.makedirs(outdir, exist_ok=True)
    node = model.root()
    m = model.mesh(node)
    stem = _safe_stem(name)
    files = []
    for f in formats:
        p = os.path.join(outdir, "%s.%s" % (stem, f))
        outmod.export(p, m, f, stem)
        files.append(p)
    lo, hi = node.bounds()
    return {
        "files": files,
        "metrics": {
            "volume": round(m["volume"], 3),
            "area": round(m["area"], 3),
            "triangles": int(len(m["T"])),
            "res": round(m["res"], 4),
            "backend": m.get("backend", "voxel"),
            "genus": m.get("genus"),
            "bbox": [[round(float(x), 3) for x in lo], [round(float(x), 3) for x in hi]],
        },
        "hash": model.hash(),
    }


def tool_render(args):
    src, name = _load(args)
    model, ev = _model(src)
    m = model.mesh(model.root())
    png = outmod.png_bytes(m, int(args.get("size") or 420))
    return {
        "__image__": base64.b64encode(png).decode("ascii"),
        "text": "三视图（iso / front / top） %.1f mm³, %d 面" % (m["volume"], len(m["T"])),
    }


# ---------------------------------------------------------------- 工具表
TOOLS = [
    {
        "name": "forma_outline",
        "description": "读取零件的最小摘要：参数、特征、断言、根实体。改模型前先调用它，比读全文省一个数量级。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "Forma 源码文本"},
                "path": {"type": "string", "description": ".forma 或 .fma 路径（与 source 二选一）"},
            },
        },
        "fn": tool_outline,
    },
    {
        "name": "forma_check",
        "description": "解析 + 求值 + 跑断言，返回 PASS/FAIL、实测值与结构化错误（含 code/line/hint）。写完模型必须调用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "path": {"type": "string"},
            },
        },
        "fn": tool_check,
    },
    {
        "name": "forma_patch",
        "description": "对源码做结构化编辑并校验：set 改参数、append 加语句/断言、replace 文本替换、delete 删赋值。返回新源码、unified diff、check 结果。改模型优先用它，不要整份重写。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "path": {"type": "string"},
                "ops": {
                    "type": "array",
                    "description": '操作列表，例如 [{"op":"set","name":"T","value":8}]',
                    "items": {"type": "object"},
                },
                "check": {"type": "boolean", "description": "是否顺带跑断言，默认 true"},
            },
            "required": ["ops"],
        },
        "fn": tool_patch,
    },
    {
        "name": "forma_diff",
        "description": "比较两份源码的语义差异（参数值 / 特征结构增删改），不是文本 diff。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "a_source": {"type": "string"},
                "a_path": {"type": "string"},
                "b_source": {"type": "string"},
                "b_path": {"type": "string"},
            },
        },
        "fn": tool_diff,
    },
    {
        "name": "forma_build",
        "description": "导出网格并返回度量（体积/面积/面数/res/backend/genus/包围盒）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "path": {"type": "string"},
                "formats": {"type": "string", "description": "逗号分隔：3mf,stl,obj,png，默认 3mf"},
                "out": {"type": "string", "description": "输出目录"},
            },
        },
        "fn": tool_build,
    },
    {
        "name": "forma_render",
        "description": "渲染三视图并直接返回 PNG 图像（iso/front/top），用于目视核对形状。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "path": {"type": "string"},
                "size": {"type": "integer", "description": "单视图边长像素，默认 420"},
            },
        },
        "fn": tool_render,
    },
]

TOOL_MAP = {t["name"]: t for t in TOOLS}


# ---------------------------------------------------------------- 协议
def _ok(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _err(mid, code, message, data=None):
    e = {"code": code, "message": message}
    if data is not None:
        e["data"] = data
    return {"jsonrpc": "2.0", "id": mid, "error": e}


def _content(payload):
    """把 Python 结果变成 MCP content 块；图像单独成块。"""
    if isinstance(payload, dict) and "__image__" in payload:
        return [
            {"type": "text", "text": payload.get("text", "")},
            {"type": "image", "data": payload["__image__"], "mimeType": "image/png"},
        ]
    return [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=1)}]


def handle(msg):
    method = msg.get("method")
    mid = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        client_pv = params.get("protocolVersion") or DEFAULT_PROTOCOL
        pv = client_pv if client_pv in ("2024-11-05", "2025-03-26", "2025-06-18") else DEFAULT_PROTOCOL
        return _ok(mid, {
            "protocolVersion": pv,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": "Forma：以程序表达几何的 CAD。读用 forma_outline，改用 forma_patch，验用 forma_check。",
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return _ok(mid, {})
    if method == "tools/list":
        return _ok(mid, {
            "tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]} for t in TOOLS]
        })
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        tool = TOOL_MAP.get(name)
        if tool is None:
            return _err(mid, -32602, "未知工具 %r" % name, {"available": list(TOOL_MAP)})
        try:
            payload = tool["fn"](args)
            return _ok(mid, {"content": _content(payload), "isError": False})
        except FormaError as e:
            return _ok(mid, {
                "content": [{"type": "text", "text": json.dumps(
                    {"error": e.to_dict() if hasattr(e, "to_dict") else str(e)}, ensure_ascii=False)}],
                "isError": True,
            })
        except Exception as e:  # noqa: BLE001
            log("工具异常", name, traceback.format_exc())
            return _ok(mid, {
                "content": [{"type": "text", "text": json.dumps({"error": "%s: %s" % (type(e).__name__, e)}, ensure_ascii=False)}],
                "isError": True,
            })
    return _err(mid, -32601, "不支持的方法 %r" % method)


def main():
    log("起服务", SERVER_INFO)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            sys.stdout.write(json.dumps(_err(None, -32700, "解析失败: %s" % e)) + "\n")
            sys.stdout.flush()
            continue
        try:
            resp = handle(msg)
        except Exception:  # noqa: BLE001
            log(traceback.format_exc())
            resp = _err(msg.get("id"), -32603, "内部错误")
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
