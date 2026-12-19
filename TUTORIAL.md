# 从零画一个 3D 零件：电机安装板

> 面向第一次接触 Forma 的人。跟着敲，**大约 15 分钟**能得到一个可验证的零件和一张工程图。
> 全程不需要安装任何东西（Python 3.10+ 即可），也不需要画草图、不用鼠标。

---

## 0. 先建立三个概念

1. **你写的不是图形，是构造过程。** 文件里每一行都是"先做这个、再减那个"，
   几何是算出来的结果，不是画出来的线条。
2. **单位写在文件头。** `units mm` 之后所有数字都是毫米，角度一律是度。
3. **Z 轴向上，基元以自身中心为原点。** 这条会在第 2 步咬你一口，先记住。

要做的零件：**100×70 的底板，中间一个 Ø30 的凸台，中心 Ø16 通孔，四角 4×Ø5.5 安装孔。**

## 1. 准备目录

```bash
mkdir my-parts && cd my-parts
# 让 python 能找到 forma 包（或在 cad-format 目录里直接做）
export PYTHONPATH=/path/to/cad-format
```

检查工具在：

```bash
python -m forma --help
```

## 2. 第 1 步：一块板

新建 `step1.forma`：

```forma
forma 0.1
units mm
tol 0.05

# 100×70，厚 6，四角 R3
plate = box(100, 70, 6, r=3).at([-50, -35, 0])
export plate
```

三行有效代码，逐条解释：

| 写法 | 含义 |
|---|---|
| `forma 0.1` | 文件头，必须有 |
| `units mm` / `tol 0.05` | 单位毫米；离散精度 0.05mm |
| `box(w, d, h, r=)` | 长方体，宽 X / 深 Y / 高 Z，`r` 是**所有 12 条棱**的圆角 |
| `.at([-50,-35,0])` | 把包围盒最小角放到这个点（**绝对定位**） |

> 为什么要 `.at()`？因为 `box` 默认以自身中心为原点，会跑到 z<0 去。
> `.at([-50,-35,0])` 让它落在第一象限，后面算坐标省事。

出图看看：

```bash
python -m forma build step1.forma --out out --formats png
```

得到 `out/step1.png`（iso / 主视 / 俯视 三格）。终端也会给出行数据：

```json
{"part": "plate", "volume": 40574.3, "area": 15094.9, "triangles": 62352, "res": 0.714}
```

**这一步的关键**：`40574` 不是 100×70×6=42000，因为圆角真的去掉了料。这个数字后面会当基准。

## 3. 第 2 步：加凸台（第一个坑）

`step2.forma`：

```forma
forma 0.1
units mm
tol 0.05

plate = box(100, 70, 6, r=3).at([-50, -35, 0])
# 凸台：Ø30，高 12。cyl 以中心为原点，所以中心放在 z = 6 + 12/2 = 12
boss  = cyl(r=15, h=12).move([0, 0, 12])

part = plate + boss
export part
```

**坑在这里**：`cyl(h=12)` 占的是 z 从 −6 到 +6。想让它坐在板上表面（z=6）往上长，
中心必须在 `6 + 12/2 = 12`，不是 `6`。写成 `.move([0,0,6])` 会得到"凸台一半埋进板里、总高只有 12"的零件——
而且它**不报错**，只能靠看图发现。

再跑一次：

```bash
python -m forma build step2.forma --out out --formats png
```

```json
{"part": "part", "volume": 49037.3, "bbox": [[-50,-35,0],[50,35,18]]}
```

`bbox` 的 z 从 0 到 18，说明总高对了。**养成看 bbox 的习惯**，它是免费的几何自检。

## 4. 第 3 步：打孔

`step3.forma`：

```forma
forma 0.1
units mm
tol 0.05

plate = box(100, 70, 6, r=3).at([-50, -35, 0])
boss  = cyl(r=15, h=12).move([0, 0, 12])

body = plate + boss

# 中心通孔 Ø16：做得比零件高，保证打穿
bore  = cyl(r=8, h=40).move([0, 0, 9])
# 4 个 Ø5.5 安装孔：先做一排，再镜像
hole  = cyl(d=5.5, h=8).move([-40, -25, 3])
row   = linear(hole, n=2, step=[80, 0, 0])
mount = row + row.mirror("zx")

part = body - bore - mount
export part
```

