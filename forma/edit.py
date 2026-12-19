# -*- coding: utf-8 -*-
"""结构化编辑：把"改一个参数"做成带校验的原子操作。

CLI（`forma patch`）与 MCP（`forma_patch`）共用这一份实现，避免两套行为。
"""

from __future__ import annotations

from .errors import FormaError


def _fmt_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return ("%d" % v) if float(v).is_integer() else repr(float(v))
    return str(v)


def apply_ops(src: str, ops: list) -> str:
    """按 ops 改写源码；只做**文本级**最小改动，保留缩进与行尾注释。"""
    lines = src.splitlines()
    for op in ops:
        kind = op.get("op")
        if kind == "set":
            name = op.get("name")
            if not name:
                raise FormaError("set 需要 name", code="E_ARG", hint='{"op":"set","name":"T","value":8}')
            hits = [
                i
                for i, ln in enumerate(lines)
                if "=" in ln and not ln.strip().startswith("#") and ln.split("=")[0].strip() == name
            ]
            if len(hits) != 1:
                raise FormaError(
                    "没有找到唯一的赋值语句 %r（命中 %d 处）" % (name, len(hits)),
                    code="E_PATCH",
                    hint="只能改已存在的参数名；新增请用 append",
                )
            i = hits[0]
            orig = lines[i]
            indent = orig[: len(orig) - len(orig.lstrip())]
            lhs, _, rhs = orig.partition("=")
            gap = lhs[len(indent) + len(name) :]  # 保留 "T  =" 里的对齐空格
            lead = rhs[: len(rhs) - len(rhs.lstrip())]
            trail = ""
            if "#" in rhs:
                trail = "   " + rhs[rhs.index("#") :]
            lines[i] = "%s%s%s=%s%s%s" % (indent, name, gap, lead, _fmt_value(op.get("value")), trail)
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
            hits = [
                i
                for i, ln in enumerate(lines)
                if "=" in ln and ln.split("=")[0].strip() == name
            ]
            if len(hits) != 1:
                raise FormaError("delete 找不到唯一的 %r" % name, code="E_PATCH")
            del lines[hits[0]]
        else:
            raise FormaError("未知 op %r" % kind, code="E_ARG", hint="可用：set / append / replace / delete")
    out = "\n".join(lines)
    return out if out.endswith("\n") else out + "\n"


def parse_assignment(text: str):
    """把 `T=8` 解析成 ("T", 8.0)；不是数字就原样当字符串。"""
    if "=" not in text:
        raise FormaError("--set 需要 NAME=VALUE", code="E_ARG", hint="例如 --set T=8")
    name, _, raw = text.partition("=")
    name = name.strip()
    raw = raw.strip()
    if not name:
        raise FormaError("--set 缺少参数名", code="E_ARG")
    try:
        val = float(raw)
    except ValueError:
        val = raw
    return name, val
