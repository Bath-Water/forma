# -*- coding: utf-8 -*-
"""求值器：语法树 → 语义模型（参数 / 特征 / 断言）。

与 rust/src/eval.rs 对齐：同样的内置函数、同样的错误码与 hint。
"""

from __future__ import annotations

import difflib
import hashlib
import math
import os

import numpy as np

from . import frames, sdf
from .errors import FormaError
from .parser import UNITS, Assert, Bind, Bin, Call, Export, Import, ListE, Meth, Name, Num, Str, Un, parse

REQUIRED = object()
N_PROFILE = 64

# 命名配合的多余量（mm，直径差）：(基础值, 每 mm 公称尺寸的增量)
# 参考 FDM 实测经验：打印机误差随尺寸增长，所以按尺寸给一点线性项。
FITS = {
    "press": (-0.02, 0.000),   # 过盈（孔比轴小）
    "snug": (0.06, 0.001),     # 手压入
    "slip": (0.15, 0.002),     # 手能滑动
    "loose": (0.40, 0.004),    # 明显松动
    "magnet": (0.15, 0.002),   # 磁铁沉孔
}


# ---------------------------------------------------------------- 值
def type_name(v):
    if isinstance(v, sdf.Node):
        return "实体(Solid)"
    if isinstance(v, list):
        return "列表/向量"
    if isinstance(v, str):
        return "字符串"
    if isinstance(v, bool):
        return "布尔值"
    if isinstance(v, (int, float)):
        return "数值"
    return "空"


def as_num(v, line=0):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise FormaError("这里需要数值，收到 %s" % type_name(v), line, code="E_TYPE", hint="尺寸写成数字或参数名，例如 40 或 L/2")
    return float(v)


def as_solid(v, line=0):
    if isinstance(v, sdf.Node):
        return v
    raise FormaError(
        "这里需要实体，收到 %s" % type_name(v), line, code="E_TYPE", hint="实体来自 box/cyl/prism/revolve 或以它们为基础的 + - &"
    )


def as_bool(v, line=0):
    if isinstance(v, bool):
        return v
    raise FormaError("这里需要条件（布尔值），收到 %s" % type_name(v), line, code="E_TYPE", hint="断言里用比较或 near(a, b, rel=…)")


def as_nums(v, line=0):
    if isinstance(v, list):
        return [as_num(x, line) for x in v]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return [float(v)]
    raise FormaError("这里需要向量，收到 %s" % type_name(v), line, code="E_TYPE", hint="写成 [x, y, z]")


def as_vec3(v, line=0):
    a = as_nums(v, line)
    if len(a) != 3:
        raise FormaError("需要 3 个分量，收到 %d 个" % len(a), line, code="E_TYPE", hint="写成 [x, y, z]")
    return a


def as_pts(v, line=0):
    if not isinstance(v, list):
        raise FormaError("轮廓必须是点列表", line, code="E_TYPE", hint="写成 [[0,0], [10,0], [10,5]]")
    out = []
    for it in v:
        p = as_nums(it, line)
        if len(p) != 2:
            raise FormaError("轮廓点必须是 [x, y]", line, code="E_TYPE", hint="写成 [[0,0], [10,0], [10,5]]")
        out.append([p[0], p[1]])
    return out


# ---------------------------------------------------------------- 参数绑定
class Spec:
    def __init__(self, name, default=REQUIRED):
        self.name = name
        self.default = default


REQ = REQUIRED


