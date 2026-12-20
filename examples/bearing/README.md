# 6202 轴承组：轴 + 轴承 + 轴承座

一套完整的传动配合件，用来演示**多个零件如何用同一份源码口径对齐并做干涉检查**。

![轴承座](out/bearing/housing-drawing.png)

## 一、零件与规格

### 6202 深沟球轴承（标准件）

| 参数 | 数值 |
|---|---|
| 内径 d | 15 mm |
| 外径 D | 35 mm |
| 宽度 B | 11 mm |
| 倒角 r_min | 0.6 mm |
| 基本额定动/静载荷 | 8.06 kN / 3.75 kN |
| 参考质量 | ≈ 45 g |

**建模口径**：按**外包络**建成一个整体环（Ø35/Ø15 × 11，四面 0.6 倒角）。
真实的滚道、钢球、保持架不在 v0.1 的表达范围内——对安装尺寸、配合、干涉来说它们也不影响判断。
所以本模型的体积是实心环的 8577 mm³，质量 67 g，**比真实轴承重**，这是刻意的简化，不是算错。

### 轴承座（自制件）

| 参数 | 数值 | 说明 |
|---|---|---|
| 底板 | 120 × 80 × 10，四角 R5 | 法兰安装 |
| 座孔 | Ø35（H7 名义） | 与轴承外径配合 |
| 座体 | 外径 Ø55，长 26 | 轴线沿 Y |
| 中心高 | 40 | 孔心到底面 |
| 挡肩 | 两端 Ø44 × 3 | 放挡圈/密封，兼作轴向定位 |
| 安装孔 | 4 × Ø9 | M8 通孔，中心距 90 × 56 |
| 包络 | 120 × 80 × 67.5 | |

### 轴（自制件）

| 参数 | 数值 | 说明 |
|---|---|---|
| 轴颈 | Ø15 × 14（k6 名义） | 配轴承内孔；长度 14 > 轴承宽 11，让轴肩贴住内圈端面 |
| 轴肩 | Ø22 × 6 | 内圈轴向定位面 |
| 轴身 | Ø20 × 60 | |
| 轴端 | Ø16 × 10 | 两端 C1 倒角 |
| 总长 | 90 | |

## 二、配合关系

| 配合处 | 名义尺寸 | 常用公差带 | 说明 |
|---|---|---|---|
| 轴承内圈 ↔ 轴颈 | Ø15 | 轴 k6 / 轴承 P0 | 过渡配合，靠轴肩定位 |
| 轴承外圈 ↔ 座孔 | Ø35 | 座孔 H7 / 轴承 P0 | 间隙很小的过渡配合，可轴向游动 |
| 轴承端面 ↔ 挡肩 | 宽 11 | 座孔长 26 | 两端各留 7.5 mm 空间放挡圈 |

**v0.1 不含公差带**：文件里只有名义尺寸，`H7`/`k6` 记在注释和本表里。
公差属于 `drafting` 层（v0.3），现在不要假装支持。

## 三、文件

| 文件 | 内容 | 体积 |
|---|---|---|
| `bearing-6202.forma` | 轴承简化环 | 8 577 mm³ |
| `bearing-housing.forma` | 轴承座 | 129 717 mm³ |
| `shaft.forma` | 轴 | 25 496 mm³ |
| `assembly.forma` | 三者按名义尺寸装配 + 干涉检查 | — |

### 3D 模型（`out/bearing/`）

| 文件 | 内容 | 三角面 | 大小 |
|---|---|---|---|
| `bearing-6202.stl` / `.3mf` | 轴承（居中于原点） | 120 608 | 6.03 MB / 1.17 MB |
| `bearing-housing.stl` / `.3mf` | 轴承座 | 95 236 | 4.76 MB / 0.99 MB |
| `shaft.stl` / `.3mf` | 轴 | 36 552 | 1.83 MB / 0.39 MB |
| `assembly.3mf` | **装配体**：一个文件 3 个 object | 252 396 | 2.56 MB |
| `assembly.png` | 装配等轴测图（按零件着色） | — | 66 KB |

