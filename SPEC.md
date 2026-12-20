# Forma 0.1 规范

> 状态：草案（Draft）· 2026-12
> 范围：单零件实体建模（Single Part Solid）
> 关键词：MUST / MUST NOT / SHOULD / MAY 按 RFC 2119 解释

---

## 0. 摘要与边界

Forma 是一个**以程序表达几何**的 CAD 交换格式。一个 `.forma` 文件是一段可求值的程序，
求值结果（参数 → 特征 → 实体 → 断言）构成该零件的**完整语义定义**。

**规范定义的是"零件的定义"，不是"零件的像素或三角面"。**

### 0.1 本版包含
单零件实体、参数化构造、布尔、基元级圆角、抽壳、阵列、变换、度量查询、自断言、网格与 3MF 导出。

### 0.2 本版明确不包含
装配体、二维图纸与标注、PMI/公差、面/边级的拓扑选择与后置圆角、约束求解器、曲面（NURBS/B 样条）。

以上均预留扩展位（见 §12），但 v0.1 实现不得假装支持。

### 0.3 一致性
一个实现声明"符合 Forma 0.1"必须：
1. 通过 §13 全部一致性用例；
2. 对同一文件的求值结果满足 §4.5 的确定性要求；
3. 对 §9 列出的每类错误，返回带 `code` / `line` / `hint` 的结构化错误。

---

## 1. 文件

### 1.1 编码与扩展名

- `.forma`：UTF-8 文本，MUST 无 BOM，换行 `\n` 或 `\r\n` 均可，语义等价。
- 建议后缀：零件本体 `.forma`，打包件 `.fma`（见 §11）。
- 文件 MUST 以 `forma <版本>` 开头，版本号形如 `0.1`。

### 1.2 头部

```
forma 0.1
```

版本不同的实现 MUST 拒绝求值（不得静默降级），错误码 `E_VERSION`。

### 1.3 指令（directive）

指令写在头部之后、任意位置之前，顺序无关，每类最多一次：

| 指令 | 取值 | 默认 | 语义 |
|---|---|---|---|
| `units` | `mm` `cm` `m` `um` `in` `ft` | `mm` | 文件中无后缀长度数值的单位 |
| `res` | 长度 | 自动 | 离散化步长上限；实现可自行加细，不得更粗 |
| `tol` | 长度 | 见 §7 | 允许的最大几何偏差 |

长度类指令的数值 MUST 视为以 `units` 计。

### 1.4 注释与文档

- `#` 至行尾为注释。
- **紧邻某语句上方、且中间无空行的连续注释行**，是该语句的文档（doc）。
- 语句同一行尾部的注释是行尾说明（trail）。
- 工具 MUST 在 `outline` 中输出 doc —— 这是"设计意图"进入模型上下文的唯一通道。

```forma
# 底板厚度，受 M5 沉头螺钉限制，不得小于 5
T = 6
```

---

## 2. 词法

```
数字      := digit (digit|"_")* ["." digit+] [ ("e"|"E") ["+"|"-"] digit+ ] 单位后缀?
单位后缀  := "mm"|"cm"|"m"|"um"|"in"|"ft"|"deg"|"rad"      ; 必须紧贴数字，无空格
标识符    := (letter|"_") (letter|digit|"_")*
字符串    := '"' ... '"' | "'" ... "'"                      ; 不含换行，无转义
运算符    := ** == != <= >= + - * / % & < > = . , ( ) [ ]
```

规则：
- 数字后的字母串若不在单位表内，MUST 报 `E_UNIT`（而不是切成标识符）。
- 全角标点（`，` `（` `：` 中文引号）MUST 报 `E_SYNTAX` 并提示"检查全角符号"。

---

## 3. 语法

```ebnf
program     := header directive* stmt* EOF
header      := "forma" number
directive   := ("units" ident) | ("res" number) | ("tol" number)

stmt        := bind | assert | export
bind        := IDENT "=" expr
assert      := "assert" expr ["," STRING]
export      := "export" IDENT ["," STRING]

expr        := or_expr
or_expr     := and_expr ("or" and_expr)*
and_expr    := cmp_expr ("and" cmp_expr)*
cmp_expr    := add_expr [ ("=="|"!="|"<"|"<="|">"|">=") add_expr ]
add_expr    := and2_expr (("+"|"-") and2_expr)*
and2_expr   := mul_expr ("&" mul_expr)*
mul_expr    := unary (("*"|"/"|"%") unary)*
unary       := ("-"|"+") unary | power
power       := postfix ["**" unary]
postfix     := primary ("." IDENT "(" [args] ")")*
primary     := NUMBER | STRING | IDENT | "(" expr ")" | list | call
call        := IDENT "(" [args] ")"
list        := "[" [expr ("," expr)*] "]"
args        := arg ("," arg)*
arg         := (IDENT "=" expr) | expr
```