def bind(fname, args, kws, spec, line):
    names = [s.name for s in spec]
    if len(args) > len(spec):
        raise FormaError(
            "%s() 最多接受 %d 个位置参数，收到 %d 个" % (fname, len(spec), len(args)),
            line,
            code="E_ARITY",
            hint="可用参数：%s" % ", ".join(names),
        )
    got = {}
    for n, v in zip(names, args):
        got[n] = v
    for k, v in kws:
        if k not in names:
            close = difflib.get_close_matches(k, names, n=1, cutoff=0.5)
            raise FormaError(
                "%s() 没有参数 %r" % (fname, k), line, code="E_ARG",
                hint=("是不是 %r？" % close[0]) if close else "可用参数：%s" % ", ".join(names),
            )
        if k in got:
            raise FormaError("%s() 的 %r 被重复赋值" % (fname, k), line, code="E_ARG")
        got[k] = v
    missing = [s.name for s in spec if s.name not in got and s.default is REQUIRED]
    if missing:
        raise FormaError(
            "%s() 缺少参数：%s" % (fname, ", ".join(missing)), line, code="E_ARITY",
            hint="写成 %s(%s)" % (fname, ", ".join("%s=..." % n for n in names)),
        )
    for s in spec:
        if s.name not in got:
            got[s.name] = s.default
    return got


# ---------------------------------------------------------------- 模型
class Model:
    def __init__(self, program):
        self.program = program
        self.units = program.units if program.units in UNITS else "mm"
        self.tol = program.tol if program.tol is not None else 0.02
        self.values = []          # [(name, value)]
        self.docs = {}
        self.asserts = []
        self.exports = []
        self.tags = {}
        self._cache = {}
        self.imports = []      # [(alias, 相对路径, 模块 hash)]

    def get(self, name):
        for n, v in self.values:
            if n == name:
                return v
        return None

    def params(self):
        return [(n, v) for n, v in self.values if isinstance(v, float)]

    def features(self):
        return [(n, v) for n, v in self.values if isinstance(v, sdf.Node)]

    def roots(self):
        if self.exports:
            return [(n, self.get(n)) for n in self.exports if isinstance(self.get(n), sdf.Node)]
        f = self.features()
        return f[-1:] if f else []

    def root(self):
        r = self.roots()
        if not r:
            raise FormaError("模型里没有可输出的实体", code="E_EMPTY")
        return r[-1][1]

    def hash(self):
        parts = ["forma/0.1", "units=%s" % self.units]
        for alias, path, h in self.imports:
            parts.append("import %s=%s@%s" % (alias, path, h))
        for n, v in self.values:
            if isinstance(v, sdf.Node):
                parts.append("%s=%s" % (n, v.sig()))
            elif isinstance(v, float):
                parts.append("%s=%r" % (n, v))
        return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]

    def mesh(self, node=None):
        from . import mesh as meshmod

        node = node or self.root()
        key = (node.sig(), self.program.res)
        if key not in self._cache:
            self._cache[key] = meshmod.build(node, self.program.res, self.tol)
        return self._cache[key]


