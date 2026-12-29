"""项目独立存储：每个项目一个目录，执行历史 / 报告 / 图片 / 日志 / 工程数据落入项目内。

- 项目目录 ``runtime/creator_projects/<项目名>/`` 下自带 output / swe1_sources /
  swe3 / case_images / case_logs / logs 等子目录；
- 执行历史与报告写 ``<项目目录>/test_runs/history.db``，旧全局库仍可读；
- 用例图片 / 日志按项目目录定位，项目目录没有时回退旧全局目录；
- 项目删除时随项目目录一并清理。
"""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from app.core import creator_store, engineering_store, history_store, image_store, log_store
from app.core.history_store import HistoryStore, ProjectHistoryRouter
from app.core.test_case import TestCase


@pytest.fixture()
def project_base(tmp_path, monkeypatch):
    base = tmp_path / "runtime" / "creator_projects"
    monkeypatch.setattr(creator_store, "BASE_DIR", str(base))
    return base


def _run(run_id: str, project_id: str = "", started_at: str = "2026-12-28 10:00:00") -> dict:
    return {
        "run_id": run_id,
        "session_id": "s" * 32,
        "project_id": project_id,
        "case_version": "v1",
        "status": "finished",
        "started_at": started_at,
        "ended_at": "2026-12-28 10:01:00",
        "duration_seconds": 60,
        "excel_filename": "cases.xlsx",
        "excel_path": "",
        "sheets_used": "功能测试",
        "tester_name": "tester",
        "test_version": "v1",
        "total_count": 1,
        "pass_count": 1,
        "fail_count": 0,
        "block_count": 0,
        "na_count": 0,
        "nt_count": 0,
        "review_count": 0,
        "pass_rate": 100.0,
    }


def _result(run_id: str, case_id: str = "C1", status: str = "Pass") -> dict:
    return {
        "run_id": run_id,
        "case_id": case_id,
        "case_key": f"功能测试:1:{case_id}",
        "source_sheet": "功能测试",
        "row_number": 1,
        "description": "用例描述",
        "status": status,
    }


def _report(report_id: str, run_id: str | None) -> dict:
    return {
        "report_id": report_id,
        "run_id": run_id,
        "title": f"报告 {report_id}",
        "report_type": "summary",
        "format": "html",
        "content": "{}",
        "total_count": 1,
        "pass_count": 1,
        "fail_count": 0,
        "pass_rate": 100.0,
        "tester_name": "tester",
        "test_version": "v1",
    }


# ---- 项目目录结构 ----


def test_create_project_builds_project_subdirs(project_base):
    project = creator_store.create_project("统一项目", project_type="unified")
    pid = project["project_id"]

    for path_fn in (
        creator_store.output_dir,
        creator_store.swe1_sources_dir,
        creator_store.swe3_dir,
        creator_store.case_images_dir,
        creator_store.case_logs_dir,
        creator_store.project_logs_dir,
        creator_store.test_cases_dir,
        creator_store.test_runs_dir,
    ):
        assert os.path.isdir(path_fn(pid)), path_fn.__name__

    # SWE.3 目录统一由 creator_store 派生，和项目目录在一起
    assert engineering_store.swe3_dir(pid) == creator_store.swe3_dir(pid)


def test_aspice_project_also_gets_common_project_subdirs(project_base):
    project = creator_store.create_project("ASPICE 项目", project_type="aspice")
    pid = project["project_id"]
    for path_fn in (
        creator_store.output_dir,
        creator_store.swe1_sources_dir,
        creator_store.swe3_dir,
        creator_store.case_images_dir,
        creator_store.case_logs_dir,
        creator_store.project_logs_dir,
    ):
        assert os.path.isdir(path_fn(pid)), path_fn.__name__


def test_project_folder_uses_project_name(project_base):
    project = creator_store.create_project("我的项目", project_type="unified")
    pid = project["project_id"]
    folder = creator_store.project_dir(pid)
    assert os.path.basename(folder) == "我的项目"
    assert os.path.isfile(os.path.join(folder, "project.json"))
    assert os.path.basename(folder) != pid

    # 同名项目追加序号，project_id 分别可定位
    second = creator_store.create_project("我的项目", project_type="unified")
    assert os.path.basename(creator_store.project_dir(second["project_id"])) == "我的项目 (2)"
    assert creator_store.get_project(pid)["project_id"] == pid
    assert creator_store.get_project(second["project_id"])["project_id"] == second["project_id"]


