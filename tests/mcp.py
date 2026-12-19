# -*- coding: utf-8 -*-
"""用真实 JSON-RPC 驱动 MCP 服务器，验证协议与六个工具。

运行：python tests/mcp.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass

SRC_PATH = os.path.join(ROOT, "examples", "disc.forma")
with open(SRC_PATH, encoding="utf-8") as fh:
    SRC = fh.read()

CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn

    return deco


class Client:
    def __init__(self):
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        self.p = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "mcp_server.py")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=ROOT,
            env=env,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self.id = 0

    def send(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.id += 1
            msg["id"] = self.id
        self.p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.p.stdin.flush()
        if notify:
            return None
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("服务器提前退出")
            resp = json.loads(line)
            if resp.get("id") == msg["id"]:
                return resp

    def call(self, name, args):
        r = self.send("tools/call", {"name": name, "arguments": args})
        if "error" in r:
            raise RuntimeError(r["error"])
        res = r["result"]
        texts = [c["text"] for c in res["content"] if c["type"] == "text"]
        payload = texts[0] if texts else ""
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            data = payload
        return res, data

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()


C = Client()


@case("initialize 返回协议版本、tools 能力与 serverInfo")
def _():
    r = C.send("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                              "clientInfo": {"name": "test", "version": "0"}})
    res = r["result"]
    assert res["protocolVersion"] == "2024-11-05"
    assert "tools" in res["capabilities"]
    assert res["serverInfo"]["name"] == "forma"
    C.send("notifications/initialized", None, notify=True)
    return res["serverInfo"]["version"]


@case("tools/list 暴露 6 个工具且都有 inputSchema")
def _():
    r = C.send("tools/list")
    tools = r["result"]["tools"]
    names = sorted(t["name"] for t in tools)
    assert len(tools) == 6, names
    for t in tools:
        assert t["description"] and t["inputSchema"]["type"] == "object"
    return ",".join(n.replace("forma_", "") for n in names)


@case("forma_outline 给出参数/特征/断言/根")
def _():
    _, d = C.call("forma_outline", {"source": SRC})
    assert d["hash"] and d["roots"] == ["disc"]
    assert len(d["params"]) == 6 and len(d["features"]) == 4
    assert d["params"][0]["doc"], "文档注释应带出"
    return "%d params, %d features, %d asserts" % (len(d["params"]), len(d["features"]), len(d["asserts"]))


@case("forma_check 对合法模型返回 ok=true")
def _():
    _, d = C.call("forma_check", {"source": SRC})
    assert d["ok"] is True and d["failed"] == 0
    return "%d asserts" % len(d["asserts"])


@case("forma_patch 改参数 → 返回新源码 + diff + 校验（断言仍成立）")
def _():
    # R1 是螺栓分布圆半径，不影响外形与体积断言
    _, d = C.call("forma_patch", {"source": SRC, "ops": [{"op": "set", "name": "R1", "value": 52}]})
    assert "R1 = 52" in d["source"], d["source"][:200]
    assert d["changed_lines"] >= 1
    assert d["check"]["ok"] is True, d["check"]
    assert d["hash"] != C.call("forma_check", {"source": SRC})[1]["hash"]
    assert d["diff"].startswith("--- before"), d["diff"][:80]
    return "changed_lines=%d" % d["changed_lines"]


@case("forma_patch 改板厚会触发断言过期（断言的价值）")
def _():
    _, d = C.call("forma_patch", {"source": SRC, "ops": [{"op": "set", "name": "T", "value": 8}]})
    assert d["check"]["ok"] is False
    bad = [a for a in d["check"]["asserts"] if not a["ok"]]
    assert bad and "size(disc)" in bad[0]["text"], bad
    return "触发 %d 条断言失效" % len(bad)


@case("forma_patch 的 append 能加断言并立刻校验")
def _():
    _, d = C.call("forma_patch", {
        "source": SRC,
        "ops": [{"op": "append", "text": 'assert volume(disc) > 1000000, "故意失败"'}],
    })
    assert d["check"]["ok"] is False
    assert d["check"]["asserts"][-1]["ok"] is False
    return "捕获到故意失败"


@case("forma_patch 对不存在的参数给出可修复错误")
def _():
    res, d = C.call("forma_patch", {"source": SRC, "ops": [{"op": "set", "name": "NOPE", "value": 1}]})
    assert res["isError"] is True
    assert d["error"]["code"] == "E_PATCH"
    assert "append" in (d["error"]["hint"] or "")
    return d["error"]["code"]


@case("forma_check 对语法错误返回 E_* 且带 hint")
def _():
    res, d = C.call("forma_check", {"source": "forma 0.1\nb = cly(r=1,h=1)\n"})
    assert res["isError"] is True
    assert d["error"]["code"] == "E_FUNC"
    return d["error"]["code"]


@case("forma_diff 识别参数变化")
def _():
    _, d = C.call("forma_diff", {"a_source": SRC, "b_source": SRC.replace("T  = 5", "T  = 8")})
    assert d["changed"] >= 1
    kinds = [x["kind"] for x in d["diffs"]]
    assert "param" in kinds, kinds
    return "changed=%d" % d["changed"]


@case("forma_build 导出文件并返回度量")
def _():
    _, d = C.call("forma_build", {"source": SRC, "formats": "3mf", "out": os.path.join(ROOT, "out", "_mcp")})
    assert d["files"] and os.path.exists(d["files"][0])
    assert d["metrics"]["triangles"] > 1000
    return "%d tri, %.0f mm³" % (d["metrics"]["triangles"], d["metrics"]["volume"])


@case("forma_render 返回 image 内容块")
def _():
    res, d = C.call("forma_render", {"source": SRC, "size": 240})
    imgs = [c for c in res["content"] if c["type"] == "image"]
    assert imgs and imgs[0]["mimeType"] == "image/png"
    assert len(imgs[0]["data"]) > 1000
    return "png base64 %d chars" % len(imgs[0]["data"])


def main():
    ok = 0
    print("Forma MCP 服务器测试（stdio JSON-RPC）")
    print("=" * 64)
    try:
        for name, fn in CASES:
            try:
                detail = fn()
                print("  [PASS] %-44s %s" % (name, detail))
                ok += 1
            except Exception as e:  # noqa: BLE001
                print("  [FAIL] %-44s %s" % (name, e))
    finally:
        C.close()
    print("-" * 64)
    print("%d/%d 通过" % (ok, len(CASES)))
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