两个新概念：

- **刀具要比料长**。`bore` 高 40、中心在 9，覆盖 z 从 −11 到 29，整块零件（0~18）都被打穿。
  若写成 `h=18` 刚好等长，会出现共面布尔，结果不稳定。
- **镜像代替算命**。四个孔只在左下角算一次，`linear` 复制到右边，`mirror("zx")` 翻到前面（y 取反）。

```json
{"part": "part", "volume": 41801.4, "bbox": [[-50,-35,0],[50,35,18]]}
```

## 5. 第 4 步：参数化 + 断言（真正让它可维护的地方）

把硬编码换成有名字的参数，并把验收标准写进文件：`step4.forma`

```forma
forma 0.1
units mm
tol 0.05

# ---------------- 参数 ----------------
# 底板长度
L  = 100
# 底板宽度
W  = 70
# 底板厚度：受 4 颗 M5 沉头深度限制
T  = 6
# 底板四角圆角（注意：box 的 r 作用于全部 12 条棱，需 2r ≤ 板厚）
R  = 3
# 凸台直径与高度（电机止口）
D  = 30
H  = 12
# 凸台中心通孔（Ø16 轴）
DB = 16
# 安装孔直径：M5 通孔
DM = 5.5
# 安装孔中心距
AX = 80
AY = 50

# ---------------- 构造 ----------------
plate = box(L, W, T, r=R).at([-L/2, -W/2, 0])
boss  = cyl(d=D, h=H).move([0, 0, T + H/2])

body  = plate + boss

bore  = cyl(d=DB, h=T + H + 20).move([0, 0, (T + H) / 2])
hole  = cyl(d=DM, h=T + 2).move([-AX/2, -AY/2, T/2])
row   = linear(hole, n=2, step=[AX, 0, 0])
mount = row + row.mirror("zx")

part  = body - bore - mount
export part

# ---------------- 验收 ----------------
assert near(size(part), [L, W, T + H], rel=0.02), "包络尺寸应为 100×70×18"
assert volume(part) < volume(body), "打孔后体积必须变小"
assert near(volume(part), 44800, rel=0.03), "体积应在 44800 mm³ 附近（首轮实测值，作为回归基准）"
assert near(mass(part, 2.70), 121.0, rel=0.03), "铝件质量约 121 g"
```

```bash
python -m forma check step4.forma
```

```
step4.forma  hash=f95bf53bf17bf101
  [PASS] line  44  near(size(part), [L, W, (T + H)], rel=0.02)   # 包络尺寸应为 100×70×18
  [PASS] line  45  (volume(part) < (volume(body)))   (44812.2327 vs 49037.3206)   # 打孔后体积必须变小
  [PASS] line  46  near(volume(part), 44800, rel=0.03)   # 体积应在 44800 mm³ 附近
  [PASS] line  47  near(mass(part, 2.70), 121.0, rel=0.03)   # 铝件质量约 121 g
```

**为什么要写断言？** 因为下一次改动可能是三个月后、也可能是一个 AI。
四条断言分别锁住：外形、拓扑关系（去料）、工程量、物理量。改崩了立刻知道。

`44800` 是首轮实测值——工程上叫"黄金基准"，不是解析推导，这没关系，它防的是回归。

## 6. 第 5 步：出图

```bash
python -m forma draw step4.forma -o out/motor-plate --title "电机安装板"
```

得到 `out/motor-plate.svg`（矢量）与 `.png`（预览）。A3、1:1，包含：

| 图上内容 | 从哪来 |
|---|---|
| 三视图线框 | 网格的轮廓边与折边，自动求 |
| 尺寸 100 / 70 / 18 | `bounds()` 的**解析值**，所以永远是 100 而不是 99.98 |
| 参数表 | 参数名 + 数值 + 你写的注释 |
| 标题栏 | hash、体积、面数、单位、后端 |
| 技术要求 | 自动识别出的孔：`4×Ø5.5` |