优先级（低 → 高）：`or` < `and` < 比较 < `+ -` < `&` < `* / %` < 一元 `-` < `**` < `.`（后缀）。
`**` 右结合，其余左结合。

**换行规则**：一条语句占一行。语句必须在行尾结束，除非处于 `(` `[` 内部（可自由换行）。

---

## 4. 语义

### 4.1 值的类型

| 类型 | 字面/来源 | 说明 |
|---|---|---|
| `number` | `12.5`、参数名、算术 | 双精度浮点 |
| `vector` | `[1, 2, 3]` | 长度 2 或 3 的数值表；语义由使用处决定 |
| `solid` | `box(...)`、布尔运算 | 实体（3D 闭集） |
| `string` | `"..."` | 仅用于 `export`/`assert` 的消息 |

无隐式转换。类型不符 MUST 报 `E_TYPE`，并指出期望类型与实际类型。

### 4.2 单位

- 长度：无后缀按 `units`；有后缀按 §2 换算到 `units`。**内部计算 MUST 统一到文件单位**。
- 角度：**一律为度**。`45` 与 `45deg` 等价；`0.785398rad` 等价于 `45`。
- 比例、计数、`rel` 容差为纯数。

### 4.3 坐标与方向

- 右手系，**Z 轴向上**。
- 所有基元**默认以自身几何中心为原点**，主轴与坐标轴对齐。
- 绕轴正方向旋转遵循右手定则。
- 单位向量、平面名：`"x" "y" "z"` 与 `"yz" "zx" "xy"`（法向轴命名：`"yz"` 表示法向为 X 的平面）。

### 4.4 求值

- 语句**严格自上而下**求值，后句可见前句的名字；前向引用 MUST 报 `E_NAME`。
- 名字**不可重复定义**（MUST 报 `E_NAME`）。
- 求值是纯函数：无 I/O、无随机、无时间、无外部状态。
- `export` 声明输出根；未声明时，**最后一个 `solid` 值**为根。

### 4.5 确定性

给定同一份源码与同一实现版本，求值结果 MUST 逐位可复现（同哈希、同网格顶点数、同体积）。

因此实现 MUST NOT：
- 依赖字典/哈希表遍历顺序产生几何影响；
- 使用多线程归约导致浮点求和顺序变化（或必须固定顺序）；
- 使用随机采样（Monte Carlo 体积等）。

---

## 5. 内置函数

参数可位置传或按名传；`[ ]` 内为可选，默认值见注。所有长度为当前单位。

### 5.1 基元

| 签名 | 说明 |
|---|---|
| `box(w, d, h, r=0)` | 长方体，长宽高沿 X/Y/Z，**所有 12 条棱**按 `r` 圆角 |
| `prism(pts, h, r=0)` | `pts` 为 XY 平面闭合多边形（≥3 点），沿 Z 拉伸 `h`；`r` 为**轮廓凸角**圆角 |
| `cyl(r=, d=, h)` | 圆柱，轴为 Z |
| `cone(r1, r2=0, h)` | 圆台/圆锥，`r1` 在 z=-h/2，`r2` 在 z=+h/2 |
| `sphere(r=, d=)` | 球 |
| `torus(R, r)` | 圆环，轴为 Z |
| `revolve(profile, r=0)` | 母线 `[[rho, z], ...]` 绕 Z 旋转；`rho ≥ 0` |

约束（违反报 `E_GEOM`）：
- `box`：尺寸 > 0 且 `0 ≤ 2r ≤ min(w,d,h)`。
- `prism`：轮廓面积 > 0；`r > 0` 时轮廓必须为**凸**（v0.1 不做凹角圆角）。
- `revolve`：`rho ≥ 0`，至少 3 点。
- 轮廓点序自动规范为逆时针（实现不得因此报错）。

### 5.2 组合