def test_project_folder_sanitizes_name(project_base):
    project = creator_store.create_project('a/b:c*d?e"f<g>h|i', project_type="aspice")
    folder = os.path.basename(creator_store.project_dir(project["project_id"]))
    assert folder == "a_b_c_d_e_f_g_h_i"
    assert os.path.isdir(creator_store.project_dir(project["project_id"]))

    unnamed = creator_store.create_project("   ", project_type="aspice")
    assert os.path.basename(creator_store.project_dir(unnamed["project_id"])) == "未命名项目"


def test_legacy_id_folder_compat_and_migrates_on_save(project_base):
    pid = "legacy123456"
    pdir = project_base / pid
    pdir.mkdir(parents=True)
    (pdir / "project.json").write_text(
        '{"project_id": "legacy123456", "project_type": "aspice", "name": "旧项目"}',
        encoding="utf-8",
    )

    assert creator_store.project_exists(pid) is True
    assert creator_store.get_project(pid)["name"] == "旧项目"
    assert creator_store.project_dir(pid) == os.path.abspath(str(pdir))

    project = creator_store.get_project(pid)
    project["name"] = "旧项目"
    creator_store.save_project(project)
    assert not pdir.exists()
    assert os.path.basename(creator_store.project_dir(pid)) == "旧项目"
    assert os.path.isfile(os.path.join(creator_store.project_dir(pid), "project.json"))


def test_project_rename_moves_folder_keeping_data(project_base):
    project = creator_store.create_project("旧名字", project_type="unified")
    pid = project["project_id"]
    old_dir = creator_store.project_dir(pid)
    marker = os.path.join(creator_store.swe3_dir(pid), "keep.txt")
    os.makedirs(os.path.dirname(marker), exist_ok=True)
    with open(marker, "w", encoding="utf-8") as f:
        f.write("x")

    project["name"] = "新名字"
    creator_store.save_project(project)
    new_dir = creator_store.project_dir(pid)
    assert not os.path.isdir(old_dir)
    assert os.path.basename(new_dir) == "新名字"
    assert os.path.isfile(os.path.join(new_dir, "swe3", "keep.txt"))
    assert creator_store.get_project(pid)["name"] == "新名字"


# ---- 执行历史 / 报告按项目路由 ----


def test_history_router_writes_each_project_to_its_own_db(project_base, tmp_path):
    pid_a = creator_store.create_project("A", project_type="unified")["project_id"]
    pid_b = creator_store.create_project("B", project_type="unified")["project_id"]
    router = ProjectHistoryRouter(legacy_db_path=str(tmp_path / "legacy_history.db"))

    router.save_run(_run("r_a", pid_a, "2026-12-28 10:00:00"), [_result("r_a")])
    router.save_run(_run("r_b", pid_b, "2026-12-28 11:00:00"), [_result("r_b")])
    router.save_run(_run("r_legacy", "", "2026-12-28 09:00:00"), [])

    assert os.path.isfile(creator_store.history_db_path(pid_a))
    assert os.path.isfile(creator_store.history_db_path(pid_b))
    assert os.path.isfile(router.legacy_db_path)

    runs_a, total_a = router.list_runs(project_id=pid_a)
    assert total_a == 1 and runs_a[0]["run_id"] == "r_a"

    all_runs, total_all = router.list_runs()
    assert total_all == 3
    assert [r["run_id"] for r in all_runs] == ["r_b", "r_a", "r_legacy"]

    # 按 run_id 定位到对应项目的库
    assert router.get_run("r_b")["project_id"] == pid_b
    assert router.get_run_results("r_a")[0]["case_id"] == "C1"

    cmp_result = router.compare_runs("r_a", "r_b")
    assert cmp_result["run1"]["run_id"] == "r_a"
    assert cmp_result["summary"]["total"] == 1


