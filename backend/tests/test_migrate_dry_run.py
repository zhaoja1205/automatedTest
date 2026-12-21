"""P0 迁移 dry-run：只读报告，零写盘。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "migrate_unify_projects.py"


@pytest.fixture()
def mig():
    spec = importlib.util.spec_from_file_location("migrate_unify_projects", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write(base: Path, pid: str, data: dict) -> Path:
    d = base / pid
    d.mkdir(parents=True, exist_ok=True)
    p = d / "project.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def _hash_tree(base: Path) -> dict[str, str]:
    out = {}
    for root, _dirs, files in os.walk(base):
        for f in files:
            fp = Path(root) / f
            out[str(fp.relative_to(base))] = hashlib.md5(fp.read_bytes()).hexdigest()
    return out


def test_plan_project_aspice(tmp_path, mig):
    p = {"project_id": "a1", "project_type": "aspice",
         "aspice": {"swe1": {"requirements": [{"req_id": "X_001-R001"}]}}}
    plan = mig.plan_project(p)
    assert plan["scope"]["swe1"]["enabled"] is True
    assert plan["scope"]["swe2"]["enabled"] is True
    assert plan["scope"]["swe3"]["enabled"] is True
    assert plan["scope"]["swe4"]["enabled"] is False
    assert plan["scope"]["swe6"]["enabled"] is False
    assert plan["trace_policy"] == "loose"


def test_plan_project_test(tmp_path, mig):
    p = {"project_id": "t1", "project_type": "test", "test": {"criteria": {}}}
    plan = mig.plan_project(p)
    assert plan["scope"]["swe6"]["enabled"] is True
    assert plan["scope"]["swe1"]["enabled"] is False


def test_plan_project_existing_scope_kept(mig):
    p = {"project_id": "s1", "project_type": "unified",
         "scope": {"swe1": {"enabled": True}, "swe6": {"enabled": True}},
         "trace_policy": "strict"}
    plan = mig.plan_project(p)
    assert plan["scope_kept"] is True
    assert plan["trace_policy"] == "strict"
    assert plan["scope"]["swe1"]["enabled"] is True


def test_plan_project_bindings_enable_unit_and_integration(mig):
    p = {"project_id": "b1", "project_type": "unified", "test": {},
         "unit": {"enabled": True, "test_root": "/u"},
         "integration": {"enabled": False, "test_root": ""}}
    plan = mig.plan_project(p)
    assert plan["scope"]["swe4"]["enabled"] is True
    assert plan["scope"]["swe5"]["enabled"] is False
    assert plan["scope"]["swe6"]["enabled"] is True


def test_merge_candidates_reported_not_merged(tmp_path, mig):
    base = tmp_path / "cp"
    _write(base, "a1", {"project_id": "a1", "project_type": "aspice",
                        "name": "相机A", "aspice": {"project_code": "CAM"}})
    _write(base, "t1", {"project_id": "t1", "project_type": "test",
                        "name": "相机A", "test": {}})
    _write(base, "u1", {"project_id": "u1", "name": "相机B", "aspice": {}})
    report = mig.build_report(str(base))
    assert len(report["projects"]) == 3
    assert len(report["merge_candidates"]) == 1
    pair = report["merge_candidates"][0]
    assert {pair["aspice"], pair["test"]} == {"a1", "t1"}


def test_dry_run_writes_nothing(tmp_path, mig):
    base = tmp_path / "cp"
    _write(base, "a1", {"project_id": "a1", "project_type": "aspice",
                        "name": "P", "aspice": {"project_code": "P"}})
    _write(base, "t1", {"project_id": "t1", "project_type": "test",
                        "name": "T", "test": {}})
    before = _hash_tree(base)
    report = mig.build_report(str(base))
    assert report["projects"]
    assert _hash_tree(base) == before


def test_cli_apply_writes_fields_and_backs_up(tmp_path, mig):
    """P1：--apply 写入统一字段、写前备份，且可重复执行（幂等）。"""
    base = tmp_path / "cp"
    p = _write(base, "a1", {"project_id": "a1", "project_type": "aspice",
                            "name": "P", "aspice": {"project_code": "P"}})
    rc = mig.main(["--base-dir", str(base), "--apply"])
    assert rc == 0
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["project_type"] == "aspice"  # 不改旧项目类型
    assert data["scope"]["swe1"]["enabled"] is True
    assert data["scope"]["swe6"]["enabled"] is False
    assert data["trace_policy"] == "loose"
    assert data["unit"] == {"enabled": False, "test_root": ""}
    baks = list(p.parent.glob("project.json.bak-*"))
    assert len(baks) == 1
    # 幂等：第二次 apply 不改写文件、不再新增备份
    mtime = p.stat().st_mtime_ns
    rc2 = mig.main(["--base-dir", str(base), "--apply"])
    assert rc2 == 0
    assert p.stat().st_mtime_ns == mtime
    assert len(list(p.parent.glob("project.json.bak-*"))) == 1


def test_cli_dry_run_json(tmp_path, mig, capsys):
    base = tmp_path / "cp"
    _write(base, "a1", {"project_id": "a1", "project_type": "aspice",
                        "name": "P", "aspice": {}})
    rc = mig.main(["--base-dir", str(base), "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["projects"][0]["project_id"] == "a1"