| 签名 | 说明 |
|---|---|
| `a + b` | 并集 |
| `a - b` | 差集（a 去掉 b） |
| `a & b` | 交集 |
| `offset(s, d)` | 整体偏置，`d>0` 外扩、`d<0` 内缩 |
| `shell(s, t)` | 整体抽壳，壁厚 `t`（保留外表面附近厚度为 t 的壳） |

> 说明：`shell`/`offset` 是**全局**操作，不依赖面选择，因此不违反 §0.2 的限制。

### 5.3 阵列与对称

| 签名 | 说明 |
|---|---|
| `linear(s, n, step)` | 沿 `step` 向量复制 `n` 份（含原件），步长可为零即重合 |
| `polar(s, n, r=0, phase=0, axis="z")` | 绕 `axis` 均布 `n` 份；`r>0` 时先沿 +X 平移 `r` 再旋转；起始角 `phase` 度 |
| `mirror(s, plane)` | 按平面镜像，`plane` ∈ {`"yz"`,`"zx"`,`"xy"`} |

### 5.4 度量查询（会触发几何求值）

| 签名 | 返回 |
|---|---|
| `volume(s)` | 体积（单位³） |
| `area(s)` | 表面积（单位²） |
| `bbox(s)` | `[[xmin,ymin,zmin],[xmax,ymax,zmax]]`（解析包围盒） |
| `size(s)` | `[dx,dy,dz]` |
| `centroid(s)` | `[x,y,z]` |
| `mass(s, density)` | 质量，`density` 取 g/cm³，返回 g |

### 5.5 数值与断言

`abs` `sqrt` `floor` `ceil` `round` `min` `max` `sin` `cos` `tan`（三角函数入参为度）；
常量 `pi`。

`near(a, b, rel=0.02, abs=0)`：`|a-b| ≤ abs + rel·max(|a|,|b|)`，返回布尔。用于断言。

`fit(kind, size=0)`：命名配合的**直径余量**（mm），`kind ∈ {press, snug, slip, loose, magnet}`，
返回 `base + per_mm × size`。这是**工艺经验值，不是标准公差**——公差带属于 `drafting` 层。
未知类型 MUST 报 `E_ARG` 并列出可用值。

---

## 6. 方法

方法作用于实体，返回新实体（不可变，无副作用，除 `tag`）。

| 方法 | 语义 |
|---|---|
| `.move(v)` / `.move(dx,dy,dz)` | **相对**平移 |
| `.at(v)` / `.at(x,y,z)` | **绝对**定位：把包围盒最小角放到该点 |
| `.center()` | 包围盒中心移到原点 |
| `.rot(axis, deg, about=p)` | 绕 `axis`（`"x"`/`"y"`/`"z"`/向量）转 `deg` 度，默认绕原点 |
| `.scale(f)` | 以原点为中心均匀缩放 |
| `.mirror(plane)` | 同 `mirror(s, plane)` |
| `.cut(b)` / `.fuse(b)` | 同 `-` / `+`，供习惯 CAD 术语的写法 |
| `.tag("name")` | 附加人类可读标签，参与摘要输出 |

变换按调用顺序**由内向外**组合：`box(...).move([0,0,10]).rot("z", 30)` 表示先平移后整体绕世界 Z 轴旋转。

---

## 7. 精度与容差

v0.1 的几何后端以离散表示实现，因此**精度必须是被声明的，而不是被假设的**。

- `tol` 定义：实体表面相对真实解析表面的最大允许偏差（长度单位）。
- 默认：`tol = max(0.02, 5e-4 × 包围盒对角线)`。
- 实现 MUST 在 `build` 输出的 metrics 中报告 `res`（实际离散步长）与 `triangles`（三角面数）。
- 度量查询（`volume`/`area`）的误差 MUST ≤ `(tol / 特征尺寸) × 2%` 量级；实现 SHOULD 在断言失败时同时给出该误差界。

### 7.1 后端（Backend）

**语义由本规范定义，三角化方式不由本规范定义。** 实现 MAY 提供多个后端：

| 后端 | 说明 |
|---|---|
| `voxel` | 规则网格采样 + surface nets，零外部依赖 |
| `manifold` | Manifold 的 BCC level-set（marching tetrahedra），输出保证流形 |

约束：
- 同一份源码在同一后端下 MUST 可复现（§4.5）。
- 不同后端之间**允许** `volume`/`area` 有差异，但 MUST 落在 §7 的误差界内。
- `build` 输出 SHOULD 报告 `backend`；若后端能给出拓扑不变量（如 `genus`）也应报告。
- 后端不可用时 MUST 报 `E_BACKEND` 并提示回退方式，而不是静默降级。

