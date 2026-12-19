# -*- coding: utf-8 -*-
"""`.fma` 容器测试：打包、校验、篡改检测、自愈、可复现。

运行：python tests/pack.py
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass

from forma import pack  # noqa: E402
from forma.pack import MANIFEST, SOURCE  # noqa: E402

CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn

    return deco


SRC_PATH = os.path.join(ROOT, "examples", "disc.forma")
with open(SRC_PATH, encoding="utf-8") as fh:
    SRC = fh.read()

TMP = os.path.join(ROOT, ".tmp_pack")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)


def fma(name="t.fma"):
    return os.path.join(TMP, name)


def _read_members(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def _write_members(path, members):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in members.items():
            z.writestr(n, b)


@case("pack 产出源码 + manifest + 语义摘要 + 几何 + 缩略图")
def _():
    r = pack.pack(SRC, fma("a.fma"))
    m = _read_members(r["file"])
    for name in (SOURCE, MANIFEST, "model.json", "geometry.3mf", "thumb.png"):
        assert name in m, name
    man = json.loads(m[MANIFEST].decode("utf-8"))
    assert man["hash"] == r["hash"]
    assert man["source_sha256"] == hashlib.sha256(SRC.encode("utf-8")).hexdigest()
    return "members=%d" % len(m)


@case("verify 对未改动的包判为有效")
def _():
    path = fma("b.fma")
    pack.pack(SRC, path)
    v = pack.verify(path)
    assert v["source_matches"] and v["hash_matches"], v
    assert v["stale_cache"] is False
    assert all(x == "valid" for x in v["cache"].values()), v["cache"]
    return "ok"


@case("篡改源码后 verify 能检出缓存过期")
def _():
    path = fma("c.fma")
    pack.pack(SRC, path)
    m = _read_members(path)
    m[SOURCE] = SRC.replace("T  = 5", "T  = 8").encode("utf-8")
    _write_members(path, m)  # manifest 仍是旧的
    v = pack.verify(path)
    assert v["source_matches"] is False, v
    assert v["stale_cache"] is True
    assert v["cache"]["geometry.3mf"] == "stale"
    return "detected"


@case("open 自愈：重建几何并写回容器")
def _():
    path = fma("d.fma")
    pack.pack(SRC, path)
    m = _read_members(path)
    m[SOURCE] = SRC.replace("T  = 5", "T  = 8").encode("utf-8")
    _write_members(path, m)
    outdir = os.path.join(TMP, "d_out")
    r = pack.open_fma(path, outdir)
    assert r["rebuilt"] is True, r
    for name in ("source.forma", "geometry.3mf", "thumb.png"):
        assert os.path.exists(os.path.join(outdir, name)), name
    v = pack.verify(path)
    assert v["stale_cache"] is False and v["ok"], v
    return "rebuilt+healed"


@case("check 可直接跑 .fma，无需解包")
def _():
    from forma.cli import main

    path = fma("e.fma")
    pack.pack(SRC, path)
    rc = main(["check", path])
    assert rc == 0, rc
    return "ok"


@case("缓存可丢弃：删掉几何后 open 会重建")
def _():
    path = fma("f.fma")
    pack.pack(SRC, path)
    m = _read_members(path)
    m.pop("geometry.3mf", None)
    m.pop("thumb.png", None)
    _write_members(path, m)
    r = pack.open_fma(path, None)
    assert r["rebuilt"] is True
    assert "geometry.3mf" in _read_members(path)
    return "ok"


@case("打包可复现：同一源码 + 固定 SOURCE_DATE_EPOCH 得到相同字节")
def _():
    os.environ["SOURCE_DATE_EPOCH"] = "1700000000"
    try:
        a, b = fma("g1.fma"), fma("g2.fma")
        # 容器内的 Title 取文件名，所以显式指定同一个 name 才是同内容
        pack.pack(SRC, a, name="disc")
        pack.pack(SRC, b, name="disc")
        ha = hashlib.sha256(open(a, "rb").read()).hexdigest()
        hb = hashlib.sha256(open(b, "rb").read()).hexdigest()
        assert ha == hb, (ha, hb)
        return ha[:12]
    finally:
        os.environ.pop("SOURCE_DATE_EPOCH", None)


@case("语义哈希与源码内联的 .forma 一致")
def _():
    import forma

    path = fma("h.fma")
    r = pack.pack(SRC, path)
    assert forma.evaluate(SRC).hash() == r["hash"]
    return r["hash"]


def main():
    ok = 0
    print("Forma .fma 容器测试")
    print("=" * 64)
    try:
        for name, fn in CASES:
            try:
                detail = fn()
                print("  [PASS] %-46s %s" % (name, detail))
                ok += 1
            except Exception as e:  # noqa: BLE001
                print("  [FAIL] %-46s %s" % (name, e))
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("-" * 64)
    print("%d/%d 通过" % (ok, len(CASES)))
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
