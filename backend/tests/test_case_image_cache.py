"""取图接口：缓存语义（no-store）、后端按前端 IP + 测试用例名分目录、打包下载。"""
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
from app.core import image_store  # noqa: E402

_CASE_ID = "case1"
_FILENAME = "a.png"
_CLIENT_IP = "10.0.0.5"
_WORKBOOK = "用例A.xlsx"


def _make_session(test_cases=None, excel_path=None):
    return SimpleNamespace(
        workspace=SimpleNamespace(),
        test_cases=test_cases or [],
        excel_path=excel_path if excel_path is not None else f"uploads/sid/{_WORKBOOK}",
        client_ip="",
    )


def _make_request(session, if_none_match: str = "", client_ip: str = _CLIENT_IP):
    headers = {"x-forwarded-for": client_ip}
    if if_none_match:
        headers["if-none-match"] = if_none_match
    return SimpleNamespace(
        state=SimpleNamespace(session=session),
        headers=headers,
        client=SimpleNamespace(host="127.0.0.1"),
    )


def _setup_root(monkeypatch):
    root = tempfile.mkdtemp(prefix="case_image_root_")
    monkeypatch.setenv("CASE_IMAGE_STORAGE_ROOT", root)
    return root


def _setup_image(monkeypatch, payload=b"\x89PNG\r\n\x1a\n" + b"0" * 2048,
                 client_ip: str = _CLIENT_IP, workbook: str = _WORKBOOK):
    root = _setup_root(monkeypatch)
    base = image_store.image_base_dir(client_ip, workbook)
    case_dir = os.path.join(base, _CASE_ID)
    os.makedirs(case_dir)
    path = os.path.join(case_dir, _FILENAME)
    with open(path, "wb") as f:
        f.write(payload)
    return root, path


def _call(monkeypatch, if_none_match: str = "", client_ip: str = _CLIENT_IP):
    return asyncio.run(
        routes.get_case_image(
            _make_request(_make_session(), if_none_match, client_ip),
            _CASE_ID,
            _FILENAME,
        )
    )


def test_image_response_disables_caching(monkeypatch):
    _setup_image(monkeypatch)
    response = _call(monkeypatch)
    headers = dict(response.headers)
    assert response.status_code == 200
    assert headers["cache-control"] == "no-store"


def test_conditional_header_never_yields_304(monkeypatch):
    """即使客户端带回 ETag，也返回完整 200（接口不做任何校验缓存）。"""
    _setup_image(monkeypatch)
    etag = dict(_call(monkeypatch).headers).get("etag", "")
    assert etag
    response = _call(monkeypatch, etag)
    assert response.status_code == 200
    assert dict(response.headers)["cache-control"] == "no-store"


def test_overwritten_image_is_served_from_disk(monkeypatch):
    _, path = _setup_image(monkeypatch)
    _call(monkeypatch)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + b"1" * 4096)
    response = _call(monkeypatch)
    assert response.status_code == 200
    assert getattr(response.stat_result, "st_size", None) == os.path.getsize(path)


def test_image_dir_is_scoped_by_client_ip_and_workbook(monkeypatch):
    """图片目录由「前端 IP + 测试用例文件名」决定，不同前端/不同用例互不串台。"""
    _setup_image(monkeypatch, client_ip=_CLIENT_IP, workbook=_WORKBOOK)
    # 同一 IP + 同一用例能读到
    assert _call(monkeypatch, client_ip=_CLIENT_IP).status_code == 200
    # 换一个前端 IP 读不到
    try:
        _call(monkeypatch, client_ip="10.0.0.6")
    except Exception as exc:  # HTTPException
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("不同 IP 不应读到同一份图片")

    # 同一 IP 换成另一个测试用例文件也读不到
    other = _make_session(excel_path="uploads/sid/另一个用例.xlsx")
    try:
        asyncio.run(routes.get_case_image(
            _make_request(other), _CASE_ID, _FILENAME))
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("不同测试用例不应读到同一份图片")