---

## 8. 断言

```forma
assert volume(part) < 52000, "不能超过打印机料仓"
assert near(mass(part, 2.70), 58.4, rel=0.03)
```

规则：
- 条件 MUST 求值为布尔；数值不自动转布尔（`assert 1` 报 `E_TYPE`）。
- 断言**不中断**求值：`check` 会跑完全部断言并按条报告。
- 断言失败 MUST NOT 让构建失败（零件本身仍可导出），但 `check` 退出码非 0。

断言是格式的一半：它把"验收标准"从人的脑子里搬进文件，使模型可以自我验证。

---

## 9. 错误码

错误 MUST 为结构化对象：`{code, line, col, message, hint}`，`hint` 面向"下一步怎么改"。

| code | 触发 | 典型 hint |
|---|---|---|
| `E_VERSION` | 头部版本不支持 | 支持的版本列表 |
| `E_SYNTAX` | 词法/语法错误 | 指出是缺逗号/括号/全角字符 |
| `E_UNIT` | 未知单位后缀 | 列出可用单位 |
| `E_NAME` | 未定义名 / 重名 / 前向引用 | 给出最相近的已定义名 |
| `E_TYPE` | 类型不符 | 指出期望类型与获得类型 |
| `E_ARITY` | 参数个数不足/过多 | 给出完整签名 |
| `E_ARG` | 未知/重复关键字参数 | 给出最相近的参数名 |
| `E_FUNC` | 未知函数 | 给出最相近的函数名 |
| `E_METHOD` | 未知方法 | 列出可用方法 |
| `E_GEOM` | 几何退化（尺寸≤0、轮廓凹、r 超界等） | 给出可行范围 |
| `E_MATH` | 除零、sqrt 负数 | — |
| `E_EMPTY` | 无实体可输出 / 未捕捉到表面 | 提示加大尺寸或减小 res |
| `E_ASSERT` | 断言失败（非错误，是结果） | 报告实际值与误差界 |
| `E_BACKEND` | 指定后端不可用 | 提示安装方式或改用 `voxel` |

---

## 10. 工具契约

格式的可实现性有一半在工具动词上。以下命令 MUST 存在：

```
forma check   <file> [--json]          解析 + 求值 + 跑断言，不求网格
forma outline <file> [--json]          输出摘要（参数/特征/断言/根）
forma build   <file> --out <dir> [--formats stl,3mf,png]
forma draw    <file> [-o base] [--sheet a3|a4]
forma diff    <a> <b> [--json]         语义差异（特征/参数级）
forma patch   <file> --set NAME=VALUE [--write]   结构化编辑并校验
forma spec    [--gbnf] [--json]        面向 agent 的紧凑语言参考 / 约束解码文法
forma fmt     <file>                   规范化（不改语义）
```

`build` MUST 提供 `--require-pass`：断言未通过时拒绝导出（退出码非 0、不落盘）。
不加该开关时应以警告提示"已导出但断言未通过"，不得静默。

`<file>` MUST 同时接受 `.forma` 与 `.fma`。

### 10.1 工程图（`draw`）

`draw` 生成 SVG（矢量）与 PNG（预览），版面包含：

| 元素 | 取值来源（MUST） |
|---|---|
| 三视图线框 | 网格的轮廓边与折边 |
| 总体尺寸 | `bounds()` 的**解析值**，不得使用网格实测尺寸 |
| 参数表 | 参数名、数值与源码注释；注释里出现 `±0.02` / `+0.05/-0.02` 时 MUST 并入"值"列 |
| 标题栏 | `hash`、体积、面数、单位、后端 |

剖视（v0.2）：`forma draw --section front|top|right [--section-at 0..1]`
把该视图画成剖视——切掉靠近观察者的一半，剖面按 45°、间距 2mm 填充剖面线，
并标注"（剖视）"。剖切位置取该轴包围盒的 `--section-at` 比例，默认 0.5。

图纸**仍不包含**：虚线（不可见轮廓）、局部放大、尺寸链、逐尺寸公差标注。
公差目前只能通过参数注释表达（`# 座孔直径 ±0.02`），属于"够用但不是标准做法"的折中。

**退出码**：`0` 成功 / `1` 断言失败 / `2` 语言或求值错误 / `3` 环境或 IO 错误。

