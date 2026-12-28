"""用例版本管理改进：删除版本（拦截 active）、指定版本上传、执行写入 case_version。"""
import pytest

from app.core import creator_store


def _cases(n: int = 1) -> list[dict]:
    return [
        {"case_id": f"C{i:03d}", "description": f"case {i}", "source_sheet": "功能测试"}
        for i in range(1, n + 1)
    ]


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    return creator_store.create_project("ver-project", project_type="test")


def test_delete_case_version_removes_dir_and_registration(project):
    pid = project["project_id"]
    creator_store.save_test_cases(pid, _cases(1), version="v1")
    creator_store.save_test_cases(pid, _cases(2), version="v2")

    info = creator_store.delete_case_version(pid, "v1")
    assert info["version"] == "v1"
    assert creator_store.list_case_versions(pid) == ["v2"]
    test_block = (creator_store.get_project(pid) or {}).get("test") or {}
    assert test_block["case_versions"] == ["v2"]
    assert test_block["active_case_version"] == "v2"


def test_delete_active_version_rejected(project):
    pid = project["project_id"]
    creator_store.save_test_cases(pid, _cases(1), version="v1")
    creator_store.save_test_cases(pid, _cases(2), version="v2")  # active = v2

    with pytest.raises(ValueError):
        creator_store.delete_case_version(pid, "v2")
    # 被拒后目录与登记都不变
    assert creator_store.list_case_versions(pid) == ["v1", "v2"]
    assert creator_store.load_test_cases(pid, "v2")


def test_delete_missing_version_raises(project):
    pid = project["project_id"]
    creator_store.save_test_cases(pid, _cases(1), version="v1")
    with pytest.raises(FileNotFoundError):
        creator_store.delete_case_version(pid, "v9")


def _disable_swe6(pid: str) -> None:
    from app.core import project_schema as ps
    project = creator_store.get_project(pid)
    project["scope"] = ps.normalize_scope(
        {"swe1": {"enabled": True}, "swe6": {"enabled": False}}, legacy_infer=True)
    creator_store.save_project(project)


def test_delete_version_on_non_test_project_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    proj = creator_store.create_project("aspice-x", project_type="aspice")
    _disable_swe6(proj["project_id"])
    with pytest.raises(ValueError):
        creator_store.delete_case_version(proj["project_id"], "v1")


def test_manual_version_override_on_upload(project):
    """手动指定版本号后，以后的自动递增不能撞号覆盖它。"""
    pid = project["project_id"]
    creator_store.save_test_cases(pid, _cases(1), version="2026-12-baseline")
    creator_store.save_test_cases(pid, _cases(2), version="v1")

    versions = creator_store.list_case_versions(pid)
    assert versions == ["2026-12-baseline", "v1"]
    test_block = (creator_store.get_project(pid) or {}).get("test") or {}
    assert test_block["active_case_version"] == "v1"
    assert len(creator_store.load_test_cases(pid, "2026-12-baseline")) == 1


def test_next_version_skips_taken_numbers(project):
    """自动递增用"最大 vN + 1"，删掉中途版本后也不会复用旧编号。"""
    pid = project["project_id"]
    creator_store.save_test_cases(pid, _cases(1), version="v1")
    creator_store.save_test_cases(pid, _cases(2), version="v3")

    # 最大已用编号是 3，下一个必须是 v4（不是被占用的 v2）
    assert creator_store.next_case_version(pid) == "v4"

    creator_store.save_test_cases(pid, _cases(3), version="v4")
    assert creator_store.next_case_version(pid) == "v5"


def test_next_version_on_empty_project(project):
    assert creator_store.next_case_version(project["project_id"]) == "v1"


def test_set_active_case_version(project):
    """显式把某个已有版本设为生效版本（点击加载即切 active）。"""
    pid = project["project_id"]
    creator_store.save_test_cases(pid, _cases(1), version="v1")
    creator_store.save_test_cases(pid, _cases(2), version="v2")
    assert ((creator_store.get_project(pid) or {}).get("test") or {})["active_case_version"] == "v2"

    info = creator_store.set_active_case_version(pid, "v1")
    assert info["version"] == "v1"
    test_block = (creator_store.get_project(pid) or {}).get("test") or {}
    assert test_block["active_case_version"] == "v1"
    # 版本目录与登记都不受影响
    assert creator_store.list_case_versions(pid) == ["v1", "v2"]
    assert len(creator_store.load_test_cases(pid, "v1")) == 1


def test_set_active_case_version_missing_raises(project):
    pid = project["project_id"]
    creator_store.save_test_cases(pid, _cases(1), version="v1")
    with pytest.raises(FileNotFoundError):
        creator_store.set_active_case_version(pid, "v9")


def test_set_active_case_version_on_non_test_project_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    proj = creator_store.create_project("aspice-y", project_type="aspice")
    _disable_swe6(proj["project_id"])
    with pytest.raises(ValueError):
        creator_store.set_active_case_version(proj["project_id"], "v1")


def test_set_active_then_delete_old_active_allowed(project):
    """切 active 之后，原来的生效版本应当可以被删除。"""
    pid = project["project_id"]
    creator_store.save_test_cases(pid, _cases(1), version="v1")
    creator_store.save_test_cases(pid, _cases(2), version="v2")  # active = v2
    creator_store.set_active_case_version(pid, "v1")
    creator_store.delete_case_version(pid, "v2")
    assert creator_store.list_case_versions(pid) == ["v1"]