def test_legacy_dir_is_scoped_by_execution_state(monkeypatch):
    """旧布局（<基目录>/<case_id>）没有 Sheet 维度：没执行的 Sheet 不该看到图片。"""
    _setup_root(monkeypatch)
    base = image_store.image_base_dir(_CLIENT_IP, _WORKBOOK)
    case_dir = os.path.join(base, "001")
    os.makedirs(case_dir)
    with open(os.path.join(case_dir, "1.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 1024)

    cases = [
        {"case_key": "功能测试:15:001", "case_id": "001",
         "source_sheet": "功能测试", "status": "Pass"},
        {"case_key": "故障测试:15:001", "case_id": "001",
         "source_sheet": "故障测试", "status": "NT"},
    ]
    ft = asyncio.run(routes.list_case_images(
        _make_request(_make_session(cases)), "001", "功能测试"))
    fault = asyncio.run(routes.list_case_images(
        _make_request(_make_session(cases)), "001", "故障测试"))
    assert [i["name"] for i in ft["images"]] == ["1.png"]
    assert fault["images"] == []


def test_availability_is_keyed_by_case_key(monkeypatch):
    _setup_root(monkeypatch)
    base = image_store.image_base_dir(_CLIENT_IP, _WORKBOOK)
    case_dir = os.path.join(base, "001")
    os.makedirs(case_dir)
    with open(os.path.join(case_dir, "1.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 1024)

    cases = [
        {"case_key": "功能测试:15:001", "case_id": "001",
         "source_sheet": "功能测试", "status": "Pass"},
        {"case_key": "故障测试:15:001", "case_id": "001",
         "source_sheet": "故障测试", "status": "NT"},
    ]
    refs = [
        routes.CaseImageRef(case_key="功能测试:15:001", case_id="001",
                            source_sheet="功能测试"),
        routes.CaseImageRef(case_key="故障测试:15:001", case_id="001",
                            source_sheet="故障测试"),
    ]
    result = asyncio.run(routes.case_images_availability(
        _make_request(_make_session(cases)), refs))
    assert result["cases"] == {"功能测试:15:001": True, "故障测试:15:001": False}


def test_download_case_images_zip(monkeypatch):
    _setup_image(monkeypatch)
    base = image_store.image_base_dir(_CLIENT_IP, _WORKBOOK)
    with open(os.path.join(base, _CASE_ID, "b.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + b"2" * 128)

    response = asyncio.run(routes.download_case_images(
        _make_request(_make_session()), _CASE_ID))
    assert response.status_code == 200
    assert response.media_type == "application/zip"
    assert "attachment" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
        assert sorted(zf.namelist()) == ["a.png", "b.png"]


def test_download_all_case_images_zip(monkeypatch):
    """一键下载：打包该前端+用例下所有 sheet/case 的 png / yuv / raw，忽略其它文件。"""
    _setup_root(monkeypatch)
    base = image_store.image_base_dir(_CLIENT_IP, _WORKBOOK)
    sheet_case = os.path.join(base, "功能测试", "001")
    os.makedirs(sheet_case)
    with open(os.path.join(sheet_case, "a.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + b"1" * 64)
    with open(os.path.join(sheet_case, "a.yuv"), "wb") as f:
        f.write(b"yuvdata")
    with open(os.path.join(sheet_case, "b.raw"), "wb") as f:
        f.write(b"rawdata")
    with open(os.path.join(sheet_case, "note.txt"), "wb") as f:
        f.write(b"ignore")

    req = _make_request(_make_session())
    response = asyncio.run(routes.download_all_case_images(req))
    assert response.status_code == 200
    assert response.media_type == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
        assert sorted(zf.namelist()) == [
            "功能测试/001/a.png",
            "功能测试/001/a.yuv",
            "功能测试/001/b.raw",
        ]


def test_download_all_case_images_scoped_to_client(monkeypatch):
    """scope=client 打包该前端 IP 下所有用例文件，不含其他前端 IP 的目录。"""
    _setup_root(monkeypatch)
    for ip, workbook in ((_CLIENT_IP, _WORKBOOK), (_CLIENT_IP, "用例B.xlsx"), ("10.0.0.6", "用例C.xlsx")):
        case_dir = os.path.join(image_store.image_base_dir(ip, workbook), "001")
        os.makedirs(case_dir)
        with open(os.path.join(case_dir, "x.png"), "wb") as f:
            f.write(b"png")

    req = _make_request(_make_session())
    response = asyncio.run(routes.download_all_case_images(req, scope="client"))
    with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
        names = sorted(zf.namelist())
    assert names == ["用例A/001/x.png", "用例B/001/x.png"]