def test_history_router_keeps_legacy_global_records_readable(project_base, tmp_path):
    pid = creator_store.create_project("A", project_type="unified")["project_id"]
    legacy_path = str(tmp_path / "legacy_history.db")
    legacy = HistoryStore(legacy_path)
    legacy.save_run(_run("old_unowned", "", "2026-12-01 10:00:00"), [])
    # 老版本写进全局库但带 project_id 的记录也应归属该项目
    legacy.save_run(_run("old_project_run", pid, "2026-12-02 10:00:00"), [])
    legacy.save_report(_report("old_report", "old_project_run"))

    router = ProjectHistoryRouter(legacy_db_path=legacy_path)
    runs, total = router.list_runs(project_id=pid)
    assert total == 1 and runs[0]["run_id"] == "old_project_run"
    assert router.get_run("old_unowned") is not None

    all_runs, total_all = router.list_runs()
    assert total_all == 2

    reports, report_total = router.list_reports(project_id=pid)
    assert report_total == 1 and reports[0]["report_id"] == "old_report"
    assert router.get_report("old_report") is not None


def test_reports_follow_project_and_include_merged_reports(project_base, tmp_path):
    pid = creator_store.create_project("A", project_type="unified")["project_id"]
    router = ProjectHistoryRouter(legacy_db_path=str(tmp_path / "legacy_history.db"))
    router.save_run(_run("r1", pid), [_result("r1")])

    # 关联执行记录的报告落到该执行记录所在的库
    router.save_report(_report("rep_run", "r1"))
    # 合并 / 摘要报告没有 run_id，带 project_id 时落到项目库
    merged = {**_report("rep_merged", None), "project_id": pid}
    router.save_report(merged)

    reports, total = router.list_reports(project_id=pid)
    assert total == 2
    assert {r["report_id"] for r in reports} == {"rep_run", "rep_merged"}
    assert router.list_reports(project_id="nope") == ([], 0)
    assert router.delete_report("rep_merged") is True
    assert router.list_reports(project_id=pid)[1] == 1


def test_history_router_delete_and_project_delete_cleanup(project_base, tmp_path):
    pid = creator_store.create_project("A", project_type="unified")["project_id"]
    router = ProjectHistoryRouter(legacy_db_path=str(tmp_path / "legacy_history.db"))
    router.save_run(_run("r1", pid), [_result("r1")])
    router.save_run(_run("r2", pid), [_result("r2")])

    deleted = router.delete_runs_batch(["r1", "r2"])
    assert deleted == 2
    assert router.list_runs(project_id=pid)[1] == 0

    router.save_run(_run("r3", pid), [_result("r3")])
    assert creator_store.delete_project(pid) is True
    assert not os.path.isdir(creator_store.project_dir(pid))
    assert router.get_run("r3") is None


# ---- 图片 / 日志项目目录 ----


def test_image_and_log_storage_roots_follow_project(project_base):
    pid = creator_store.create_project("A", project_type="unified")["project_id"]

    image_root = image_store.image_storage_root(pid)
    log_root = log_store.log_storage_root(pid)
    assert os.path.abspath(image_root) == os.path.abspath(creator_store.case_images_dir(pid))
    assert os.path.abspath(log_root) == os.path.abspath(creator_store.case_logs_dir(pid))

    image_base = image_store.image_base_dir("10.0.0.5", "用例A.xlsx", pid)
    log_base = log_store.log_base_dir("10.0.0.5", "用例A.xlsx", pid)
    assert image_base.startswith(os.path.abspath(creator_store.case_images_dir(pid)))
    assert log_base.startswith(os.path.abspath(creator_store.case_logs_dir(pid)))

    roots = log_store.allowed_log_roots()
    assert os.path.abspath(creator_store.case_logs_dir(pid)) in roots
    assert os.path.abspath(creator_store.project_logs_dir(pid)) in roots


