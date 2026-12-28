"""后端日志目录与下载接口单测：按前端 IP + 测试用例名分目录、打包下载。"""
import asyncio
import io
import os
import sys
import tempfile
import zipfile
from types import SimpleNamespace

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.api import routes  # noqa: E402
from app.core import log_store  # noqa: E402

_CLIENT_IP = "10.0.0.5"
_WORKBOOK = "用例A.xlsx"


def _make_session(test_cases=None, excel_path=None):
    return SimpleNamespace(
        workspace=SimpleNamespace(),
        test_cases=test_cases or [],
        excel_path=excel_path if excel_path is not None else f"uploads/sid/{_WORKBOOK}",
        client_ip="",
    )


def _make_request(session, client_ip: str = _CLIENT_IP):
    return SimpleNamespace(
        state=SimpleNamespace(session=session),
        headers={"x-forwarded-for": client_ip},
        client=SimpleNamespace(host="127.0.0.1"),
    )


def _setup_root(monkeypatch):
    root = tempfile.mkdtemp(prefix="case_log_root_")
    monkeypatch.setenv("CASE_LOG_STORAGE_ROOT", root)
    return root


def _write_case_log(ip: str, workbook: str, sheet: str, case_id: str,
                    run_dir: str = "20261228_100000",
                    files: dict | None = None) -> str:
    case_dir = log_store.log_case_dir(
        log_store.log_base_dir(ip, workbook), sheet, case_id)
    target = os.path.join(case_dir, run_dir)
    os.makedirs(target, exist_ok=True)
    payload = files or {
        f"{run_dir}.log": "full log",
        f"{run_dir}.终端A.term.log": "terminal a",
        f"{run_dir}.terminals.json": "{}",
    }
    for name, content in payload.items():
        with open(os.path.join(target, name), "w", encoding="utf-8") as f:
            f.write(content)
    return target


def test_log_base_dir_is_scoped_by_client_ip_and_workbook(monkeypatch):
    """日志基目录由「前端 IP + 测试用例名称」决定，不同前端/不同用例互不串台。"""
    root = _setup_root(monkeypatch)
    base = log_store.log_base_dir(_CLIENT_IP, _WORKBOOK)
    assert base == os.path.join(root, _CLIENT_IP, "用例A")
    assert log_store.log_base_dir("10.0.0.6", _WORKBOOK) != base
    assert log_store.log_base_dir(_CLIENT_IP, "用例B.xlsx") != base


def test_download_case_logs_zip(monkeypatch):
    _setup_root(monkeypatch)
    _write_case_log(_CLIENT_IP, _WORKBOOK, "功能测试", "001")
    _write_case_log(_CLIENT_IP, _WORKBOOK, "功能测试", "001",
                    run_dir="20261228_110000",
                    files={"20261228_110000.log": "second run"})

    response = asyncio.run(routes.download_case_logs(
        _make_request(_make_session()), "001", sheet="功能测试"))
    assert response.status_code == 200
    assert response.media_type == "application/zip"
    assert "attachment" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
        names = sorted(zf.namelist())
    assert names == [
        "20261228_100000/20261228_100000.log",
        "20261228_100000/20261228_100000.terminals.json",
        "20261228_100000/20261228_100000.终端A.term.log",
        "20261228_110000/20261228_110000.log",
    ]


def test_log_dir_is_scoped_by_client_ip_and_workbook(monkeypatch):
    _setup_root(monkeypatch)
    _write_case_log(_CLIENT_IP, _WORKBOOK, "功能测试", "001")

    # 同一 IP + 同一用例能下载
    same = asyncio.run(routes.download_case_logs(
        _make_request(_make_session()), "001", sheet="功能测试"))
    assert same.status_code == 200

    # 换一个前端 IP 下载不到
    try:
        asyncio.run(routes.download_case_logs(
            _make_request(_make_session(), client_ip="10.0.0.6"),
            "001", sheet="功能测试"))
    except Exception as exc:  # HTTPException
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("不同 IP 不应下载到同一份日志")

    # 同一 IP 换成另一个测试用例文件也下载不到
    other = _make_session(excel_path="uploads/sid/另一个用例.xlsx")
    try:
        asyncio.run(routes.download_case_logs(
            _make_request(other), "001", sheet="功能测试"))
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("不同测试用例不应下载到同一份日志")


