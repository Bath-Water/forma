# Forma CAD 工具

把 [Forma](https://github.com/) 的程序化 CAD 能力以 MCP 工具的形式接入 agent。
Forma 的模型是**一段可求值的程序**（`.forma`），几何是可丢弃的派生缓存，
所以"读懂、改一处、立刻验证"都能在一次工具调用内完成。

## 工具

| 工具 | 作用 |
|---|---|
| `forma_outline` | 读摘要：参数、特征、断言、根实体。改之前先调它，比读全文省一个数量级 |
| `forma_check` | 求值 + 跑断言，返回 PASS/FAIL、实测值与结构化错误（code/line/hint） |
| `forma_patch` | **核心**：`set` 改参数 / `append` 加语句 / `replace` / `delete`，返回新源码 + unified diff + 校验结果 |
| `forma_diff` | 语义差异（参数值、特征增删），不是文本 diff |
| `forma_build` | 导出 3MF/STL/OBJ/PNG，返回体积/面积/面数/res/backend/genus |
| `forma_render` | 直接返回三视图 PNG，用于目视核对 |

## 为什么这样设计

- **改写优先用 `forma_patch`，不要整份重写。** 一次调用只动 1 行，带回 diff 和校验结果，
  模型能立刻知道"改完之后断言还成不成立"。
- **断言会拦住过期的期望。** 把板厚从 5 改成 8 时，`near(size(disc), [112,112,5])` 会失败——
  这不是 bug，而是模型在提醒你"外形假设已经过期"。
- **错误是可修复的。** 每个错误都带 `code`、行列与 `hint`（含"是不是 cyl？"这类建议）。

## 连接方式

这是一个**配置型 bundle**：不含任何 JS 入口，只在 profile 里插入一条
`@deepseek-ai/dsh-mcp-client` 记录，用 stdio 拉起 `mcp_server.py`。

- 服务进程：`python mcp_server.py`（零第三方依赖，仅需仓库内的 `forma/`）
- 传输：stdio，一行一条 JSON-RPC 消息
- `failOnStartupError: false`：连接失败只少几个工具，不会阻断 DSH 启动

路径写在 `cordis.patch.yml` 的 `command` / `args` / `cwd` 里；
换机器或移动仓库后改这三处即可。

## 一个典型回合

```
forma_outline   → 拿到 6 个参数、4 个特征、2 条断言
forma_patch     → {"op":"set","name":"R1","value":52}   改动 1 行
forma_check     → ok=true（断言仍成立）
forma_render    → 直接看到孔位是否跟着动了
```
