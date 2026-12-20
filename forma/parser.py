# -*- coding: utf-8 -*-
"""Forma 0.1 前端（Python 参考实现）：词法 + Pratt 语法分析。

与 rust/src/lexer.rs、rust/src/parser.rs 逐条对应；两份实现必须给出相同 AST。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import FormaError

UNITS = {
    "mm": ("len", 1.0),
    "cm": ("len", 10.0),
    "m": ("len", 1000.0),
    "um": ("len", 0.001),
    "in": ("len", 25.4),
    "ft": ("len", 304.8),
    "deg": ("ang", 1.0),
    "rad": ("ang", 57.29577951308232),
}

OPS2 = ["**", "==", "!=", "<=", ">="]
OPS1 = ["+", "-", "*", "/", "%", "&", "<", ">", "=", ".", ",", "(", ")", "[", "]"]

# 绑定力 (left, right)，right <= left 表示右结合
BP = {
    "or": (1, 2),
    "and": (2, 3),
    "==": (3, 4),
    "!=": (3, 4),
    "<": (3, 4),
    "<=": (3, 4),
    ">": (3, 4),
    ">=": (3, 4),
    "&": (5, 6),
    "+": (6, 7),
    "-": (6, 7),
    "*": (8, 9),
    "/": (8, 9),
    "%": (8, 9),
    "**": (10, 10),
}
POSTFIX_BP = 12
UNARY_BP = 9

KEYWORDS = {"forma", "units", "res", "tol", "assert", "export", "import", "as", "and", "or", "not"}


# ---------------------------------------------------------------- 词法
@dataclass
class Tok:
    kind: str
    val: Any
    line: int
    col: int


def _is_separator(s: str) -> bool:
    """以 3 个以上分隔符开头（可带区块标题）的注释行，视为分隔线而非文档。"""
    t = s.strip()
    n = 0
    for ch in t:
        if ch in "-=*~_":
            n += 1
        else:
            break
    return n >= 3


class Lexer:
    def __init__(self, src: str):
        self.s = src
        self.i = 0
        self.n = len(src)
        self.line = 1
        self.col = 1
        self.toks: list[Tok] = []
        self.comments: dict[int, str] = {}
        self.code_lines: set[int] = set()

    def run(self) -> "Lexer":
        s, n = self.s, self.n
        while self.i < n:
            c = s[self.i]
            if c in " \t\r\ufeff":
                self._adv()
            elif c == "\n":
                self.toks.append(Tok("NL", "\n", self.line, self.col))
                self.i += 1
                self.line += 1
                self.col = 1
            elif c == "#":
                ln, col = self.line, self.col
                j = self.i + 1
                while j < n and s[j] != "\n":
                    j += 1
                text = s[self.i + 1 : j].strip()
                prev = self.comments.get(ln)
                self.comments[ln] = (prev + " " + text) if prev else text
                while self.i < j:
                    self._adv()
            elif c.isdigit() or (c == "." and self.i + 1 < n and s[self.i + 1].isdigit()):
                self._number()
            elif c.isalpha() or c == "_":
                self._ident()
            elif c in "\"'":
                self._string()
            else:
                self._op()
        self.toks.append(Tok("EOF", "", self.line, self.col))
        return self

    def _adv(self):
        self.i += 1
        self.col += 1

    def _number(self):
        s, n = self.s, self.n
        ln, col, st = self.line, self.col, self.i
        j = self.i
        while j < n and (s[j].isdigit() or s[j] == "_"):
            j += 1
        if j < n and s[j] == "." and j + 1 < n and s[j + 1].isdigit():
            j += 1
            while j < n and s[j].isdigit():
                j += 1
        if j < n and s[j] in "eE":
            k = j + 1
            if k < n and s[k] in "+-":
                k += 1
            if k < n and s[k].isdigit():
                j = k
                while j < n and s[j].isdigit():
                    j += 1
        text = s[st:j].replace("_", "")
        unit = None
        k = j
        while k < n and s[k].isalpha():
            k += 1
        if k > j:
            word = s[j:k]
            if word not in UNITS:
                raise FormaError(
                    "未知单位后缀 %r" % word, ln, col, hint="可用单位：mm cm m um in ft deg rad", code="E_UNIT"
                )
            unit = word
            j = k
        while self.i < j:
            self._adv()
        self._emit(Tok("NUM", (float(text), unit), ln, col))

    def _ident(self):
        s, n = self.s, self.n
        ln, col, st = self.line, self.col, self.i
        j = self.i
        while j < n and (s[j].isalnum() or s[j] == "_"):
            j += 1
        word = s[st:j]
        while self.i < j:
            self._adv()
        self._emit(Tok("ID", word, ln, col))

    def _string(self):
        s, n = self.s, self.n
        q, ln, col = s[self.i], self.line, self.col
        self._adv()
        st = self.i
        while self.i < n and s[self.i] != q:
            if s[self.i] == "\n":
                raise FormaError("字符串未闭合", ln, col, hint="补上结尾的 %s" % q)
            self._adv()
        if self.i >= n:
            raise FormaError("字符串未闭合", ln, col, hint="补上结尾的 %s" % q)
        text = s[st : self.i]
        self._adv()
        self._emit(Tok("STR", text, ln, col))

    def _op(self):
        s, ln, col = self.s, self.line, self.col
        for op in OPS2:
            if s.startswith(op, self.i):
                for _ in op:
                    self._adv()
                self._emit(Tok("OP", op, ln, col))
                return
        for op in OPS1:
            if s.startswith(op, self.i):
                self._adv()
                self._emit(Tok("OP", op, ln, col))
                return
        bad = s[self.i]
        hint = "检查是否用了全角标点（，：（））或中文引号" if ord(bad) > 127 else "删除该字符"
        raise FormaError("无法识别的字符 %r" % bad, ln, col, hint=hint)

    def _emit(self, t: Tok):
        self.toks.append(t)
        if t.kind != "NL":
            self.code_lines.add(t.line)


# ---------------------------------------------------------------- 语法树
@dataclass
class Num:
    v: float
    unit: str | None = None


@dataclass
class Str:
    v: str


@dataclass
class Name:
    id: str


@dataclass
class ListE:
    items: list


@dataclass
class Call:
    name: str
    args: list
    kws: list
    line: int = 0


@dataclass
class Meth:
    obj: Any
    name: str
    args: list
    kws: list
    line: int = 0


@dataclass
class Bin:
    op: str
    l: Any
    r: Any


@dataclass
class Un:
    op: str
    x: Any


@dataclass
class Bind:
    name: str
    expr: Any
    line: int
    doc: str | None = None
    trail: str | None = None


@dataclass
class Assert:
    cond: Any
    msg: str | None
    line: int


@dataclass
class Export:
    name: str
    msg: str | None
    line: int


@dataclass
class Import:
    path: str
    alias: str | None
    line: int


@dataclass
class Program:
    version: str = "0.1"
    units: str = "mm"
    res: float | None = None
    tol: float | None = None
    stmts: list = field(default_factory=list)


class Parser:
    def __init__(self, src: str):
        lx = Lexer(src).run()
        self.toks = lx.toks
        self.comments = lx.comments
        self.code_lines = lx.code_lines
        self.pos = 0
        self.depth = 0

    # -- 记号
    def peek(self, k: int = 0) -> Tok:
        return self.toks[min(self.pos + k, len(self.toks) - 1)]

    def bump(self) -> Tok:
        if self.depth > 0:
            self.skip_nl()
        t = self.toks[min(self.pos, len(self.toks) - 1)]
        self.pos += 1
        return t

    def skip_nl(self):
        while self.peek().kind == "NL":
            self.pos += 1

    def at_op(self, op: str) -> bool:
        t = self.peek()
        return t.kind == "OP" and t.val == op

    def at_id(self, w: str) -> bool:
        t = self.peek()
        return t.kind == "ID" and t.val == w

    def expect_op(self, op: str, why: str = ""):
        if self.at_op(op):
            return self.bump()
        t = self.peek()
        raise FormaError("期望 %r，实际是 %r" % (op, t.val if t.kind != "EOF" else "<文件结束>"), t.line, t.col, hint=why or None)

    def expect_id(self, why: str = "") -> str:
        t = self.bump()
        if t.kind != "ID":
            raise FormaError("期望标识符，实际是 %r" % (t.val,), t.line, t.col, hint=why or None)
        return t.val

    # -- 程序
    def parse(self) -> Program:
        self.skip_nl()
        prog = Program()
        if not self.at_id("forma"):
            t = self.peek()
            raise FormaError("文件必须以 'forma <版本>' 开头", t.line, t.col, hint="第一行写 forma 0.1")
        self.bump()
        v = self.bump()
        if v.kind != "NUM":
            raise FormaError("版本号必须是数字", v.line, v.col, hint="例如 forma 0.1")
        ver = "%g" % v.val[0]
        if ver not in ("0.1", "0"):
            raise FormaError("不支持的 Forma 版本 %s" % ver, v.line, v.col, hint="本实现仅支持 0.1", code="E_VERSION")
        self.end_stmt()

        while self.peek().kind != "EOF":
            self.skip_nl()
            if self.peek().kind == "EOF":
                break
            if self.at_id("units"):
                self.bump()
                u = self.expect_id("units 后跟 mm / cm / m / um / in / ft")
                if UNITS.get(u, ("",))[0] != "len":
                    raise FormaError("不支持的单位 %r" % u, code="E_UNIT", hint="取 mm / cm / m / um / in / ft")
                prog.units = u
                self.end_stmt()
                continue
            if self.at_id("res"):
                self.bump()
                t = self.bump()
                if t.kind != "NUM":
                    raise FormaError("res 后跟数值", t.line, t.col, hint="例如 res 0.5")
                prog.res = t.val[0]
                self.end_stmt()
                continue
            if self.at_id("tol"):
                self.bump()
                t = self.bump()
                if t.kind != "NUM":
                    raise FormaError("tol 后跟数值", t.line, t.col, hint="例如 tol 0.02")
                prog.tol = t.val[0]
                self.end_stmt()
                continue
            if self.at_id("assert"):
                ln = self.bump().line
                cond = self.expr(0)
                msg = None
                if self.at_op(","):
                    self.bump()
                    t = self.bump()
                    if t.kind != "STR":
                        raise FormaError("assert 的消息必须是字符串", t.line, t.col, hint='例如 assert x < 10, "说明"')
                    msg = t.val
                prog.stmts.append(Assert(cond, msg, ln))
                self.end_stmt()
                continue
            if self.at_id("export"):
                ln = self.bump().line
                name = self.expect_id("export 后跟零件名")
                msg = None
                if self.at_op(","):
                    self.bump()
                    t = self.bump()
                    if t.kind != "STR":
                        raise FormaError("export 的消息必须是字符串", t.line, t.col)
                    msg = t.val
                prog.stmts.append(Export(name, msg, ln))
                self.end_stmt()
                continue
            if self.at_id("import"):
                ln = self.bump().line
                t = self.bump()
                if t.kind != "STR":
                    raise FormaError(
                        "import 后跟文件路径字符串", t.line, t.col, hint='例如 import "parts/shaft.forma" as shaft'
                    )
                alias = None
                if self.at_id("as"):
                    self.bump()
                    alias = self.expect_id("as 后跟名字")
                prog.stmts.append(Import(t.val, alias, ln))
                self.end_stmt()
                continue
            t = self.peek()
            if t.kind == "ID" and self.peek(1).kind == "OP" and self.peek(1).val == "=":
                name = t.val
                self.bump()
                self.bump()
                e = self.expr(0)
                doc = self.doc_above(t.line)
                trail = self.comments.get(t.line)
                prog.stmts.append(Bind(name, e, t.line, doc, trail))
                self.end_stmt()
                continue
            if t.kind == "ID":
                raise FormaError(
                    "语句只能以 '名字 = 表达式' 开始，实际是 %r" % t.val,
                    t.line,
                    t.col,
                    hint="若是赋值请补上 '='；顶层不允许独立表达式",
                )
            raise FormaError("无法解析的语句", t.line, t.col, hint="删除该行或改成赋值语句")
        return prog

    def doc_above(self, line: int):
        parts = []
        l = line - 1
        while l >= 1:
            c = self.comments.get(l)
            if c is not None and l not in self.code_lines:
                if _is_separator(c):
                    break
                parts.insert(0, c)
                l -= 1
                continue
            break
        return " ".join(parts) if parts else None

    def end_stmt(self):
        t = self.peek()
        if t.kind == "EOF":
            return
        if t.kind == "NL":
            self.pos += 1
            return
        raise FormaError("一行只能有一条语句", t.line, t.col, hint="在 %r 之前换行" % (t.val,))

    # -- 表达式
    def expr(self, rbp: int = 0):
        t = self.bump()
        left = self.nud(t)
        while True:
            t = self.peek()
            if t.kind == "OP" and t.val == ".":
                if POSTFIX_BP <= rbp:
                    break
                self.bump()
                name = self.expect_id("点后必须是方法名")
                args, kws = self.args()
                left = Meth(left, name, args, kws, t.line)
                continue
            if (t.kind == "OP" or (t.kind == "ID" and t.val in ("and", "or"))) and t.val in BP:
                lbp, rbp2 = BP[t.val]
                if lbp <= rbp:
                    break
                self.bump()
                right = self.expr(rbp2)
                left = Bin(t.val, left, right)
                continue
            break
        return left

    def nud(self, t: Tok):
        if t.kind == "NUM":
            return Num(t.val[0], t.val[1])
        if t.kind == "STR":
            return Str(t.val)
        if t.kind == "ID":
            if t.val == "not":
                return Un("not", self.expr(2))
            if t.val in KEYWORDS:
                raise FormaError("关键字 %r 不能作表达式" % t.val, t.line, t.col, hint="换个变量名")
            if self.at_op("("):
                args, kws = self.args()
                return Call(t.val, args, kws, t.line)
            return Name(t.val)
        if t.kind == "OP":
            if t.val == "-":
                return Un("-", self.expr(UNARY_BP))
            if t.val == "+":
                return self.expr(UNARY_BP)
            if t.val == "(":
                self.depth += 1
                e = self.expr(0)
                self.depth -= 1
                self.expect_op(")", "括号未闭合")
                return e
            if t.val == "[":
                self.depth += 1
                items = []
                self.skip_nl()
                if not self.at_op("]"):
                    while True:
                        items.append(self.expr(0))
                        self.skip_nl()
                        if self.at_op(","):
                            self.bump()
                            self.skip_nl()
                            if self.at_op("]"):
                                break  # 允许尾随逗号
                        else:
                            break
                self.depth -= 1
                self.expect_op("]", "列表未闭合")
                return ListE(items)
        raise FormaError("此处不能出现 %r" % (t.val,), t.line, t.col, hint="检查是否少了逗号、括号或运算符")

    def args(self):
        self.expect_op("(", "函数调用需要括号")
        self.depth += 1
        args, kws = [], []
        self.skip_nl()
        if not self.at_op(")"):
            while True:
                is_kw = self.peek().kind == "ID" and self.peek(1).kind == "OP" and self.peek(1).val == "="
                if is_kw:
                    k = self.expect_id("关键字参数")
                    self.bump()
                    if any(kk == k for kk, _ in kws):
                        raise FormaError("重复的关键字参数 %r" % k, code="E_ARG")
                    kws.append((k, self.expr(0)))
                else:
                    args.append(self.expr(0))
                self.skip_nl()
                if self.at_op(","):
                    self.bump()
                    self.skip_nl()
                    if self.at_op(")"):
                        break  # 允许尾随逗号
                    continue
                break
        self.depth -= 1
        self.expect_op(")", "括号未闭合")
        return args, kws


def parse(src: str) -> Program:
    return Parser(src).parse()


def parse_file(path: str) -> Program:
    with open(path, "r", encoding="utf-8") as fh:
        return parse(fh.read())