def test_download_case_logs_by_path_uses_exact_case_dir(monkeypatch):
    """传日志路径时按路径反查所在用例目录，不受同名 case_id 的其它 Sheet 影响。"""
    _setup_root(monkeypatch)
    target = _write_case_log(_CLIENT_IP, _WORKBOOK, "故障测试", "001")
    log_path = os.path.join(target, "20261228_100000.log")

    response = asyncio.run(routes.download_case_logs(
        _make_request(_make_session()), "001", sheet="", path=log_path))
    with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
        assert "20261228_100000/20261228_100000.log" in zf.namelist()


def test_download_all_case_logs_zip_includes_process_logs(monkeypatch):
    """一键下载：打包该前端 + 用例下的全部用例日志与执行过程日志。"""
    _setup_root(monkeypatch)
    _write_case_log(_CLIENT_IP, _WORKBOOK, "功能测试", "001")
    proc = os.path.join(
        log_store.execution_log_dir(log_store.log_base_dir(_CLIENT_IP, _WORKBOOK)))
    os.makedirs(proc)
    with open(os.path.join(proc, "20261228_100000_aaa.log"),
              "w", encoding="utf-8") as f:
        f.write("execution process log")
    # 其它前端 / 其它测试用例的文件不应被打进当前用例的包
    _write_case_log("10.0.0.6", _WORKBOOK, "功能测试", "001")
    _write_case_log(_CLIENT_IP, "用例B.xlsx", "功能测试", "001")

    response = asyncio.run(routes.download_all_case_logs(
        _make_request(_make_session())))
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
        names = sorted(zf.namelist())
    assert "功能测试/001/20261228_100000/20261228_100000.log" in names
    assert "执行日志/20261228_100000_aaa.log" in names
    assert len(names) == 4


def test_download_all_case_logs_scoped_to_client(monkeypatch):
    """scope=client 打包该前端 IP 下所有测试用例的日志，不含其它前端 IP。"""
    _setup_root(monkeypatch)
    for ip, workbook in ((_CLIENT_IP, _WORKBOOK), (_CLIENT_IP, "用例B.xlsx"),
                         ("10.0.0.6", "用例C.xlsx")):
        _write_case_log(ip, workbook, "功能测试", "001",
                        files={"run.log": "x"})

    response = asyncio.run(routes.download_all_case_logs(
        _make_request(_make_session()), scope="client"))
    with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
        names = sorted(zf.namelist())
    assert names == [
        "用例A/功能测试/001/20261228_100000/run.log",
        "用例B/功能测试/001/20261228_100000/run.log",
    ]


def test_log_availability_reflects_saved_logs(monkeypatch):
    _setup_root(monkeypatch)
    empty = asyncio.run(routes.case_logs_availability(
        _make_request(_make_session())))
    assert empty["available"] is False

    _write_case_log(_CLIENT_IP, _WORKBOOK, "功能测试", "001")
    found = asyncio.run(routes.case_logs_availability(
        _make_request(_make_session())))
    assert found["available"] is True
    assert found["dir"].endswith(os.path.join(_CLIENT_IP, "用例A"))


def test_overwritten_log_zip_uses_latest_content(monkeypatch):
    """重复执行追加时间子目录后，打包下载包含每一次执行的日志。"""
    _setup_root(monkeypatch)
    _write_case_log(_CLIENT_IP, _WORKBOOK, "功能测试", "001",
                    files={"run.log": "first"})
    _write_case_log(_CLIENT_IP, _WORKBOOK, "功能测试", "001",
                    run_dir="20261228_120000",
                    files={"run.log": "second"})
    response = asyncio.run(routes.download_case_logs(
        _make_request(_make_session()), "001", sheet="功能测试"))
    with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
        assert zf.read("20261228_100000/run.log").decode() == "first"
        assert zf.read("20261228_120000/run.log").decode() == "second"