# ---------------------------------------------------------------- 求值
class Evaluator:
    def __init__(self, program, base_dir=None, stack=None):
        self.program = program
        self.model = Model(program)
        self.env = {"pi": math.pi, "e": math.e}
        self.uf = UNITS[self.model.units][1]
        self.funcs = _build_funcs(self)
        self.methods = _build_methods()
        self.base_dir = base_dir
        self.stack = set(stack or ())

    def run(self):
        for st in self.program.stmts:
            if isinstance(st, Bind):
                if st.name in self.env:
                    raise FormaError("名字 %r 重复定义" % st.name, st.line, code="E_NAME", hint="改名或删除前一处定义")
                v = self.ev(st.expr)
                self.env[st.name] = v
                self.model.values.append((st.name, v))
                if st.doc:
                    self.model.docs[st.name] = st.doc
            elif isinstance(st, Import):
                self._do_import(st)
            elif isinstance(st, Export):
                if st.name not in self.env:
                    raise FormaError("export 引用了未定义的名字 %r" % st.name, st.line, code="E_NAME", hint="先写 %s = ..." % st.name)
                self.model.exports.append(st.name)
        return self.model

    # -- import：只带进几何，不带进参数（封装）
    def _do_import(self, st: Import):
        if not self.base_dir:
            raise FormaError(
                "import 需要文件上下文", st.line, code="E_IMPORT",
                hint="从文件加载（forma check xxx.forma）或传入 base_dir；内联源码无法确定相对路径",
            )
        target = st.path if os.path.isabs(st.path) else os.path.join(self.base_dir, st.path)
        ap = os.path.abspath(target)
        if ap in self.stack:
            raise FormaError(
                "循环 import：%s" % st.path, st.line, code="E_IMPORT", hint="检查两个文件是否互相 import"
            )
        if not os.path.exists(ap):
            raise FormaError(
                "找不到被 import 的文件 %s" % st.path, st.line, code="E_IMPORT",
                hint="路径相对当前文件所在目录：%s" % self.base_dir,
            )
        with open(ap, "r", encoding="utf-8") as fh:
            src = fh.read()
        prog = parse(src)
        mod = Evaluator(prog, base_dir=os.path.dirname(ap), stack=self.stack | {ap}).run()
        # 只把**显式 export** 的零件带出来：没有 export 的文件不该被静默导入
        roots = [(n, mod.get(n)) for n in mod.exports if isinstance(mod.get(n), sdf.Node)]
        if not roots:
            raise FormaError(
                "被 import 的文件没有任何 export：%s" % st.path, st.line, code="E_IMPORT",
                hint="在被引用文件里写 export 零件名",
            )
        alias = st.alias or os.path.splitext(os.path.basename(ap))[0]
        if len(roots) == 1:
            bound = [(alias, roots[0][1])]
            names = [alias]
        else:
            # 多个导出：绑定成 别名_零件名，避免覆盖
            bound = [("%s_%s" % (alias, rn), node) for rn, node in roots]
            names = [k for k, _ in bound]
        for key, node in bound:
            self.env[key] = node
            self.model.values.append((key, node))
        self.model.imports.append((alias, st.path, mod.hash()))
        for key in names:
            self.model.docs.setdefault(key, "import %s" % st.path)

    def check(self):
        out = []
        for st in self.program.stmts:
            if not isinstance(st, Assert):
                continue
            r = {"line": st.line, "text": unparse(st.cond), "ok": False, "msg": st.msg, "lhs": None, "rhs": None, "err": None}
            try:
                r["ok"] = as_bool(self.ev(st.cond), st.line)
            except FormaError as e:
                r["err"] = str(e)
            if isinstance(st.cond, Bin) and st.cond.op in ("<", "<=", ">", ">=", "==", "!="):
                try:
                    a, b = self.ev(st.cond.l), self.ev(st.cond.r)
                    if isinstance(a, float) and isinstance(b, float):
                        r["lhs"], r["rhs"] = a, b
                except FormaError:
                    pass
            out.append(r)
        self.model.asserts = out
        return out

    # -- 表达式
    def ev(self, e):
        if isinstance(e, Num):
            if e.unit is None:
                return float(e.v)
            kind, k = UNITS[e.unit]
            return float(e.v) * (k / self.uf if kind == "len" else k)
        if isinstance(e, Str):
            return e.v
        if isinstance(e, ListE):
            return [self.ev(x) for x in e.items]
        if isinstance(e, Name):
            if e.id in self.env:
                return self.env[e.id]
            close = difflib.get_close_matches(e.id, list(self.env), n=1, cutoff=0.5)
            raise FormaError(
                "未定义的名字 %r" % e.id, code="E_NAME",
                hint=("是不是 %r？" % close[0]) if close else "先用 名字 = 表达式 定义它",
            )
        if isinstance(e, Un):
            v = self.ev(e.x)
            if e.op == "not":
                return not as_bool(v)
            if e.op == "+":
                return v
            return -as_num(v)
        if isinstance(e, Bin):
            return self.binop(e)
        if isinstance(e, Call):
            fn = self.funcs.get(e.name)
            if fn is None:
                close = difflib.get_close_matches(e.name, list(self.funcs), n=1, cutoff=0.5)
                raise FormaError(
                    "未知函数 %r" % e.name, e.line, code="E_FUNC",
                    hint=("是不是 %r？" % close[0]) if close else "可用函数见 SPEC.md 第 5 节",
                )
            return fn([self.ev(a) for a in e.args], [(k, self.ev(v)) for k, v in e.kws], e.line)
        if isinstance(e, Meth):
            obj = self.ev(e.obj)
            m = self.methods.get(e.name)
            if m is None:
                close = difflib.get_close_matches(e.name, list(self.methods), n=1, cutoff=0.5)
                raise FormaError(
                    "实体没有方法 %r" % e.name, e.line, code="E_METHOD",
                    hint=("是不是 .%s()？" % close[0]) if close else "可用方法：%s" % ", ".join(sorted(self.methods)),
                )
            return m(obj, [self.ev(a) for a in e.args], [(k, self.ev(v)) for k, v in e.kws], e.line)
        raise FormaError("无法求值的表达式", code="E_EVAL")

    def binop(self, e: Bin):
        if e.op == "and":
            return as_bool(self.ev(e.l)) and as_bool(self.ev(e.r))
        if e.op == "or":
            return as_bool(self.ev(e.l)) or as_bool(self.ev(e.r))
        l, r = self.ev(e.l), self.ev(e.r)
        op = e.op
        if op in ("==", "!=", "<", "<=", ">", ">="):
            if isinstance(l, bool) or isinstance(r, bool):
                if op == "==":
                    return l == r
                if op == "!=":
                    return l != r
                raise FormaError("布尔值只支持 ==", code="E_TYPE")
            if isinstance(l, str) or isinstance(r, str):
                if op == "==":
                    return l == r
                if op == "!=":
                    return l != r
                raise FormaError("字符串只支持 == 和 !=", code="E_TYPE")
            a, b = as_num(l), as_num(r)
            return {
                "==": a == b, "!=": a != b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b,
            }[op]
        if op in ("+", "-", "&"):
            if isinstance(l, sdf.Node) and isinstance(r, sdf.Node):
                if op == "+":
                    left = l.items if isinstance(l, sdf.Union) else [l]
                    right = r.items if isinstance(r, sdf.Union) else [r]
                    return sdf.Union(list(left) + list(right))
                if op == "-":
                    return sdf.Diff(l, r)
                return sdf.Inter(l, r)
            if isinstance(l, sdf.Node) or isinstance(r, sdf.Node):
                raise FormaError(
                    "%s 两侧必须都是实体（收到 %s 和 %s）" % (op, type_name(l), type_name(r)), code="E_TYPE",
                    hint="实体与数值的运算请用 offset(s, d) / shell(s, t) / 基元参数",
                )
            if isinstance(l, list) or isinstance(r, list):
                a, b = as_nums(l), as_nums(r)
                if len(a) != len(b):
                    raise FormaError("向量长度不一致：%d vs %d" % (len(a), len(b)), code="E_TYPE")
                return [x + y if op == "+" else x - y for x, y in zip(a, b)]
            a, b = as_num(l), as_num(r)
            return a + b if op == "+" else a - b
        if op == "*":
            if isinstance(l, list):
                return [x * as_num(r) for x in as_nums(l)]
            if isinstance(r, list):
                return [x * as_num(l) for x in as_nums(r)]
            return as_num(l) * as_num(r)
        if op == "/":
            if isinstance(l, list):
                d = as_num(r)
                if d == 0:
                    raise FormaError("除数为 0", code="E_MATH")
                return [x / d for x in as_nums(l)]
            d = as_num(r)
            if d == 0:
                raise FormaError("除数为 0", code="E_MATH")
            return as_num(l) / d
        if op == "**":
            return as_num(l) ** as_num(r)
        if op == "%":
            return as_num(l) % as_num(r)
        raise FormaError("不支持的运算符 %r" % op, code="E_SYNTAX")

    def mesh_of(self, node):
        return self.model.mesh(node)