## 7. 第 6 步：改一个参数，看它怎么联动

把板厚 `T = 6` 改成 `T = 8`：

```bash
python -m forma patch step4.forma --set T=8
```

```
--- before
+++ after
@@ -8,7 +8,7 @@
 # 底板厚度：受 4 颗 M5 沉头深度限制
-T  = 6
+T  = 8
 # 底板四角圆角（注意：box 的 r 作用于全部 12 条棱，需 2r ≤ 板厚）

断言: 2 条失败
  [FAIL] line 46  near(volume(part), 44800, rel=0.03)
  [FAIL] line 47  near(mass(part, 2.7), 121, rel=0.03)
（未写回；加 --write 保存）
```

注意两件事：

1. **外形断言没红**。因为它写的是 `[L, W, T + H]`，压着参数算，板变厚它自动跟着变成 20。
   这就是参数化断言和硬编码断言（`[100, 70, 18]`）的区别。
2. **体积与质量断言红了**。它们写的是具体数字（黄金基准），料变多了自然对不上——
   这正是它们该做的事：**提醒你"东西变了，确认一下"**。

所以正确做法不是删断言，而是确认新尺寸没问题后，更新这两个基准值，让 `check` 恢复全绿。
`--write` 才会写回文件，默认只给你看 diff，避免误改。

> 想直接看差异而不改文件？`python -m forma diff old.forma new.forma` 给的是**语义差异**
> （哪个参数变了、哪个特征的结构变了），不是文本 diff。

## 8. 第 7 步：交付

```bash
python -m forma pack step4.forma -o motor-plate.fma
python -m forma verify motor-plate.fma
```

```
motor-plate.fma
  源码哈希一致: 是
  语义哈希一致: 是
  model.json     valid
  geometry.3mf   valid
  thumb.png      valid
```

`.fma` 里只有 `source.forma` 是真源，几何与缩略图都是**可重建缓存**。
别人拿到它，直接 `python -m forma check motor-plate.fma` 就能验证，不用解包。

## 9. 常见坑速查

| 现象 | 原因 | 处理 |
|---|---|---|
| `E_GEOM: box 的圆角 r 超出范围（需 0 ≤ 2r ≤ 6）` | `r` 作用于全部 12 条棱，`2r` 不能超过最短边 | 减小 `r`；本例 R=3 正好等于板厚的一半 |
| 凸台一半陷进板里 | `cyl` 以中心为原点 | 中心放到 `T + H/2` |
| 孔没打穿 / 布尔后表面有破面 | 刀具与料恰好等长 | 刀具比料长 2~10mm |
| 断言全红但形状看着对 | 断言里的基准过期 | 按新的实测值更新基准，而不是删掉断言 |
| `E_FUNC: 未知函数 "cly"` | 拼错 | hint 会提示"是不是 cyl?" |

## 10. 之后去哪

- [GUIDE.md](GUIDE.md)：系统的方法（参数化、布尔顺序、阵列与镜像、出图取舍）
- [SPEC.md](SPEC.md)：语法与语义的权威定义（含错误码表）
- `examples/`：三个更像真实零件的例子（圆盘、L 支架、法兰）
- 用 AI 协作：如果把 `mcp_server.py` 接上，模型可以用 `forma_outline` 读、`forma_patch` 改、
  `forma_check` 验、`forma_render` 看——一次调用只动一行，还带校验结果。

---

## 附：本教程的实际产物

| 阶段 | 文件 | 体积（mm³） | 说明 |
|---|---|---|---|
| 1 | `examples/tutorial/step1-plate.forma` | 40,574 | 只有底板 |
| 2 | `examples/tutorial/step2-boss.forma` | 49,037 | 加凸台，总高 18 |
| 3 | `examples/tutorial/step3-holes.forma` | 41,801 | 打 1 个通孔 + 4 个安装孔 |
| 4 | `examples/tutorial/step4-final.forma` | 44,812 | 参数化 + 4 条断言 |

预览：`out/tutorial/step1-plate.png`、`step2-boss.png`、`step3-holes.png`，
工程图：`out/tutorial/step4-drawing.png`。
