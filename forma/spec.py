# -*- coding: utf-8 -*-
"""面向 agent 的紧凑语言参考（借鉴 Sculta 的 `spec` 与 sand3d 的 token 预算）。

目标：**整段塞进 system prompt**。这里刻意只保留"写对一次就够"的信息：
语法骨架、原语签名、单位、坐标约定、错误码、五个常见坑。
完整语义见 SPEC.md（给人读的）。

`forma spec`          输出这段参考（约 850 token）
`forma spec --gbnf`   输出约束解码文法（llama.cpp GBNF）
"""

from __future__ import annotations

SPEC_TEXT = """# Forma 0.1 速查（写零件时只看这一段）

## 文件骨架
forma 0.1
units mm            # 或 in / cm / m；数字可带后缀 5mm、0.5in
tol 0.05            # 离散精度，可选

L = 80              # 参数：先写尺寸，再写几何
base = box(L, 50, 6, r=3).at([-L/2, -25, 0])
part = base - cyl(d=5.5, h=8).move([-28, -13, 3])
export part
assert near(size(part), [80, 50, 6], rel=0.01), "外形"

## 坐标与单位
右手系，Z 向上。所有基元**以自身中心为原点**。
.at(v) 绝对定位（包围盒最小角到 v）；.move(v) 相对平移；.rot(axis, deg[, about=v]) 绕世界原点旋转。
长度按 units；角度一律度。

## 基元
box(w, d, h, r=0)              长方体，r 圆角（作用于全部 12 棱，需 2r<=最短边）
prism(pts, h, r=0)             多边形沿 Z 拉伸，pts=[[x,y],...]（r>0 需凸）
cyl(r= | d=, h)                圆柱，轴线 Z
cone(r1, r2=0, h)              圆台/锥，r1 在 -h/2
sphere(r= | d=)
torus(R, r)
revolve(profile, r=0)          母线 [[rho,z],...] 绕 Z；rho>=0

## 组合
a + b 并 | a - b 差 | a & b 交
offset(s, d)                   整体偏置
shell(s, t)                    整体抽壳，壁厚 t
linear(s, n, step)             沿向量复制 n 份
polar(s, n, r=0, phase=0, axis="z")   环形阵列
mirror(s, "yz"|"zx"|"xy")
mate(a, b, offset=0, flip=false)      装配：把 a 的回转轴对到 b 的回转轴上
fit("press"|"snug"|"slip"|"loose"|"magnet", size=0)   命名配合间隙（mm）

## 方法
.move(v) .at(v) .center() .rot(axis, deg, about=v) .scale(f) .mirror(plane)
.cut(b) .fuse(b) .tag("名字")

## 查询（会触发网格化，用于断言）
volume(s) area(s) bbox(s) size(s) centroid(s) mass(s, density) axis(s)
near(a, b, rel=0.02, abs=0)

## 断言与交付
assert <布尔>, "说明"      不中断求值；check 逐条报 PASS/FAIL
export <名字>              声明输出根（多个 export = 多零件）

## 复用
import "parts/shaft.forma" as shaft     相对当前文件目录；只带出显式 export 的零件
                                        单导出绑定 alias，多导出绑定 alias_零件名

## 五个常见坑
1. cyl 以中心为原点：坐在 z=0 上的 Ø30×12 凸台要 .move([0,0,6])，不是 0。
2. 圆的刀具要比料长：钻孔用 h = 料厚 + 2，否则共面布尔不稳。
3. box 的 r 是全部 12 棱：6 厚的板 r 最大 3。
4. 凹多边形不能给 r>0：拆成多个凸块用 + 合并。
5. near() 在 0 附近要加 abs=：相对容差对 0 无效。

## 错误码（都是可修复的）
E_SYNTAX E_UNIT E_NAME E_TYPE E_ARITY E_ARG E_FUNC E_METHOD E_GEOM E_MATH E_EMPTY
E_PATCH E_IMPORT E_MATE E_BACKEND E_VERSION
"""


# llama.cpp GBNF：约束解码用（覆盖核心语法，非逐字与解析器等价）
GBNF = r"""root        ::= header nl (stmt nl)*
header      ::= "forma" sp version
version     ::= [0-9]+ "." [0-9]+
stmt        ::= bind | assert-stmt | export-stmt | import-stmt | directive
directive   ::= ("units" sp unit) | ("res" sp number) | ("tol" sp number)
bind        ::= ident sp "=" sp expr
assert-stmt ::= "assert" sp expr (sp "," sp string)?
export-stmt ::= "export" sp ident (sp "," sp string)?
import-stmt ::= "import" sp string (sp "as" sp ident)?
expr        ::= or-expr
or-expr     ::= and-expr (sp "or" sp and-expr)*
and-expr    ::= cmp-expr (sp "and" sp cmp-expr)*
cmp-expr    ::= add-expr (sp ("==" | "!=" | "<" | "<=" | ">" | ">=") sp add-expr)?
add-expr    ::= prod-expr (sp ("+" | "-") sp prod-expr)*
prod-expr   ::= inter-expr (sp ("*" | "/" | "%") sp inter-expr)*
inter-expr  ::= unary (sp "&" sp unary)*
unary       ::= ("-" | "+")? postfix
postfix     ::= primary (sp "." sp ident sp "(" sp args? sp ")")*
primary     ::= number | string | ident sp "(" sp args? sp ")" | ident | "(" sp expr sp ")" | list
args        ::= arg (sp "," sp arg)* sp ","?
arg         ::= (ident sp "=" sp expr) | expr
list        ::= "[" sp (expr (sp "," sp expr)* sp ","?)? sp "]"
ident       ::= [a-zA-Z_][a-zA-Z0-9_]*
unit        ::= "mm" | "cm" | "m" | "um" | "in" | "ft"
number      ::= [0-9]+ ("." [0-9]+)? ([eE] [+-]? [0-9]+)? unit?
string      ::= "\"" [^"\n]* "\""
sp          ::= [ \t]*
nl          ::= "\n"
"""


def main_text() -> str:
    return SPEC_TEXT


def gbnf_text() -> str:
    return GBNF
