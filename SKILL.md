---
name: forma-cad
description: 用 Forma 写参数化 CAD 零件与装配：语法速查、改参数、验证断言、出图与导出。当用户要做零件、改尺寸、出工程图或检查干涉时使用。
---

# Forma CAD

Forma 把零件写成**一段程序**（`.forma`），几何是求出来的结果。你的工作流只有四步：

```
读摘要 → 改一处 → 验断言 → 出图/导出
```

## 0. 先拿速查（必须）

```bash
python -m forma spec          # 约 600 token：语法、原语、坐标约定、五个常见坑
```

**不要凭记忆写语法**，先读这段。

## 1. 读

```bash
python -m forma outline part.forma     # 参数 / 特征 / 断言 / import 清单
```

摘要比全文省一个数量级。要改模型前先看它。

## 2. 改（不要整份重写）

```bash
python -m forma patch part.forma --set T=8          # 只改一行，给 diff + 断言结果
python -m forma patch part.forma --set T=8 --write  # 确认后才写回
```

`--set` 只能改**已存在**的参数；要加语句用编辑器，不要重排整个文件。
一次只改一个变量，立刻看断言结果。

## 3. 验

```bash
python -m forma check part.forma
```

失败时读 `hint`：每个错误都有 `code / 行号 / 修复建议`（例如"是不是 cyl?"）。

**断言失败不等于程序错**：常见是"期望值过期"（改了板厚，`near(volume, 44800)` 就该红）。
这时更新基准值，而不是删断言。

## 4. 交付

```bash
python -m forma build part.forma --out out --formats stl,3mf,png --require-pass
python -m forma draw  part.forma -o out/part --title "零件名"
python -m forma pack  part.forma -o part.fma
```

`--require-pass` 让断言不过就拒绝导出——交付时永远带上它。

## 装配

```forma
import "bearing-6202.forma" as bearing6202
import "bearing-housing.forma" as housing_part

housing = housing_part
bearing = mate(bearing6202, housing)     # 回转轴对齐，不选面
assert volume(bearing & housing) < 5, "干涉"
```

`mate` 只做同轴；干涉用 `volume(a & b)` 判。没有回转轴的零件（box/prism）会报 `E_MATE`。

## 配合

不要手写间隙，用命名配合：

```forma
hole = cyl(d=D + fit("slip", D), h=10)   # press / snug / slip / loose / magnet
```

## 绝对不要

- 猜语法（先 `forma spec`）
- 整份重写文件来改一个参数（用 `patch --set`）
- 删掉失败的断言来"修好"模型（先确认是基准过期还是几何错了）
- 用 `box` 拼圆柱（推不出回转轴，`mate` 会失败）
