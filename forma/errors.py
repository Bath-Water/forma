# -*- coding: utf-8 -*-
"""Forma 的错误类型：给机器读的错误，而不是给人猜的错误。"""

from __future__ import annotations


class FormaError(Exception):
    """带源码位置与修复提示的语言/求值错误。

    设计要点：错误信息本身是给模型看的"下一 token 提示"，
    因此必须包含 location / code / hint 三个可解析字段。
    """

    def __init__(self, msg, line=None, col=None, hint=None, code="E_SYNTAX"):
        super().__init__(msg)
        self.msg = msg
        self.line = line
        self.col = col
        self.hint = hint
        self.code = code

    def to_dict(self):
        return {
            "code": self.code,
            "line": self.line,
            "col": self.col,
            "message": self.msg,
            "hint": self.hint,
        }

    def __str__(self):
        loc = "line %s" % self.line if self.line else "<unknown>"
        if self.col:
            loc += ":%s" % self.col
        text = "%s %s: %s" % (self.code, loc, self.msg)
        if self.hint:
            text += "\n  hint: %s" % self.hint
        return text
