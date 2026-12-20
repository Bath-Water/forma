# -*- coding: utf-8 -*-
"""制图规范档（GB / ISO）。

数值来源（可核对）：
  * GB/T 14689-2008 图纸幅面与格式：留边、对中符号
  * GB/T 10609.1-2008 标题栏：180×56 mm，位于右下角
  * GB/T 4457.4-2002 图线：粗:细 = 2:1
  * GB/T 14691-1993 字体：字高取 1.8/2.5/3.5/5/7/10/14/20
  * GB/T 4458.1-2002 视图：第一角投影
  * GB/T 4458.4-2003 尺寸注法：尺寸界线超出 2~3mm、箭头长约 3~5 倍线宽

参考实现（GitHub）：
  * XiaoGuai23/cad-operations-skill 的 gb-mechanical.yaml（2:1 = 0.70/0.35，180×56 标题栏）
  * gb-cad-figure 的图框/标注规则（对中符号、数字白底、一张图最多 3 种字号）

**这不是标准的完整复刻**，只是把可量化的常见取值固化成默认档；
发放正式图纸前请按项目要求核对。ISO 档给出对照，方便看出差异。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Standard:
    name: str
    # 图幅留边（mm）：装订边、其余三边
    margin_bind: float
    margin_other: float
    # 线宽（mm）：粗实线/细实线
    thick: float
    thin: float
    # 字号（mm）：正文/尺寸数字、标题栏、图名——一张图最多三种，符合 GB 习惯
    h_text: float
    h_title: float
    h_name: float
    # 尺寸标注
    dim_overshoot: float      # 尺寸界线超出尺寸线
    dim_gap: float            # 尺寸线与轮廓的间隙
    arrow_len: float
    # 剖面线与中心线
    hatch_spacing: float
    center_extend: float
    # 标题栏
    title_w: float
    title_h: float
    font_family: str


GB = Standard(
    name="gb",
    margin_bind=25.0,
    margin_other=5.0,
    thick=0.7,
    thin=0.35,
    h_text=3.5,
    h_title=5.0,
    h_name=7.0,
    dim_overshoot=2.0,
    dim_gap=1.0,
    arrow_len=3.0,
    hatch_spacing=2.5,
    center_extend=3.0,
    title_w=180.0,
    title_h=56.0,
    font_family="simfang",
)

ISO = Standard(
    name="iso",
    margin_bind=20.0,
    margin_other=10.0,
    thick=0.5,
    thin=0.25,
    h_text=3.5,
    h_title=5.0,
    h_name=7.0,
    dim_overshoot=2.0,
    dim_gap=1.0,
    arrow_len=3.5,
    hatch_spacing=3.0,
    center_extend=2.0,
    title_w=180.0,
    title_h=56.0,
    font_family="msyh",
)

PROFILES = {"gb": GB, "iso": ISO}


def get_profile(name: str | None) -> Standard:
    if not name:
        return GB
    key = name.lower()
    if key not in PROFILES:
        raise ValueError("未知制图规范 %r（可用：%s）" % (name, ", ".join(sorted(PROFILES))))
    return PROFILES[key]
