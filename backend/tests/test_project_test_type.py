"""测试侧项目外壳（P1）：project_type="test" 的支持。

需求：
- 项目可以有第三种类型 test，与 aspice / creator 并列；
- test 项目在 project.json 里有 test 块，存 profile / 用例版本 / 执行归属；
- 目录结构 test_cases/ 与 test_runs/ 随项目创建；
- 历史项目（无 project_type、无 test 块）不能被误判成 test。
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
    """把 creator_store.BASE_DIR 指向临时目录，避免污染 runtime/。"""
    d = tempfile.mkdtemp(prefix="creator_test_")
    monkeypatch.setattr(creator_store, "BASE_DIR", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def test_create_test_project(tmp_base):
    project = creator_store.create_project("悟空软件测试", project_type="test")
    assert project["project_type"] == "test"
    assert project["name"] == "悟空软件测试"
    test_block = project.get("test")
    assert isinstance(test_block, dict)
    # 关键字段存在，允许空值
    for key in ("profile", "active_case_version", "case_versions", "board"):
        assert key in test_block

    # 目录：test_cases / test_runs 已建
    pid = project["project_id"]
    assert os.path.isdir(creator_store.test_cases_dir(pid))
    assert os.path.isdir(creator_store.test_runs_dir(pid))


def test_list_projects_filter_test(tmp_base):
    creator_store.create_project("A", project_type="aspice")
    creator_store.create_project("B", project_type="test")
    creator_store.create_project("C", project_type="creator")

    tests = creator_store.list_projects(project_type="test")
    assert [p["name"] for p in tests] == ["B"]
    # 其他类型不受影响
    assert [p["name"] for p in creator_store.list_projects(project_type="aspice")] == ["A"]
    assert [p["name"] for p in creator_store.list_projects(project_type="creator")] == ["C"]


def test_explicit_test_without_block_gets_default(tmp_base):
    """显式 project_type=test 但 project.json 里没有 test 块 → 读时补默认。"""
    pid = "abcdef123456"
    os.makedirs(os.path.join(tmp_base, pid), exist_ok=True)
    with open(os.path.join(tmp_base, pid, "project.json"), "w", encoding="utf-8") as f:
        json.dump({"project_id": pid, "project_type": "test", "name": "裸项目"}, f)

    project = creator_store.get_project(pid)
    assert project["test"]["active_case_version"] == ""
    # 目录也应补齐
    assert os.path.isdir(creator_store.test_cases_dir(pid))
    assert os.path.isdir(creator_store.test_runs_dir(pid))


def test_legacy_project_not_inferred_as_test(tmp_base):
    """历史项目（无 project_type、无 test 块）不能被误判成 test。"""
    pid = "legacy000001"
    os.makedirs(os.path.join(tmp_base, pid), exist_ok=True)
    with open(os.path.join(tmp_base, pid, "project.json"), "w", encoding="utf-8") as f:
        json.dump({"project_id": pid, "name": "旧项目", "functional_cases": []}, f)

    assert creator_store._project_type(creator_store.get_project(pid)) == "creator"


def test_infer_test_from_block(tmp_base):
    """有 test 块但没写 project_type 的历史文件 → 推断为 test。"""
    pid = "infer0000001"
    os.makedirs(os.path.join(tmp_base, pid), exist_ok=True)
    data = {"project_id": pid, "name": "推断", "test": {"profile": "p.yaml"}}
    with open(os.path.join(tmp_base, pid, "project.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    assert creator_store._project_type(creator_store.get_project(pid)) == "test"


def test_aspice_project_unchanged(tmp_base):
    """ASPICE 项目判定不因新增 test 分支受影响。"""
    project = creator_store.create_project("ASPICE 项目", project_type="aspice")
    assert project["project_type"] == "aspice"
    assert creator_store.list_projects(project_type="test") == []