STL 是二进制格式，MM 单位；3MF 带零件名、单位 `millimeter`，可直接拖进切片软件或
Windows 3D 查看器。装配体 3MF 里每个零件是独立 `<object>`，可以单独选中。

```bash
python -m forma build examples/bearing/bearing-6202.forma   --out out/bearing --formats stl,3mf,png
python -m forma build examples/bearing/bearing-housing.forma --out out/bearing --formats stl,3mf,png
python -m forma build examples/bearing/shaft.forma          --out out/bearing --formats stl,3mf,png
python -m forma build examples/bearing/assembly.forma       --out out/bearing --formats 3mf --assembly --only-assembly
python examples/bearing/render_assembly.py                   # 装配等轴测图
python tests/verify_models.py                                # 校验：三角数 / 包围盒 / 体积 / 对象数
```

```bash
python -m forma check examples/bearing/bearing-6202.forma
python -m forma check examples/bearing/bearing-housing.forma
python -m forma check examples/bearing/shaft.forma
python -m forma check examples/bearing/assembly.forma      # 干涉检查
python -m forma draw  examples/bearing/bearing-housing.forma -o out/housing --title "轴承座"
```

## 四、装配检查是怎么做的

v0.1 没有装配约束，所以 `assembly.forma` 把三个零件重写一遍、按显式变换摆到位
（同轴、中心高 40），然后**用交集体积验证**：

```forma
import "bearing-6202.forma" as bearing6202
import "bearing-housing.forma" as housing_part
import "shaft.forma" as shaft_part

bearing = bearing6202.rot("x", 90).move([0, 0, 40])
shaft   = shaft_part.move([0, 0, 40])

assert volume(bearing & housing) < 5, "轴承外圈与座孔干涉"
assert volume(shaft   & bearing) < 5, "轴颈与轴承内孔干涉"
assert volume(shaft   & housing) < 5, "轴与座体干涉"
```

实测三条都是 **0 mm³**。这比看图纸可靠：只要任何一个零件偏轴 0.5 mm，
Ø35 的圆柱相交就会产生上千 mm³ 的交集，断言立刻炸。
换句话说，**交集体积就是这套装配的"同轴度检具"**。

> 这里能写 `volume(a & b)` 而不报错，是因为实现把"空交集"当 0 处理——
> 两个零件表面恰好相切时交集是零测集，体积本来就是 0。

## 五、已知限制

1. **没有公差与 PMI**：H7/k6 只能写在注释里，图纸上没有公差标注（v0.3 的 `drafting` 层）。
2. **轴承是包络件**：不建滚道与钢球，因此质量、转动惯量只能按简化体估算。
3. **无螺栓/挡圈等标准件**：安装孔只做了通孔。
4. **装配约束只有同轴**：`mate()` 解决轴线对齐；平面贴合、角度、自由度求解还没有（v0.3+）。

> `assembly.forma` 已经用 `import` 引用三个零件文件，装配关系用 `mate()` 声明**同轴**，
> 不再有几何复制、也没有手算坐标：改座孔中心高或轴承宽度，装配会自动跟随（hash 也会变）。

## 六、为什么这三个零件适合放在一起演示

它们覆盖了三种典型意图，而且互相用尺寸咬合：

- 轴承是**标准件**——尺寸由标准决定，不能改，只能引用；
- 轴承座是**空间定位件**——中心高、孔距、安装界面决定它能不能装到机架上；
- 轴是**传递件**——轴颈配轴承、轴肩定位、其余部分按强度定。

三者的连接点就是那几个名义尺寸（Ø15、Ø35、11）。
在 Forma 里它们是参数，所以改一处（比如把轴承换成 6203：Ø17/Ø40/12），
受影响的尺寸会立刻在 `check` 里红给你看——这正是把尺寸写成参数的意义。
