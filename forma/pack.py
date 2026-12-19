# -*- coding: utf-8 -*-
"""`.fma` 容器：源码是真源，几何/缩略图是可丢弃缓存（SPEC §11）。

设计要点：
  * 缓存必须**可重建**，且**过期可检出**（源码被改过就重建）；
  * 打包结果尽量**可复现**（成员按名排序、zip 时间戳固定）；
  * `.fma` 可以直接喂给 check / outline / build，无需手动解包。
"""

from __future__ import annotations

import hashlib
import json
import os
import zipfile
from datetime import datetime, timezone
from io import BytesIO

from . import __version__, out
from .errors import FormaError

SOURCE = "source.forma"
MANIFEST = "manifest.json"
MODEL = "model.json"
GEOMETRY = "geometry.3mf"
THUMB = "thumb.png"

# 固定 zip 时间戳，保证同样内容得到同样字节
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _stamp() -> str:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch:
        return datetime.fromtimestamp(int(epoch), tz=timezone.utc).isoformat(timespec="seconds")
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_zip(path: str, members: dict) -> None:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, members[name])
    with open(path, "wb") as fh:
        fh.write(buf.getvalue())


def _read_zip(path: str) -> dict:
    try:
        with zipfile.ZipFile(path, "r") as z:
            return {n: z.read(n) for n in z.namelist()}
    except zipfile.BadZipFile:
        raise FormaError("%s 不是合法的 .fma（zip）" % path, code="E_CONTAINER", hint="用 forma pack 重新生成")


# ---------------------------------------------------------------- 打包
def pack(src_text: str, out_path: str, name: str | None = None, geometry: bool = True,
         thumb: bool = True, panel: int = 320) -> dict:
    """把源码打成一个 .fma；几何与缩略图作为可重建缓存写入。"""
    from .eval import Evaluator
    from .parser import parse

    prog = parse(src_text)
    ev = Evaluator(prog)
    model = ev.run()
    ev.check()

    name = name or os.path.splitext(os.path.basename(out_path))[0]
    h = model.hash()
    members: dict[str, bytes] = {SOURCE: src_text.encode("utf-8")}

    manifest = {
        "format": "forma",
        "version": "0.1",
        "hash": h,
        "source_sha256": _sha(src_text),
        "units": model.units,
        "parts": [n for n, _ in model.roots()],
        "tool": "forma-py/%s" % __version__,
        "created": _stamp(),
        "cache": {},
    }

    if geometry:
        node = model.root()
        m = model.mesh(node)
        members[GEOMETRY] = out.three_mf_bytes(m, name)
        manifest["cache"][GEOMETRY] = True
        manifest["metrics"] = {
            "volume": round(m["volume"], 3),
            "area": round(m["area"], 3),
            "triangles": int(len(m["T"])),
            "res": round(m["res"], 4),
            "backend": m.get("backend", "voxel"),
            "genus": m.get("genus"),
        }
        if thumb:
            members[THUMB] = out.png_bytes(m, panel)
            manifest["cache"][THUMB] = True

    members[MODEL] = json.dumps(
        {
            "hash": h,
            "units": model.units,
            "params": [{"name": n, "value": v} for n, v in model.params()],
            "features": [
                {
                    "name": n,
                    "summary": node.summary(),
                    "size": [round(float(x), 3) for x in (node.bounds()[1] - node.bounds()[0])],
                }
                for n, node in model.features()
            ],
            "asserts": [{"line": r["line"], "text": r["text"], "ok": r["ok"]} for r in model.asserts],
            "roots": [n for n, _ in model.roots()],
        },
        ensure_ascii=False,
        indent=1,
    ).encode("utf-8")

    members[MANIFEST] = json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8")
    _write_zip(out_path, members)
    return {"file": out_path, "hash": h, "members": sorted(members), "manifest": manifest}


# ---------------------------------------------------------------- 读取
def is_fma(path: str) -> bool:
    return path.lower().endswith(".fma")


def read_source(path: str) -> str:
    """既能读 .forma，也能直接读 .fma 里的源码。"""
    if is_fma(path):
        data = _read_zip(path)
        if SOURCE not in data:
            raise FormaError("%s 缺少 %s" % (path, SOURCE), code="E_CONTAINER")
        return data[SOURCE].decode("utf-8")
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def inspect(path: str) -> dict:
    data = _read_zip(path)
    if MANIFEST not in data:
        raise FormaError("%s 缺少 manifest.json" % path, code="E_CONTAINER")
    return {
        "manifest": json.loads(data[MANIFEST].decode("utf-8")),
        "members": {n: len(v) for n, v in sorted(data.items())},
    }


def verify(path: str) -> dict:
    """检查容器：源码哈希是否与 manifest 一致、缓存是否过期、能否重新求值。"""
    from .eval import Evaluator
    from .parser import parse

    data = _read_zip(path)
    man = json.loads(data.get(MANIFEST, b"{}").decode("utf-8"))
    src = data[SOURCE].decode("utf-8")
    src_sha = _sha(src)
    entry = {
        "file": path,
        "ok": True,
        "source_sha256": src_sha,
        "manifest_sha256": man.get("source_sha256"),
        "source_matches": src_sha == man.get("source_sha256"),
        "cache": {},
    }
    try:
        prog = parse(src)
        ev = Evaluator(prog)
        model = ev.run()
        entry["hash"] = model.hash()
        entry["hash_matches"] = model.hash() == man.get("hash")
    except FormaError as e:
        entry["ok"] = False
        entry["error"] = str(e)
        entry["hash_matches"] = False

    stale = not (entry["source_matches"] and entry["hash_matches"])
    entry["stale_cache"] = stale
    for name in (MODEL, GEOMETRY, THUMB):
        entry["cache"][name] = "missing" if name not in data else ("stale" if stale else "valid")
    return entry


def open_fma(path: str, out_dir: str | None = None, rebuild: bool = True) -> dict:
    """展开并自愈：缓存过期就重建，并把修好的容器写回原文件。"""
    data = _read_zip(path)
    src = data[SOURCE].decode("utf-8")
    man = json.loads(data.get(MANIFEST, b"{}").decode("utf-8"))

    result = {"file": path, "rebuilt": False, "written": []}
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        p = os.path.join(out_dir, SOURCE)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(src)
        result["written"].append(p)

    check = verify(path)
    if rebuild and (check["stale_cache"] or GEOMETRY not in data):
        name = os.path.splitext(os.path.basename(path))[0]
        pack(src, path, name=name, geometry=True, thumb=True)
        result["rebuilt"] = True
        data = _read_zip(path)

    if out_dir:
        for member in (MODEL, GEOMETRY, THUMB):
            if member in data:
                p = os.path.join(out_dir, member)
                with open(p, "wb") as fh:
                    fh.write(data[member])
                result["written"].append(p)
    result["hash"] = man.get("hash")
    return result