**`check --json` 输出**
```json
{"ok": true, "file": "...", "hash": "a1b2c3",
 "errors": [],
 "asserts": [{"line": 31, "text": "volume(part) < 52000", "ok": true, "actual": {"lhs": 48213.6, "rhs": 52000}}]}
```

**`outline` 输出（人读形态，≤60 token 的头部）**
```
disc.forma  forma 0.1  units=mm  8 params  5 features  2 asserts  hash=a1b2c3
```

**`build` 输出的 metrics**
```json
{"volume": 48213.6, "area": 9122.4, "bbox": [[-56,-56,0],[56,56,5]],
 "triangles": 18432, "res": 0.35, "hash": "a1b2c3"}
```

`forma diff` MUST 能识别三类变化：参数值变化、特征增删、结构（布尔拓扑）变化，
并按"影响面"排序输出 —— 这是增量修改（AI 最常用的操作）的一等公民。

---

## 11. 容器 `.fma`

`.fma` 是 zip（store 或 deflate 均可）：

```
source.forma      # 唯一真源（MUST）
manifest.json     # 元数据与缓存清单（MUST）
model.json        # 语义摘要的机器形态（可重建）
geometry.3mf      # 派生网格（可丢弃）
thumb.png         # 缩略图（可丢弃）
```

### 11.1 manifest

| 字段 | 说明 |
|---|---|
| `format` / `version` | 固定 `forma` / `0.1` |
| `hash` | 语义哈希（参数与特征结构决定，忽略注释与空白） |
| `source_sha256` | 源码字节的 SHA-256，用于检出"源码被改过" |
| `units` / `parts` / `tool` / `created` | 文件单位、根实体名、生成工具、时间戳 |
| `cache` | 缓存成员清单 |
| `metrics` | 构建度量（体积/面积/面数/`res`/`backend`/`genus`） |

### 11.2 缓存规则

- 缓存三件套（`model` / `geometry` / `thumb`）**MUST 可由 `source.forma` 重建**，删除不影响正确性。
- 实现 MUST 同时校验 `source_sha256` 与 `hash`：
  - 任一不匹配 ⇒ 所有派生成员视为 **stale**，MUST 重建后再使用。
- `open` 语义 SHOULD 是**自愈**的：展开时若发现缓存缺失或过期，重建并把修好的容器写回原文件。
- 缺几何但源码完好时，`check` / `outline` MUST 仍然可用（只读源码，不依赖缓存）。

### 11.3 可复现打包

同样内容 SHOULD 得到同样的字节：成员按名称排序、zip 条目时间戳固定（1980-01-01）、
内层 3MF 同样固定时间戳；`created` 可由环境变量 `SOURCE_DATE_EPOCH` 固定。
容器内的 `Title` 取打包时的 `name`，因此跨文件名比较需显式指定同一个 `name`。

### 11.4 工具动词

```
forma pack   <file.forma> [-o out.fma] [--no-geometry]   打包
forma open   <file.fma> [--out dir]                      展开（缓存过期则自愈）
forma verify <file.fma> [--json]                         校验源码哈希与缓存状态
```

`check` / `outline` / `build` 的 `<file>` 参数 MUST 同时接受 `.forma` 与 `.fma`。

---

## 12. `import`：跨文件复用（v0.2 草案，Python 参考实现已支持）

```forma
import "parts/shaft.forma" as shaft
```

语义：

1. **路径**相对于**引用者所在文件**的目录；绝对路径也接受。
2. 被引用文件**完整求值**（只取几何，不看它的断言结论）。
3. 只带出**显式 `export`** 的零件；没有 `export` MUST 报 `E_IMPORT`（不得退回"最后一个实体"）。
4. 绑定规则：
   - 被引用文件恰好 1 个导出 → 绑定到 `alias`；
   - 多个导出 → 依次绑定到 `alias_<零件名>`；
   - 省略 `as` 时，`alias` 取文件名主干。
5. **封装**：被引用文件的参数、局部变量 MUST NOT 泄漏到引用者作用域。
6. **循环** MUST 报 `E_IMPORT`；**文件不存在** MUST 报 `E_IMPORT`。
7. 引用者的语义哈希 MUST 包含每个被引用文件的哈希，否则缓存会拿着旧几何骗人。
8. `outline` SHOULD 列出 import 清单（别名、路径、被引用文件的哈希前缀）。

