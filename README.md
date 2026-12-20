# Forma

**以程序表达几何的 CAD 格式**：一个 `.forma` 文件就是一段可求值的程序，
求值结果（参数 → 特征 → 实体 → 断言）是该零件的完整语义定义。

> 同一零件的对照：Forma 源码 **626 字符**，等价的 ASCII STL **21,711,536 字符**（34,683×）。

## 快速开始

```bash
python -m forma check   examples/disc.forma      # 跑断言，给出 PASS/FAIL 与实测值
python -m forma outline examples/bracket.forma   # 只读摘要（约 50 个词元就能看懂结构）
python -m forma build   examples/flange.forma --out out --formats stl,3mf,png
python -m forma draw    examples/disc.forma -o out/disc-drawing   # 出工程图（SVG+PNG）
python -m forma draw    examples/bearing/bearing-housing.forma -o out/housing --section front
                                                                  # 剖视（带 45° 剖面线）
python -m forma diff    a.forma b.forma          # 参数/特征级语义差异
python -m forma pack    examples/disc.forma -o out/disc.fma   # 打包
python -m forma verify  out/disc.fma             # 校验源码哈希与缓存
python -m forma check   out/disc.fma             # 容器可直接当输入
```

Rust 主实现：

```bash
cd rust && cargo build --release
./target/release/forma check ../examples/disc.forma
```

### 几何后端

三角化方式不是规范的一部分，可切换（`--backend` 或 `FORMA_BACKEND`）：

| 后端 | 特点 | 圆盘实测 |
|---|---|---|
| `voxel`（默认） | 纯 numpy，零依赖 | 0.84 s，误差 0.51% |
| `manifold` | Manifold 的 BCC level-set，**保证流形 + 可报 genus** | 4.5 s，误差 0.23%，`genus=8` |

```bash
python -m forma build examples/disc.forma --out out --formats stl --backend manifold
```

manifold 的耗时几乎全在逐点求值上，可用 `FORMA_SDF` 换求值方式：
`grid`（默认，4.5 s）/ `codegen`（15.2 s，逐点精确）/ `tree`（34.3 s，最初的实现）。

`manifold3d` 的 wheel 已解包在 `vendor/`（含其自带的 MSVC 运行时），离线可用。

### 给 agent 用：MCP 工具

`mcp_server.py` 是一个零依赖的 MCP（stdio）服务器，暴露 6 个工具：
`forma_outline` / `forma_check` / `forma_patch` / `forma_diff` / `forma_build` / `forma_render`。

```bash
python mcp_server.py          # 直接跑（JSON-RPC over stdio）
python tests/mcp.py           # 12 项协议与工具测试
```

`dsh-bundle/` 是把它接进 DeepSeek Harness 的配置型 bundle（已安装为 `@local/forma-mcp`），
换机器后改 `cordis.patch.yml` 里的 `command` / `args` / `cwd` 三处即可。

典型回合：`outline` 看结构 → `patch` 改一行 → `check` 验断言 → `render` 目视核对。

## 一个零件长什么样

```forma
forma 0.1
units mm
tol 0.05

# 板厚
T  = 5
# 大孔分布圆半径（Ø100）
R1 = 50
D1 = 8.8

# 圆盘本体
body = cyl(r=56, h=T)
# 4 个 M8，45° 起
big  = polar(cyl(d=D1, h=T + 2), n=4, r=R1, phase=45)
disc = body - big
export disc

assert near(volume(disc), pi*(56*56*T - 4*(D1/2)**2*T), rel=0.02), "去料量应与孔数一致"
```

| 渲染 | 位置 |
|---|---|
| 圆盘（8 孔，真实零件还原） | `out/disc.png` |
| L 型支架（圆角 + 镜像孔组） | `out/bracket.png` |
| 法兰（母线旋转 + 螺栓阵列） | `out/flange.png` |

工程图（A3，1:1，含参数表与标题栏）：`out/disc-drawing.svg` / `out/bracket-drawing.svg` / `out/flange-drawing.svg`

## 目录

```
SPEC.md                 语言规范：语法 EBNF、语义、错误码、工具契约、精度
DESIGN.md               设计文档：目的、原则、架构、实测、限制、路线图
GUIDE.md                **怎么用它画图**：从需求到模型到工程图的完整流程
TUTORIAL.md             **从零手把手**：15 分钟做出电机安装板并出图
RESEARCH.md             同类项目调研：借鉴了什么、明确不跟什么
DRAFTING-GB.md          制图规范覆盖说明（GB/T 已覆盖 / 未覆盖）
llms.txt                给 agent 的单页索引
SKILL.md                给 agent 的工作流技能（读→改→验→交付）
forma/                  Python 参考实现（零外部依赖，仅 Pillow 画图）
  ├─ backend.py         可插拔网格后端（voxel / manifold）
  ├─ draw.py            工程图：三视图 + 尺寸 + 参数表 + 标题栏
  └─ pack.py            .fma 容器：打包、校验、自愈
rust/                   Rust 主实现（零 crate 依赖，输出 STL/3MF/OBJ/PNG）
examples/               三个示例零件
tests/conformance.py    SPEC §13 的 12 条一致性用例
tests/pack.py           .fma 容器测试（篡改检测、自愈、可复现）
tests/mcp.py            MCP 协议与 6 个工具测试
bench/bench.py          表示形式对照 + 增量修改实验
bench/backends.py       两个几何后端的精度/耗时/拓扑对照
mcp_server.py           MCP 服务器（stdio，零依赖）
dsh-bundle/             把它接进 DSH 的配置型 bundle
out/                    渲染图与导出件
```

## 更多示例

| 目录 | 内容 |
|---|---|
| `examples/tutorial/` | 从零入门：四个阶段的电机安装板（见 [TUTORIAL.md](TUTORIAL.md)） |
| `examples/bearing/` | 6202 轴承 + 轴承座 + 轴的配合件组，含干涉检查（见 [README](examples/bearing/README.md)） |
| `examples/*.forma` | 圆盘、L 支架、法兰 |

## 状态

| 项 | 状态 |
|---|---|
| 规范 v0.1 | ✅ |
| Rust 内核 | ✅ 可编译；本机受 Smart App Control 限制无法执行（见 DESIGN §8） |
| Python 参考实现 | ✅ 12/12 一致性用例通过 |
| 导出 | ✅ STL / 3MF / OBJ / 三视图 PNG |
| 实证 | ✅ token 对照、增量修改、确定性哈希 |

## 设计要点（30 秒版）

1. **程序是唯一真源**，几何是可丢弃缓存。
2. **不用拓扑编号**，不做"选边圆角"——圆角是基元参数，绕开 CAD 里最脆的一环。
3. **模型自带断言**，`check` 能直接判定对错，模型可以自我验证。
4. **错误是给模型的提示**：每个错误都有 code、行号与修复 hint。
5. **语法只用 Python 的一个严格子集**，借足先验、压低语法错误率。
