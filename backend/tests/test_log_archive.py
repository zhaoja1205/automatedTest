"""日志归档单测：完整日志按 ``<日志基目录>/<Sheet>/<用例编号>/<时间>/`` 另存一份。"""
import json
import os
import sys
from types import SimpleNamespace

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.executor_adapter import (  # noqa: E402
    ExecutorAdapter, _LOG_TRUNCATED_NOTE,
)
from app.core.log_archive import (  # noqa: E402
    archive_base_dir,
    archive_case_logs,
    case_archive_dir,
    safe_dir_name,
)
from app.core.log_store import (  # noqa: E402
    log_base_dir,
    log_case_dir,
    resolve_case_log_dir,
)
from app.core.terminal_log import (  # noqa: E402
    MANIFEST_SUFFIX, TERMINAL_LOG_SUFFIX,
)


def _workspace(enabled=True, max_kb=0):
    """最小工作区替身：默认开启归档、内部日志不限制。"""
    return SimpleNamespace(
        case_log_max_kb=max_kb,
        log_archive_enabled=enabled,
    )


def _case(case_id="TC1", sheet="功能测试", row=15):
    return SimpleNamespace(
        case_id=case_id, source_sheet=sheet, row_number=row,
        log_file="", log_archive_file="",
    )


def _result():
    return SimpleNamespace(log_file="")


def _adapter(tmp_path, *, enabled=True, max_kb=0, log_base=None):
    return ExecutorAdapter(
        None, None, workspace=_workspace(enabled=enabled, max_kb=max_kb),
        log_dir=str(tmp_path / "logs"),
        log_base=str(tmp_path / "archive") if log_base is None else log_base,
    )


# ---- 目录名与归档目录 ----

def test_safe_dir_name_rejects_path_separators():
    assert safe_dir_name("N/A") == "N_A"
    assert safe_dir_name("功能\\测试") == "功能_测试"
    assert safe_dir_name("  a.b  ") == "a.b"
    # 「.」「..」不能当目录名，回退到占位名
    assert safe_dir_name("..", fallback="未命名") == "未命名"
    assert safe_dir_name("", fallback="未命名") == "未命名"
    # 超长名字截断，避免超长路径
    assert len(safe_dir_name("x" * 200)) == 60


def test_archive_base_dir_requires_enabled_and_log_base(tmp_path):
    base = str(tmp_path)
    assert archive_base_dir(_workspace(), base) == base
    assert archive_base_dir(_workspace(enabled=False), base) == ""
    assert archive_base_dir(_workspace(), "") == ""


def test_archive_base_dir_expands_home_and_relative():
    resolved = archive_base_dir(_workspace(), "~/logs_archive_x")
    assert resolved == os.path.join(os.path.expanduser("~"), "logs_archive_x")
    assert os.path.isabs(resolved)


def test_case_archive_dir_layout_is_sheet_then_case(tmp_path):
    target = case_archive_dir(_workspace(), "功能测试", "TC1", str(tmp_path))
    assert target == os.path.join(str(tmp_path), "功能测试", "TC1")


def test_case_archive_dir_without_sheet_skips_level(tmp_path):
    target = case_archive_dir(_workspace(), "", "TC1", str(tmp_path))
    assert target == os.path.join(str(tmp_path), "TC1")


def test_case_archive_dir_disabled_returns_empty(tmp_path):
    assert case_archive_dir(_workspace(enabled=False), "s", "c", str(tmp_path)) == ""
    assert case_archive_dir(_workspace(), "s", "c", "") == ""


def test_log_base_dir_is_scoped_by_client_ip_and_workbook(tmp_path, monkeypatch):
    """日志基目录与图片目录同一套逻辑：日志根 / 前端 IP / 测试用例名称。"""
    monkeypatch.setenv("CASE_LOG_STORAGE_ROOT", str(tmp_path))
    base = log_base_dir("10.0.0.5", "用例A.xlsx")
    assert base == os.path.join(str(tmp_path), "10.0.0.5", "用例A")
    # 不同前端 IP / 不同测试用例互不串台
    assert log_base_dir("10.0.0.6", "用例A.xlsx") != base
    assert log_base_dir("10.0.0.5", "用例B.xlsx") != base


def test_log_case_dir_and_resolve_layout(tmp_path):
    base = str(tmp_path)
    sheet_dir = log_case_dir(base, "功能测试", "TC1")
    assert sheet_dir == os.path.join(base, "功能测试", "TC1")
    os.makedirs(sheet_dir)
    assert resolve_case_log_dir(base, "TC1", "功能测试") == (sheet_dir, "sheet")
    # 旧布局（无 Sheet 层）兜底
    legacy = os.path.join(base, "TC2")
    os.makedirs(legacy)
    assert resolve_case_log_dir(base, "TC2", "功能测试") == (legacy, "legacy")
    # 都不存在时返回新布局路径 + none
    missing = resolve_case_log_dir(base, "TC3", "功能测试")
    assert missing == (os.path.join(base, "功能测试", "TC3"), "none")


