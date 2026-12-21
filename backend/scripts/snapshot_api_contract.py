#!/usr/bin/env python3
"""P0 兼容基线快照：对只读接口录 JSON 契约快照，P1 后对比只允许新增字段。

用法：
    python scripts/snapshot_api_contract.py --out tests/fixtures/contract_baseline.json
    python scripts/snapshot_api_contract.py --check tests/fixtures/contract_baseline.json

只调用只读接口（不触发任何 save_project / 迁移写盘）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

os.chdir(_BACKEND_DIR)

SESSION_ID = "0" * 32


def _client():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app, headers={"X-Session-ID": SESSION_ID})


def _shape(value, depth: int = 0):
    """把响应折叠成结构骨架：类型 + 字典键集合（递归有限层）。"""
    if depth > 4:
        return type(value).__name__
    if isinstance(value, dict):
        return {k: _shape(v, depth + 1) for k, v in sorted(value.items())}
    if isinstance(value, list):
        if not value:
            return []
        return [_shape(value[0], depth + 1)]
    return type(value).__name__


def collect() -> dict:
    c = _client()
    out: dict = {}

    def rec(name: str, method: str, url: str):
        r = c.request(method, url)
        try:
            body = r.json()
        except Exception:
            body = r.text[:200]
        out[name] = {"status": r.status_code, "shape": _shape(body)}

    rec("aspice.projects", "GET", "/api/aspice/projects")
    rec("test.projects", "GET", "/api/projects")

    base = Path(_BACKEND_DIR) / "runtime" / "creator_projects"
    pids = sorted(d.name for d in base.iterdir() if (d / "project.json").is_file()) if base.is_dir() else []
    out["_project_ids"] = pids
    for pid in pids:
        rec(f"aspice.project.{pid}.info", "GET", f"/api/aspice/projects/{pid}/info")
        rec(f"aspice.project.{pid}.trace.ready", "GET", f"/api/aspice/projects/{pid}/trace/ready")
        rec(f"aspice.project.{pid}.trace.model", "GET", f"/api/aspice/projects/{pid}/trace/model")
        rec(f"aspice.project.{pid}.trace.matrix", "GET", f"/api/aspice/projects/{pid}/trace/matrix")
    return out


def _diff(old, new, path: str = "") -> list[str]:
    """旧快照里有的键/类型在新快照里必须保留；新增键允许。"""
    diffs: list[str] = []
    if isinstance(old, dict) and isinstance(new, dict):
        for k in old:
            if k not in new:
                diffs.append(f"{path}.{k}: 缺失")
            else:
                diffs.extend(_diff(old[k], new[k], f"{path}.{k}"))
        return diffs
    if isinstance(old, list) and isinstance(new, list):
        if old and new:
            return _diff(old[0], new[0], f"{path}[]")
        return []
    if old != new:
        diffs.append(f"{path}: 类型/值变化 {old!r} -> {new!r}")
    return diffs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="写出快照路径")
    ap.add_argument("--check", help="与已有快照对比")
    args = ap.parse_args(argv)

    snap = collect()
    if args.out:
        Path(args.out).write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写出快照: {args.out}（{len(snap)} 项）")
    if args.check:
        old = json.loads(Path(args.check).read_text(encoding="utf-8"))
        diffs = _diff(old, snap)
        if diffs:
            print(f"发现 {len(diffs)} 处不兼容变化：")
            for d in diffs[:50]:
                print("  -", d)
            return 1
        print("契约快照兼容：无删除/类型变化")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