# ---------------------------------------------------------------- 内置函数
def _pick_r(a, line, fname):
    r, d = a.get("r"), a.get("d")
    if r is None and d is None:
        raise FormaError("%s 需要 r= 或 d=" % fname, line, code="E_ARITY", hint="写成 %s(r=10, h=20)" % fname)
    return as_num(r, line) if r is not None else as_num(d, line) / 2.0


def _axis(a, line):
    m = {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}
    v = m.get(str(a).lower())
    if v is None:
        raise FormaError("未知旋转轴 %r" % a, line, code="E_ARG", hint="取 'x' / 'y' / 'z' 或向量")
    return v


def _plane(a, line):
    p = str(a).lower()
    if p in ("yz", "x"):
        return "x"
    if p in ("zx", "xz", "y"):
        return "y"
    if p in ("xy", "z"):
        return "z"
    raise FormaError("未知镜像平面 %r" % a, line, code="E_ARG", hint="取 'yz' / 'zx' / 'xy'")


def _build_funcs(ev):
    def f_box(args, kws, line):
        b = bind("box", args, kws, [Spec("w"), Spec("d"), Spec("h"), Spec("r", 0.0)], line)
        w, d, h, r = as_num(b["w"], line), as_num(b["d"], line), as_num(b["h"], line), as_num(b["r"], line)
        return sdf.Box(w, d, h, r)

    def f_prism(args, kws, line):
        b = bind("prism", args, kws, [Spec("pts"), Spec("h"), Spec("r", 0.0)], line)
        return sdf.Prism(as_pts(b["pts"], line), as_num(b["h"], line), as_num(b["r"], line))

    def f_cyl(args, kws, line):
        b = bind("cyl", args, kws, [Spec("r", None), Spec("h"), Spec("d", None)], line)
        r, h = _pick_r(b, line, "cyl"), as_num(b["h"], line)
        return sdf.Revolve([[0, -h / 2], [r, -h / 2], [r, h / 2], [0, h / 2]], 0.0, "cyl")

    def f_cone(args, kws, line):
        b = bind("cone", args, kws, [Spec("r1"), Spec("r2", 0.0), Spec("h")], line)
        r1, r2, h = as_num(b["r1"], line), as_num(b["r2"], line), as_num(b["h"], line)
        prof = [[0, -h / 2], [r1, -h / 2], [r2, h / 2], [0, h / 2]]
        return sdf.Revolve(prof, 0.0, "cone")

    def f_sphere(args, kws, line):
        b = bind("sphere", args, kws, [Spec("r", None), Spec("d", None)], line)
        r = _pick_r(b, line, "sphere")
        prof = []
        for i in range(N_PROFILE):
            t = -math.pi / 2 + math.pi * i / (N_PROFILE - 1)
            prof.append([r * math.cos(t), r * math.sin(t)])
        prof[0][0] = 0.0
        prof[-1][0] = 0.0
        return sdf.Revolve(prof, 0.0, "sphere")

    def f_torus(args, kws, line):
        b = bind("torus", args, kws, [Spec("R"), Spec("r")], line)
        big, small = as_num(b["R"], line), as_num(b["r"], line)
        prof = []
        for i in range(N_PROFILE):
            t = 2 * math.pi * i / N_PROFILE
            prof.append([big + small * math.cos(t), small * math.sin(t)])
        return sdf.Revolve(prof, 0.0, "torus")

    def f_revolve(args, kws, line):
        b = bind("revolve", args, kws, [Spec("profile"), Spec("r", 0.0)], line)
        prof = as_pts(b["profile"], line)
        return sdf.Revolve(prof, as_num(b["r"], line), "revolve")

    def f_offset(args, kws, line):
        b = bind("offset", args, kws, [Spec("s"), Spec("d")], line)
        return sdf.Offset(as_solid(b["s"], line), as_num(b["d"], line))

    def f_shell(args, kws, line):
        b = bind("shell", args, kws, [Spec("s"), Spec("t")], line)
        return sdf.Shell(as_solid(b["s"], line), as_num(b["t"], line))

    def f_linear(args, kws, line):
        b = bind("linear", args, kws, [Spec("s"), Spec("n"), Spec("step")], line)
        s, n, st = as_solid(b["s"], line), int(as_num(b["n"], line)), as_vec3(b["step"], line)
        if n < 1:
            raise FormaError("linear 的 n 必须 ≥ 1", line, code="E_GEOM")
        items = [sdf.Xform(s, None, [st[0] * i, st[1] * i, st[2] * i]) for i in range(n)]
        return sdf.Union(items)

    def f_polar(args, kws, line):
        b = bind("polar", args, kws, [Spec("s"), Spec("n"), Spec("r", 0.0), Spec("phase", 0.0), Spec("axis", "z")], line)
        s, n = as_solid(b["s"], line), int(as_num(b["n"], line))
        rad, phase = as_num(b["r"], line), as_num(b["phase"], line)
        axis = _axis(b["axis"], line)
        if n < 1:
            raise FormaError("polar 的 n 必须 ≥ 1", line, code="E_GEOM")
        items = []
        for i in range(n):
            base = sdf.Xform(s, None, [rad, 0, 0]) if rad else s
            items.append(sdf.Xform(base, _rot_matrix(axis, phase + 360.0 * i / n), None))
        return sdf.Union(items)

    def f_mirror(args, kws, line):
        b = bind("mirror", args, kws, [Spec("s"), Spec("plane")], line)
        return sdf.Xform(as_solid(b["s"], line), _mirror_matrix(_plane(b["plane"], line)), None)

    def f_mate(args, kws, line):
        """装配约束：把 a 的回转轴对到 b 的回转轴上（可选轴向偏移 / 翻转）。"""
        b = bind(
            "mate", args, kws,
            [Spec("a"), Spec("b"), Spec("offset", 0.0), Spec("flip", 0.0)], line,
        )
        a_s = as_solid(b["a"], line)
        b_s = as_solid(b["b"], line)
        return frames.mate_coaxial(
            a_s, b_s, offset=as_num(b["offset"], line), flip=as_num(b["flip"], line) != 0.0, line=line
        )

    def f_axis(args, kws, line):
        b = bind("axis", args, kws, [Spec("s")], line)
        return frames.axis_info(as_solid(b["s"], line), line)

    def f_fit(args, kws, line):
        """命名配合间隙（借鉴 CodeSculpt 的 fit()）。

        返回**直径差** = base + per_mm × 公称尺寸。数值是 FDM 经验值，不是标准公差；
        需要严格公差请走图纸标注（v0.3 的 drafting 层）。
        """
        b = bind("fit", args, kws, [Spec("kind"), Spec("size", 0.0)], line)
        kind = b["kind"]
        if not isinstance(kind, str):
            raise FormaError("fit 的第一个参数是配合类型字符串", line, code="E_ARG")
        table = FITS.get(kind.lower())
        if table is None:
            raise FormaError(
                "未知的配合类型 %r" % kind, line, code="E_ARG",
                hint="可用：%s" % ", ".join(sorted(FITS)),
            )
        base, per_mm = table
        return float(base + per_mm * as_num(b["size"], line))

    def f_near(args, kws, line):
        b = bind("near", args, kws, [Spec("a"), Spec("b"), Spec("rel", 0.02), Spec("abs", 0.0)], line)
        rel, ab = as_num(b["rel"], line), as_num(b["abs"], line)

        def one(x, y):
            return abs(x - y) <= ab + rel * max(abs(x), abs(y))

        if isinstance(b["a"], list) or isinstance(b["b"], list):
            xs, ys = as_nums(b["a"], line), as_nums(b["b"], line)
            if len(xs) != len(ys):
                raise FormaError("near() 两侧向量长度不一致", line, code="E_TYPE")
            return all(one(x, y) for x, y in zip(xs, ys))
        return one(as_num(b["a"], line), as_num(b["b"], line))

    def f_volume(args, kws, line):
        b = bind("volume", args, kws, [Spec("s")], line)
        try:
            return float(ev.mesh_of(as_solid(b["s"], line))["volume"])
        except FormaError as e:
            # 空交集（两个零件的表面恰好相切）体积就是 0，不该当成错误：
            # 干涉检查需要 assert volume(a & b) < eps 这种写法。
            if e.code == "E_EMPTY":
                return 0.0
            raise

    def f_area(args, kws, line):
        b = bind("area", args, kws, [Spec("s")], line)
        try:
            return float(ev.mesh_of(as_solid(b["s"], line))["area"])
        except FormaError as e:
            if e.code == "E_EMPTY":
                return 0.0
            raise

    def f_bbox(args, kws, line):
        b = bind("bbox", args, kws, [Spec("s")], line)
        lo, hi = as_solid(b["s"], line).bounds()
        return [[float(x) for x in lo], [float(x) for x in hi]]

    def f_size(args, kws, line):
        b = bind("size", args, kws, [Spec("s")], line)
        lo, hi = as_solid(b["s"], line).bounds()
        return [float(x) for x in (hi - lo)]

    def f_centroid(args, kws, line):
        b = bind("centroid", args, kws, [Spec("s")], line)
        return [float(x) for x in ev.mesh_of(as_solid(b["s"], line))["centroid"]]

    def f_mass(args, kws, line):
        b = bind("mass", args, kws, [Spec("s"), Spec("density")], line)
        vol = float(ev.mesh_of(as_solid(b["s"], line))["volume"])
        return vol / 1000.0 * as_num(b["density"], line)

    def unary(name, fn):
        def f(args, kws, line):
            b = bind(name, args, kws, [Spec("x")], line)
            x = as_num(b["x"], line)
            if name == "sqrt" and x < 0:
                raise FormaError("sqrt 的参数不能为负", line, code="E_MATH")
            return float(fn(x))

        return f

    def f_min(args, kws, line):
        vals = []
        for a in args:
            vals.extend(as_nums(a, line))
        if not vals:
            raise FormaError("min() 至少需要一个参数", line, code="E_ARITY")
        return float(min(vals))

    def f_max(args, kws, line):
        vals = []
        for a in args:
            vals.extend(as_nums(a, line))
        if not vals:
            raise FormaError("max() 至少需要一个参数", line, code="E_ARITY")
        return float(max(vals))

    return {
        "box": f_box, "prism": f_prism, "cyl": f_cyl, "cylinder": f_cyl, "cone": f_cone,
        "sphere": f_sphere, "torus": f_torus, "revolve": f_revolve,
        "offset": f_offset, "shell": f_shell, "linear": f_linear, "polar": f_polar, "mirror": f_mirror,
        "mate": f_mate, "axis": f_axis, "fit": f_fit,
        "near": f_near, "volume": f_volume, "area": f_area, "bbox": f_bbox, "size": f_size,
        "centroid": f_centroid, "mass": f_mass,
        "sqrt": unary("sqrt", math.sqrt), "abs": unary("abs", abs), "floor": unary("floor", math.floor),
        "ceil": unary("ceil", math.ceil), "round": unary("round", round),
        "sin": unary("sin", lambda d: math.sin(math.radians(d))),
        "cos": unary("cos", lambda d: math.cos(math.radians(d))),
        "tan": unary("tan", lambda d: math.tan(math.radians(d))),
        "min": f_min, "max": f_max,
    }