# ---- 归档落盘 ----

def test_archive_case_logs_writes_full_content(tmp_path):
    case = _case()
    content = "HEAD\n" + "\n".join(f"line {i:04d}" for i in range(3000))
    base = str(tmp_path)

    status, detail, stem = archive_case_logs(
        _workspace(), case, log_content=content, log_base=base)

    assert status == "ok" and stem
    # 单条用例文件夹内部按执行时间建子文件夹
    target = os.path.join(base, "功能测试", "TC1", stem, f"{stem}.log")
    assert os.path.isfile(target)
    with open(target, encoding="utf-8") as f:
        saved = f.read()
    # 归档内容不做任何截断：开头结尾都在
    assert saved == content
    assert "HEAD" in saved and "line 2999" in saved
    assert os.path.dirname(target) in detail


def test_archive_case_logs_disabled_writes_nothing(tmp_path):
    status, detail, stem = archive_case_logs(
        _workspace(enabled=False), _case(), log_content="x", log_base=str(tmp_path))
    assert status == "disabled"
    assert stem == ""
    assert not os.path.exists(os.path.join(str(tmp_path), "功能测试"))


def test_archive_case_logs_same_second_gets_unique_stem(tmp_path):
    """同一用例同一秒内重复归档时追加序号，不覆盖上一次的日志。"""
    base = str(tmp_path)
    first = archive_case_logs(_workspace(), _case(), log_content="FIRST", log_base=base)
    second = archive_case_logs(_workspace(), _case(), log_content="SECOND", log_base=base)

    assert first[0] == second[0] == "ok"
    stem1, stem2 = first[2], second[2]
    assert stem1 != stem2
    case_dir = os.path.join(base, "功能测试", "TC1")
    assert os.path.isdir(os.path.join(case_dir, stem1))
    assert os.path.isdir(os.path.join(case_dir, stem2))
    with open(os.path.join(case_dir, stem1, f"{stem1}.log"), encoding="utf-8") as f:
        assert f.read() == "FIRST"
    with open(os.path.join(case_dir, stem2, f"{stem2}.log"), encoding="utf-8") as f:
        assert f.read() == "SECOND"


def test_archive_case_logs_reuse_stem_overwrites(tmp_path):
    """复用基名时覆盖同一份归档，目录里只留一条用例的一套日志。"""
    base = str(tmp_path)
    status, _detail, stem = archive_case_logs(
        _workspace(), _case(), log_content="FIRST", log_base=base)
    assert status == "ok"
    status, _detail, stem2 = archive_case_logs(
        _workspace(), _case(), log_content="FIRST+SECOND", reuse_stem=stem, log_base=base)

    assert status == "ok" and stem2 == stem
    case_dir = os.path.join(base, "功能测试", "TC1")
    assert os.listdir(case_dir) == [stem]
    target = os.path.join(case_dir, stem)
    assert [n for n in os.listdir(target) if n.endswith(".log")] == [f"{stem}.log"]
    with open(os.path.join(target, f"{stem}.log"), encoding="utf-8") as f:
        assert f.read() == "FIRST+SECOND"


def test_archive_case_logs_copies_terminal_logs(tmp_path):
    case = _case()
    term_a = tmp_path / "run.终端A.term.log"
    term_a.write_text("A output", encoding="utf-8")

    status, detail, stem = archive_case_logs(
        _workspace(), case, log_content="LOG",
        terminal_paths={"终端A": str(term_a)}, terminal_labels=["终端A", "终端B"],
        log_base=str(tmp_path / "archive"))

    assert status == "ok"
    target = tmp_path / "archive" / "功能测试" / "TC1" / stem
    expected = target / f"{stem}.终端A{TERMINAL_LOG_SUFFIX}"
    assert expected.is_file()
    assert expected.read_text(encoding="utf-8") == "A output"
    # 缺失文件的终端跳过，不影响其余归档
    assert not (target / f"{stem}.终端B{TERMINAL_LOG_SUFFIX}").exists()
    assert "1 个终端日志" in detail


