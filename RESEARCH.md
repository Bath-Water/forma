# 同类项目调研：能借鉴什么

> 目的：在继续做 `drafting` 层之前，先看别人做到哪一步，避免重复发明，也避免踩已知的坑。
> 调研时间：2026-12。所有条目来自 GitHub / PyPI，链接见文末。

---

## 1. 一句话结论

**我们的核心命题（程序即模型、面向 agent）不是孤例，2026 年已经形成一个小生态。**
但与它们相比，Forma 有两个别人没有的东西，也有三个明显的短板：

- 独有：**断言闭环**（模型自带验收标准、`check` 可判定）与**零依赖兜底内核**；
- 短板：**没有面向 agent 的紧凑语言参考**、**没有公差口径**、**导出不设门槛**。

这三点正好可以从现成项目借。

---

## 2. 最接近的三个项目

### 2.1 Sculta / CodeSculpt（最像）

- [wrong-nebula/sculta](https://github.com/wrong-nebula/sculta)、[AmChuri/codesculpt](https://github.com/AmChuri/codesculpt)（GPL-3.0，CodeSculpt 是 Sculta 的 fork）
- 定位与我们几乎一致：**code-first 建模，给 LLM agent 用**，Rust 单二进制、MCP、WASM、确定性输出。
- 它的 `CodeSculpt-Pipe` 语言是**管道风格**（`a = box(...) | cut(cyl(...)) | color(...)`），
  我们用的是**表达式 + 方法链**（`a = box(...).move(...)`）。风格不同，思路一致。

**值得直接借的：**

| 做法 | 他们怎么做 | 我们的现状 |
|---|---|---|
| `spec` 命令 | `codesculpt spec` 输出 **~830 token** 的语言参考，agent 先读它再写脚本 | 只有 400 行的 SPEC.md，agent 读不完 |
| GBNF 文法 | `grammar/*.gbnf`，`spec --gbnf` 输出，可做**约束解码** | 无 |
| `llms.txt` / `SKILL.md` / `AGENTS.md` | 三个面向 agent 的入口文件 | 只有给人看的 GUIDE/TUTORIAL |
| `--terse` | 一行一个零件：尺寸/位置/体积/孔数，失败给一行可执行修复建议 | `check` 输出偏啰嗦 |
| `fit("slip"\|"snug"\|"press"\|"magnet")` | **把配合间隙做成命名常量**，返回实测 FDM 间隙 | 我们完全没有公差口径 |
| `inspect` | 从网格反推"编译后的 CAD 事实"：平面、孔、壁厚 | 只有 `axis()` |
| 事务式 eval | `--strict --critique`，失败不落盘 | `build` 断言失败照样导出 ⚠️ |
| 蓝图文 | `draw --out blueprint.svg` 带尺寸 | 我们有 `forma draw`（同方向） |

### 2.2 sand3d

- [Sandflow-ai/sand3d](https://github.com/Sandflow-ai/sand3d)：把 3D 当"短程序"写，**专为 LLM 设计**。
- 关键指标：**API 只有约 3,600 token，能整段塞进 system prompt**；命名部件/边/面，不写裸坐标；确定性输出。
- 启示：**"上下文预算"是可量化的设计指标**，不是形容词。我们可以在 `spec` 上定一个硬指标（≤900 token）。

### 2.3 SimpleCADAPI / mesh2cad

- [PhySpace/SimpleCADAPI](https://github.com/PhySpace/SimpleCADAPI)：agent 原生 SDK，强调
  **"verifier-first 分阶段建模"**、稳定选择器、可重放的算子图、**测得的验收门槛**。
- [emirmrkaljevic/mesh2cad](https://github.com/emirmrkaljevic/mesh2cad)：STL → STEP + 命名尺寸，
  并且**拟合不够好就拒绝输出**（self-check gate）。
- 启示：**"拒绝交付"是格式的一部分**。这直接印证我们的 P5（自断言），但我们没把它接到导出流程上。

---

## 3. 装配约束：CadQuery 的词表值得抄

- [CadQuery Assembly](https://github.com/CadQuery/cadquery)：`Assembly.add(...)` + `Constraint` +
  `solve()`，约束种类是 **Point / Axis / Plane / PointInPlane / PointOnLine / FixedRotation / FixedAxis** 等，
  求解器解的是**自由度**。
- 我们的 `mate(a, b)` 只做"轴线重合"，是这套词表的一个子集。
- 借鉴点：
  1. **词表**：把 `Axis`、`Plane`、`Point` 作为约束的主语，比我们现在的单一 "coaxial" 更通用；
  2. **求解**：他们解 DOF，我们只做一次性对齐 —— 我们的做法更简单也更可预测（不需要迭代求解器），
     但**缺少平面贴合**。
  3. **层级**：`Assembly` 有父子层级与 `loc` 相对变换，我们目前是"平铺 + 显式变换"。

结论：下一步若要扩展 mate，按 `Axis / Plane / Point` 三类补，不要引入求解器。

---

## 4. 明确不跟的

| 做法 | 为什么不做 |
|---|---|
| 语义边/面选择器（Sculta `top_rim`、SimpleCADAPI QL） | 我们 P3 的立论就是"不选面"，改成选面会推翻 `mate` 与圆角的设计 |
| 网格内核（polygon CSG） | 我们已有 SDF + 可选 manifold 两档，够用 |
| 云端/GPU 渲染 | 与"零依赖可跑"冲突 |
| 通用 3D 资产（游戏/场景） | 定位是零件与图纸，不是建模软件 |

---

## 5. 这一轮要借的三件事（已落地）

| # | 借鉴对象 | 落成什么 | 为什么现在做 |
|---|---|---|---|
| 1 | Sculta `spec` / sand3d 的 token 预算 | `forma spec [--gbnf]`：≤900 token 的语言参考 + 约束解码文法 | agent 每次都要先读规范，这是最直接的上下文税 |
| 2 | CodeSculpt `fit()` | `fit("press"\|"snug"\|"slip"\|"loose"\|"magnet", size=)` 命名间隙 | 我们没有公差带，但"配合"是真实需求；命名间隙是诚实的最小解 |
| 3 | mesh2cad 的自检门槛 | `build --require-pass` + 默认提示 | 断言失败却照样导出，是当前最危险的漏洞 |

配套：`llms.txt` 与 `SKILL.md`（agent 入口），照抄这两个项目的惯例。

---

## 6. 参考链接

- [wrong-nebula/sculta](https://github.com/wrong-nebula/sculta)
- [AmChuri/codesculpt](https://github.com/AmChuri/codesculpt)
- [Sandflow-ai/sand3d](https://github.com/Sandflow-ai/sand3d)
- [PhySpace/SimpleCADAPI](https://github.com/PhySpace/SimpleCADAPI)
- [emirmrkaljevic/mesh2cad](https://github.com/emirmrkaljevic/mesh2cad)
- [mlightcad/awesome-cad-agent](https://github.com/mlightcad/awesome-cad-agent)（生态索引）
- [CadQuery](https://github.com/CadQuery/cadquery)（装配约束词表）
- [libfive](https://github.com/libfive/libfive) / [ImplicitCAD](https://github.com/Haskell-Things/ImplicitCAD)（SDF 语言的前辈）
- [BenchCAD](https://github.com/BenchCAD/BenchCAD-main)（执行验证式基准，可参考做"一次写对率"）