def test_routes_session_paths_and_legacy_fallback(project_base, tmp_path, monkeypatch):
    from app.api import routes

    pid = creator_store.create_project("A", project_type="unified")["project_id"]
    workbook = "用例A.xlsx"
    session = SimpleNamespace(
        session_id="s" * 32,
        project_id=pid,
        test_cases=[],
        excel_path=f"uploads/sid/{workbook}",
        client_ip="10.0.0.5",
        workspace=SimpleNamespace(
            log_archive_enabled=False,
            workbook_name=workbook,
            excel_path=f"uploads/sid/{workbook}",
        ),
    )
    request = SimpleNamespace(headers={}, client=SimpleNamespace(host="10.0.0.5"))

    image_base = routes._session_image_base(session, request, workbook)
    log_base = routes._session_log_base(session, request, workbook)
    assert image_base.startswith(os.path.abspath(creator_store.case_images_dir(pid)))
    assert log_base.startswith(os.path.abspath(creator_store.case_logs_dir(pid)))

    # 会话用例日志 / 执行过程日志都写到项目目录下
    assert routes._session_case_log_dir(session).startswith(
        os.path.abspath(creator_store.project_logs_dir(pid))
    )
    exec_root = routes._session_execution_log_write_root(session, log_base)
    assert exec_root.startswith(os.path.abspath(creator_store.case_logs_dir(pid)))
    assert exec_root in routes._session_execution_log_roots(session, request, workbook)

    # 旧全局目录里已有图片 / 日志时，项目目录找不到会回退旧目录
    legacy_img_root = tmp_path / "legacy_images"
    legacy_log_root = tmp_path / "legacy_logs"
    monkeypatch.setenv("CASE_IMAGE_STORAGE_ROOT", str(legacy_img_root))
    monkeypatch.setenv("CASE_LOG_STORAGE_ROOT", str(legacy_log_root))
    legacy_img_dir = image_store.case_image_dir(
        image_store.image_base_dir("10.0.0.5", workbook), "C1", "功能测试"
    )
    legacy_log_dir = log_store.log_case_dir(
        log_store.log_base_dir("10.0.0.5", workbook), "功能测试", "C1"
    )
    os.makedirs(legacy_img_dir)
    os.makedirs(legacy_log_dir)

    resolved_img, img_layout = routes._resolve_case_image_dir(
        session, request, "C1", "功能测试", workbook
    )
    assert (resolved_img, img_layout) == (legacy_img_dir, "sheet")
    resolved_log, log_layout = routes._resolve_case_log_dir(
        session, request, "C1", "功能测试", workbook
    )
    assert (resolved_log, log_layout) == (legacy_log_dir, "sheet")


# ---- 执行记录保存：写项目库并留存结果 Excel ----


def test_save_run_to_history_writes_project_db_and_excel(project_base, tmp_path, monkeypatch):
    from app.api import routes

    pid = creator_store.create_project("A", project_type="unified")["project_id"]
    router = ProjectHistoryRouter(legacy_db_path=str(tmp_path / "legacy_history.db"))
    monkeypatch.setattr(history_store, "_instance", router)

    src_excel = tmp_path / "uploads" / "sid" / "cases.xlsx"
    src_excel.parent.mkdir(parents=True)
    src_excel.write_bytes(b"fake-xlsx")

    session = SimpleNamespace(
        session_id="s" * 32,
        project_id=pid,
        excel_path=str(src_excel),
        workspace=SimpleNamespace(tester_name="tester", test_version="v1"),
        case_version="v1",
        client_ip="",
        _stop_requested=False,
    )
    task = SimpleNamespace(
        task_id="a" * 32,
        started_at="2026-12-28T10:00:00",
        ended_at="2026-12-28T10:01:00",
        status="finished",
    )
    case = TestCase(
        case_id="C1",
        case_key="功能测试:1:C1",
        source_sheet="功能测试",
        row_number=1,
        description="用例描述",
        status="Pass",
        selected=True,
    )
    result = SimpleNamespace(
        match_reason="ok", log_file="", duration=1.0,
    )

    routes._save_run_to_history(session, task, [case], [result])

    assert os.path.isfile(creator_store.history_db_path(pid))
    assert not os.path.exists(router.legacy_db_path)
    run = router.get_run("a" * 32)
    assert run is not None and run["project_id"] == pid
    retained = run["excel_path"]
    assert retained.startswith(
        os.path.abspath(os.path.join(creator_store.test_runs_dir(pid), "a" * 32))
    )
    assert os.path.isfile(retained)
    assert os.path.isfile(os.path.join(os.path.dirname(retained), "cases.xlsx"))
    assert router.get_run_results("a" * 32)[0]["case_id"] == "C1"
