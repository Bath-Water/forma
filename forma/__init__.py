# -*- coding: utf-8 -*-
"""Forma —— 以程序表达几何的 CAD 格式（Python 参考实现）。

用法：
    import forma
    model = forma.load("part.forma")
    print(model.hash(), [n for n, _ in model.roots()])

命令行：
    python -m forma check part.forma
"""

import os as _os
import sys as _sys

# 可选依赖（如 manifold3d）放在仓库的 vendor/ 目录，加载时临时加入搜索路径
_VENDOR = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "vendor")
if _os.path.isdir(_VENDOR):
    if _VENDOR not in _sys.path:
        _sys.path.insert(0, _VENDOR)
    if hasattr(_os, "add_dll_directory"):
        try:
            _os.add_dll_directory(_VENDOR)
        except OSError:
            pass

from .errors import FormaError  # noqa: E402
from .eval import Evaluator, Model, evaluate, evaluate_full, load  # noqa: E402
from .parser import parse  # noqa: E402

__all__ = [
    "FormaError",
    "Evaluator",
    "Model",
    "evaluate",
    "evaluate_full",
    "load",
    "parse",
    "__version__",
]
__version__ = "0.1.0"
