"""测试侧平台化（P5）：生成产物落项目 + 生成后按 Profile 自检 Oracle。

需求：
- 用例生成（export-cases）带 project_id 时，把生成结果写入项目 test_cases/<version>/
- 不带 project_id 时保持原有行为（只导出到 exports/）
- 自检：按 Profile 的 criterion_mapping 检查每条用例的预期结果是否可被自动判定，
  找不到对应 Oracle / parse 后无任何信号的标记为 needs_manual
- 自检结果不阻断生成，只作为附加信息返回
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile

import pytest

from app.core import creator_store
from app.core import test_profile


@pytest.fixture()
def tmp_base(monkeypatch):
    d = tempfile.mkdtemp(prefix="p5cases_")
    projects = os.path.join(d, "projects")
    profiles = os.path.join(d, "profiles")
    monkeypatch.setattr(creator_store, "BASE_DIR", projects)
    monkeypatch.setattr(test_profile, "PROFILES_DIR", profiles)
    os.makedirs(profiles, exist_ok=True)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _project(project_type: str = "test") -> dict:
    return creator_store.create_project("P5 测试项目", project_type=project_type)


# ---------------------------------------------------------------- 自检

GENERATED = [
    {"case_key": "k1", "description": "起流",
     "test_steps": "nvsipl_camera -f", "expected_result": "输出 Sensor0_Out0 帧率不低于 25"},
    {"case_key": "k2", "description": "空壳预期",
     "test_steps": "nvsipl_camera -f", "expected_result": "显示相关数据并校验成功"},
    {"case_key": "k3", "description": "异常注入",
     "test_steps": "摘除模组", "expected_result": "返回 0，且日志打印 IMX728_CLKMON_ERROR"},
]


def test_self_check_marks_empty_shell_cases():
    """parse 后没有任何信号的用例 → needs_manual。"""
    from app.core.case_oracle_check import check_cases

    report = check_cases(GENERATED)
    by_key = {row["case_key"]: row for row in report["cases"]}

    assert report["total"] == 3
    assert by_key["k2"]["needs_manual"] is True
    assert by_key["k2"]["reason"]
    # 有技术关键字（帧率）的可以被结构化判定
    assert by_key["k1"]["needs_manual"] is False


def test_self_check_unregistered_criterion_is_manual(monkeypatch):
    """Profile 里查不到对应 Oracle 的判据 → needs_manual。"""
    from app.core.case_oracle_check import check_cases

    empty_profile = {"name": "empty", "criterion_mapping": {}}
    report = check_cases(GENERATED, profile=empty_profile)
    # 映射为空时所有依赖 profile 判据的用例都需要人工
    assert report["manual_count"] >= 1
    assert report["manual_count"] == report["total"]


def test_self_check_counts_summary():
    from app.core.case_oracle_check import check_cases

    report = check_cases(GENERATED)
    assert report["auto_count"] + report["manual_count"] == report["total"]
    assert 0 <= report["auto_ratio"] <= 1


def test_self_check_empty_input():
    from app.core.case_oracle_check import check_cases

    report = check_cases([])
    assert report["total"] == 0
    assert report["cases"] == []
    assert report["auto_ratio"] == 0.0


# ---------------------------------------------------------------- 落项目

def test_generated_cases_saved_to_project(tmp_base):
    pid = _project()["project_id"]
    saved = creator_store.save_generated_cases(pid, GENERATED, version="v1")

    assert saved["version"] == "v1"
    path = os.path.join(creator_store.test_cases_dir(pid), "v1", "cases.json")
    assert os.path.isfile(path)
    with open(path, encoding="utf-8") as f:
        cases = json.load(f)
    assert len(cases) == 3
    # 生成用例的 case_id 会被补齐，避免后续执行时缺 id
    assert all(c.get("case_id") for c in cases)

    project = creator_store.get_project(pid)
    assert project["test"]["active_case_version"] == "v1"
    assert "v1" in project["test"]["case_versions"]


def test_save_generated_cases_rejects_non_test_project(tmp_base):
    """scope 未启用 SWE.6 且无 test 块的项目，生成用例入库拒绝。"""
    from app.core import project_schema as ps
    pid = _project("aspice")["project_id"]
    got = creator_store.get_project(pid)
    got["scope"] = ps.normalize_scope(
        {"swe1": {"enabled": True}, "swe6": {"enabled": False}}, legacy_infer=True)
    creator_store.save_project(got)
    with pytest.raises(ValueError):
        creator_store.save_generated_cases(pid, GENERATED, version="v1")


def test_save_generated_cases_keeps_old_versions(tmp_base):
    pid = _project()["project_id"]
    creator_store.save_generated_cases(pid, GENERATED, version="v1")
    creator_store.save_generated_cases(pid, GENERATED[:1], version="v2")

    versions = creator_store.list_case_versions(pid)
    assert versions == ["v1", "v2"]
    assert len(creator_store.load_test_cases(pid, "v1")) == 3
    assert len(creator_store.load_test_cases(pid, "v2")) == 1
    # 未指定版本时取 active（v2）
    assert len(creator_store.load_test_cases(pid)) == 1