def _rot_matrix(axis, deg):
    a = np.asarray(axis, dtype=float)
    a = a / np.linalg.norm(a)
    th = math.radians(deg)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)


def _mirror_matrix(axis):
    return {"x": np.diag([-1.0, 1.0, 1.0]), "y": np.diag([1.0, -1.0, 1.0]), "z": np.diag([1.0, 1.0, -1.0])}[axis]


def _build_methods():
    def m_move(node, args, kws, line):
        s = as_solid(node, line)
        if len(args) == 1:
            v = as_vec3(args[0], line)
        else:
            b = bind("move", args, kws, [Spec("x", 0.0), Spec("y", 0.0), Spec("z", 0.0)], line)
            v = [as_num(b["x"], line), as_num(b["y"], line), as_num(b["z"], line)]
        return sdf.Xform(s, None, v)

    def m_at(node, args, kws, line):
        s = as_solid(node, line)
        if len(args) == 1:
            v = as_vec3(args[0], line)
        else:
            b = bind("at", args, kws, [Spec("x"), Spec("y"), Spec("z")], line)
            v = [as_num(b["x"], line), as_num(b["y"], line), as_num(b["z"], line)]
        lo, _ = s.bounds()
        return sdf.Xform(s, None, np.array(v) - lo)

    def m_center(node, args, kws, line):
        s = as_solid(node, line)
        lo, hi = s.bounds()
        return sdf.Xform(s, None, -(lo + hi) / 2.0)

    def m_rot(node, args, kws, line):
        s = as_solid(node, line)
        b = bind("rot", args, kws, [Spec("axis"), Spec("deg"), Spec("about", None)], line)
        axis = _axis(b["axis"], line) if isinstance(b["axis"], str) else as_vec3(b["axis"], line)
        R = _rot_matrix(axis, as_num(b["deg"], line))
        if b["about"] is None:
            return sdf.Xform(s, R, None)
        about = np.array(as_vec3(b["about"], line))
        return sdf.Xform(sdf.Xform(s, None, -about), R, None)

    def m_scale(node, args, kws, line):
        s = as_solid(node, line)
        b = bind("scale", args, kws, [Spec("f")], line)
        f = as_num(b["f"], line)
        if f <= 0:
            raise FormaError("scale 的系数必须为正", line, code="E_GEOM")
        return sdf.Xform(s, None, None, f)

    def m_mirror(node, args, kws, line):
        s = as_solid(node, line)
        b = bind("mirror", args, kws, [Spec("plane")], line)
        return sdf.Xform(s, _mirror_matrix(_plane(b["plane"], line)), None)

    def m_cut(node, args, kws, line):
        b = bind("cut", args, kws, [Spec("b")], line)
        return sdf.Diff(as_solid(node, line), as_solid(b["b"], line))

    def m_fuse(node, args, kws, line):
        b = bind("fuse", args, kws, [Spec("b")], line)
        return sdf.Union([as_solid(node, line), as_solid(b["b"], line)])

    def m_tag(node, args, kws, line):
        s = as_solid(node, line)
        b = bind("tag", args, kws, [Spec("name")], line)
        return s

    return {
        "move": m_move, "translate": m_move, "at": m_at, "center": m_center,
        "rot": m_rot, "rotate": m_rot, "scale": m_scale, "mirror": m_mirror,
        "cut": m_cut, "fuse": m_fuse, "tag": m_tag,
    }


