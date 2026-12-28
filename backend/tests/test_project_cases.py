"""测试侧项目外壳（P3）：用例归属项目。

需求：
- 项目下的用例按版本目录存放：test_cases/<version>/{xlsx, cases.json}
- 可以把当前 session 的用例存入项目（新增版本或覆盖同一版本）
- 可以从项目把某个版本的用例加载到 session
- 项目 test 块的 active_case_version 随保存更新
- 不涉及 session 的传统流程（无 project_id）保持原有行为
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile

import pytest

from app.core import creator_store


@pytest.fixture()
def tmp_base(monkeypatch):
    d = tempfile.mkdtemp(prefix="p3cases_")
    monkeypatch.setattr(creator_store, "BASE_DIR", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _project(project_type: str = "test") -> dict:
    return creator_store.create_project("P3 测试项目", project_type=project_type)


CASES = [
    {"case_id": "C001", "source_sheet": "功能测试", "row_number": 2,
     "description": "起流", "test_steps": "nvsipl_camera", "expected_result": "正常出流"},
    {"case_id": "C002", "source_sheet": "功能测试", "row_number": 3,
     "description": "拔插", "test_steps": "插拔模组", "expected_result": "恢复出流"},
]


def test_save_cases_creates_version(tmp_base):
    project = _project()
    pid = project["project_id"]

    info = creator_store.save_test_cases(pid, CASES, version="v1")
    assert info["version"] == "v1"
    assert info["case_count"] == 2

    vdir = os.path.join(creator_store.test_cases_dir(pid), "v1")
    assert os.path.isfile(os.path.join(vdir, "cases.json"))
    with open(os.path.join(vdir, "cases.json"), encoding="utf-8") as f:
        saved = json.load(f)
    assert [c["case_id"] for c in saved] == ["C001", "C002"]

    # active_case_version 更新 + case_versions 追加
    fresh = creator_store.get_project(pid)
    assert fresh["test"]["active_case_version"] == "v1"
    assert "v1" in fresh["test"]["case_versions"]


def test_save_cases_keeps_existing_versions(tmp_base):
    project = _project()
    pid = project["project_id"]

    creator_store.save_test_cases(pid, CASES, version="v1")
    creator_store.save_test_cases(pid, [CASES[0]], version="v2")

    fresh = creator_store.get_project(pid)
    assert fresh["test"]["case_versions"] == ["v1", "v2"]
    assert fresh["test"]["active_case_version"] == "v2"
    # v1 仍然存在
    assert os.path.isfile(os.path.join(creator_store.test_cases_dir(pid), "v1", "cases.json"))


def test_save_cases_same_version_overwrites(tmp_base):
    project = _project()
    pid = project["project_id"]

    creator_store.save_test_cases(pid, CASES, version="v1")
    creator_store.save_test_cases(pid, [CASES[1]], version="v1")

    loaded = creator_store.load_test_cases(pid, "v1")
    assert [c["case_id"] for c in loaded] == ["C002"]
    fresh = creator_store.get_project(pid)
    # 重复版本不重复登记
    assert fresh["test"]["case_versions"].count("v1") == 1


def test_load_cases_default_active_version(tmp_base):
    project = _project()
    pid = project["project_id"]
    creator_store.save_test_cases(pid, CASES, version="v1")

    assert [c["case_id"] for c in creator_store.load_test_cases(pid)] == ["C001", "C002"]


def test_list_case_versions(tmp_base):
    project = _project()
    pid = project["project_id"]
    creator_store.save_test_cases(pid, CASES, version="v1")
    creator_store.save_test_cases(pid, CASES, version="v2")
    assert creator_store.list_case_versions(pid) == ["v1", "v2"]


def test_load_missing_version_returns_empty(tmp_base):
    project = _project()
    pid = project["project_id"]
    assert creator_store.load_test_cases(pid, "nope") == []
    assert creator_store.list_case_versions(pid) == []


def test_cases_not_saved_on_non_test_project(tmp_base):
    """scope 未启用 SWE.6 且无 test 块的项目，save_test_cases 拒绝。"""
    from app.core import project_schema as ps
    project = _project("aspice")
    pid = project["project_id"]
    got = creator_store.get_project(pid)
    got["scope"] = ps.normalize_scope(
        {"swe1": {"enabled": True}, "swe6": {"enabled": False}}, legacy_infer=True)
    creator_store.save_project(got)
    with pytest.raises(ValueError):
        creator_store.save_test_cases(pid, CASES, version="v1")