装配约束（`mate` / `align`）仍属 v0.3：当前用显式变换（`.rot` / `.move` / `.at`）
摆位，再用 `assert volume(a & b) < ε` 做干涉校验。

> 实现状态：`forma/`（Python）完整支持；`rust/` 解析到 `import` 会明确报 `E_IMPORT`，
> 不做静默降级。

---

## 13. 装配约束：`mate` 与 `axis`（v0.3 草案，Python 参考实现已支持）

```forma
bearing = mate(bearing6202, housing)          # 轴线重合，轴向按各自原点归位
shaft   = mate(shaft_part, housing, offset=0) # 再沿轴向微调
assert near(axis(bearing), axis(housing), rel=0.001, abs=0.01)
```

### 13.1 为什么用"回转轴"而不是面/边

本规范不做拓扑选择（P3）。装配里真正需要的几何谓词是**回转轴**：

- 它可以从**构造**推出来：`revolve`（含 `cyl`/`cone`/`sphere`/`torus`）的局部 Z 轴，
  经变换、布尔、偏移、抽壳一路继承下来；
- 改参数（座孔中心高、轴承宽度）时它自动跟着变，不需要重选面；
- 平板的板面、棱柱的棱边没有唯一代表，因此**不提供**基于它们的约束。

### 13.2 语义

`axis(s)`：返回 `[px,py,pz, dx,dy,dz]`，**规范化**为
"直线上离原点最近的点" + "主分量取正的方向"。两条共线的轴必然得到同一组数值。
实体没有唯一回转轴时 MUST 报 `E_MATE`。

`mate(a, b, offset=0, flip=false)`：返回把 `a` 摆到 `b` 上的新实体（不修改原值）。

1. 取 `a`、`b` 的回转轴；任一不存在 → `E_MATE`。
2. 方向统一成规范方向；`flip=true` 时翻转 `b` 的方向。
3. 施加最小旋转，使 `a` 的方向等于 `b` 的方向（旋转绕世界原点）。
4. 平移使 `a` 的轴线与 `b` 的轴线重合：`a` 的轴点落到 `b` 的轴线上**离它最近**的点。
5. 再沿 `b` 的规范方向平移 `offset`。

### 13.3 边界

- 只做**同轴**。平面贴合（flush）、角度、齿轮啮合、自由度求解都属于后续版本。
- 回转轴的推断是**结构式**的：用 `box`/`prism` 拼出来的"圆柱体"推不出轴。
- 多个回转体共线时取公共轴；轴线不一致的并集不返回轴（`E_MATE`）。
- 装配校验仍以 `volume(a & b)` 为准：轴重合是必要条件，不保证没有其他干涉。

---

## 12. 版本演进

- 版本号 `主.次`。次版本只允许**向后兼容的增补**（新增函数/方法/指令）。
- 同一主版本内，新增不可改变既有程序的含义。
- 预留扩展位（v0.2+）：
  - `assemble { ... }` / `.place()` / `.mate()` —— 装配
  - `drafting { ... }` —— 图纸视图与标注
  - `mat` / `finish` —— 材料与表面处理
  - `select("faces", normal=.., area=..)` —— 几何谓词选择器（配后置圆角）
  - `let` / `for` / 约束求解块

## 13. 一致性用例

实现必须对以下用例给出规定结果（`tests/` 中逐条对应）：

1. `box(10,10,10)` 体积 = 1000 ± 1%。
2. `cyl(r=5, h=10)` 体积 = 785.4 ± 2%。
3. `box(10,10,10) - cyl(r=3,h=12)` 体积 = 1000 - 339.3 ± 2%。
4. `sphere(d=20)` 体积 = 4188 ± 3%。
5. `box(10,10,10, r=2)` 体积 = 907.7 ± 2%（圆角去料：(a-2r)³ + 6(a-2r)²r + 3π(a-2r)r² + 4πr³/3）。
6. `polar(cyl(r=1,h=10), n=4, r=10)` 体积 = 4×31.4 ± 2%。
7. 单位：`units in` 下 `box(1,1,1)` 体积 = 1 in³ ± 1%（`volume()` 返回**文件单位**的体积）。
8. 确定性：同文件两次 build 的 `hash` 与 `triangles` 完全一致。
9. 错误：`box(1,2)` → `E_ARITY` 且 hint 含参数名。
10. 错误：`cly(r=1,h=1)` → `E_FUNC` 且 hint 提示 `cyl`。