# ---------------------------------------------------------------- 反解析
def unparse(e):
    if isinstance(e, Num):
        return "%g%s" % (e.v, e.unit or "")
    if isinstance(e, Str):
        return '"%s"' % e.v
    if isinstance(e, Name):
        return e.id
    if isinstance(e, ListE):
        return "[" + ", ".join(unparse(x) for x in e.items) + "]"
    if isinstance(e, Call):
        parts = [unparse(a) for a in e.args] + ["%s=%s" % (k, unparse(v)) for k, v in e.kws]
        return "%s(%s)" % (e.name, ", ".join(parts))
    if isinstance(e, Meth):
        parts = [unparse(a) for a in e.args] + ["%s=%s" % (k, unparse(v)) for k, v in e.kws]
        return "%s.%s(%s)" % (unparse(e.obj), e.name, ", ".join(parts))
    if isinstance(e, Bin):
        return "(%s %s %s)" % (unparse(e.l), e.op, unparse(e.r))
    if isinstance(e, Un):
        return "%s%s" % (e.op, unparse(e.x))
    return str(e)


def evaluate(src: str, base_dir: str | None = None) -> Model:
    prog = parse(src)
    ev = Evaluator(prog, base_dir=base_dir)
    return ev.run()


def evaluate_full(src: str, base_dir: str | None = None):
    """返回 (model, evaluator)，便于再跑断言。"""
    prog = parse(src)
    ev = Evaluator(prog, base_dir=base_dir)
    model = ev.run()
    return model, ev


def load(path: str) -> Model:
    with open(path, "r", encoding="utf-8") as fh:
        return evaluate(fh.read(), base_dir=os.path.dirname(os.path.abspath(path)))