def test_archive_case_logs_copies_sibling_terminal_logs(tmp_path):
    """未显式传终端文件时，按内部日志基名复制同名终端日志与清单。"""
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    log_file = log_dir / "TC1_20260101_000000.log"
    log_file.write_text("internal", encoding="utf-8")
    (log_dir / "TC1_20260101_000000.终端A.term.log").write_text(
        "A body", encoding="utf-8")
    (log_dir / f"TC1_20260101_000000{MANIFEST_SUFFIX}").write_text(
        json.dumps({"terminals": [{"label": "终端A", "file": "x"}]}),
        encoding="utf-8")

    status, _detail, stem = archive_case_logs(
        _workspace(), _case(), log_content="LOG",
        log_file=str(log_file), log_base=str(tmp_path / "archive"))

    assert status == "ok"
    target = tmp_path / "archive" / "功能测试" / "TC1" / stem
    copied = sorted(os.listdir(target))
    assert f"{stem}.log" in copied
    assert f"{stem}.终端A{TERMINAL_LOG_SUFFIX}" in copied
    assert f"{stem}{MANIFEST_SUFFIX}" in copied
    assert (target / f"{stem}.终端A{TERMINAL_LOG_SUFFIX}").read_text(
        encoding="utf-8") == "A body"


def test_archive_case_logs_swallows_write_errors(tmp_path):
    """归档失败只返回错误说明，不抛异常影响执行。"""
    blocker = tmp_path / "blocker"
    blocker.write_text("not a dir", encoding="utf-8")
    status, detail, stem = archive_case_logs(
        _workspace(), _case(), log_content="x", log_base=str(blocker))
    assert status == "error" and stem == ""
    assert "失败" in detail


# ---- 执行器集成 ----

def test_write_case_log_archives_untruncated_content(tmp_path):
    """内部日志被上限截断，归档文件仍保留完整日志。"""
    adapter = _adapter(tmp_path, max_kb=1)
    case = _case()
    content = "\n".join(f"line {i:04d}" for i in range(2000))

    path = adapter._write_case_log(case, _result(), content)
    with open(path, encoding="utf-8") as f:
        internal = f.read()
    assert internal.startswith(_LOG_TRUNCATED_NOTE)
    assert "line 0000" not in internal

    case_dir = tmp_path / "archive" / "功能测试" / "TC1"
    run_dirs = os.listdir(case_dir)
    assert len(run_dirs) == 1
    target = case_dir / run_dirs[0]
    archived = [n for n in os.listdir(target)]
    assert len(archived) == 1 and archived[0].endswith(".log")
    with open(target / archived[0],
              encoding="utf-8") as f:
        assert f.read() == content
    assert case.log_archive_file


def test_write_case_log_append_keeps_full_archive_and_single_file(tmp_path):
    """追加写入（执行异常）不会给同一次执行多出一个归档文件。"""
    adapter = _adapter(tmp_path, max_kb=1)
    case = _case()
    result = _result()

    path = adapter._write_case_log(case, result, "FIRST\n" + "a" * 900)
    path = adapter._write_case_log(
        case, result, "[执行异常] boom\n", log_file=path, append=True)

    case_dir = tmp_path / "archive" / "功能测试" / "TC1"
    run_dirs = os.listdir(case_dir)
    assert len(run_dirs) == 1
    target = case_dir / run_dirs[0]
    logs = [n for n in os.listdir(target) if n.endswith(".log")]
    assert len(logs) == 1
    with open(target / logs[0], encoding="utf-8") as f:
        archived = f.read()
    # 内部日志被截断，归档保留两次写入的完整内容
    assert archived.startswith("FIRST")
    assert "[执行异常] boom" in archived
    assert _LOG_TRUNCATED_NOTE not in archived


def test_write_case_log_no_archive_when_disabled(tmp_path):
    adapter = _adapter(tmp_path, enabled=False)
    case = _case()
    adapter._write_case_log(case, _result(), "LOG")
    assert not os.path.exists(tmp_path / "archive")
    assert case.log_archive_file == ""


def test_rerun_same_case_starts_new_archive_file(tmp_path):
    """同一条用例重跑时重新归档，不覆盖上一轮的日志。"""
    adapter = _adapter(tmp_path)
    case = _case()

    adapter._reset_archive_state(case)
    adapter._write_case_log(case, _result(), "RUN1")

    adapter._reset_archive_state(case)
    adapter._write_case_log(case, _result(), "RUN2")

    case_dir = tmp_path / "archive" / "功能测试" / "TC1"
    run_dirs = sorted(os.listdir(case_dir))
    assert len(run_dirs) == 2
    contents = []
    for run_dir in run_dirs:
        logs = [n for n in os.listdir(case_dir / run_dir) if n.endswith(".log")]
        assert len(logs) == 1
        contents.append((case_dir / run_dir / logs[0]).read_text(encoding="utf-8"))
    assert sorted(contents) == ["RUN1", "RUN2"]
