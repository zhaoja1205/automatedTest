"""单条用例详情页：用例编号 / 用例描述编辑与下载副本写回。"""
import asyncio
import os
import sys
import types
from pathlib import Path

import pytest
from fastapi import HTTPException
from openpyxl import Workbook, load_workbook

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.api.routes import (  # noqa: E402
    CaseUpdateRequest,
    _apply_session_case_edits,
    update_case,
)
from app.core.excel_handler import ExcelHandler  # noqa: E402

CASE_KEY = "功能测试:15:FT_001"


def _request(session):
    return types.SimpleNamespace(state=types.SimpleNamespace(session=session))


def _session(case: dict, is_running: bool = False):
    session = types.SimpleNamespace(is_running=is_running, test_cases=[case])
    session.workspace = types.SimpleNamespace(tester_name="")
    return session


def _case(**overrides):
    case = {
        "case_id": "FT_001",
        "case_key": CASE_KEY,
        "source_sheet": "功能测试",
        "row_number": 15,
        "description": "旧描述",
        "status": "Pass",
        "actual_result": "",
        "judgment": "",
        "remarks": "",
        "test_steps": "",
        "expected_result": "",
        "log_file": "",
        "tester": "",
        "test_date": "",
    }
    case.update(overrides)
    return case


def test_update_case_id_and_description():
    case = _case()
    session = _session(case)

    result = asyncio.run(update_case(
        _request(session),
        CaseUpdateRequest(case_key=CASE_KEY, new_case_id="FT_009", description="新描述"),
    ))

    assert result["case"]["case_id"] == "FT_009"
    assert result["case"]["description"] == "新描述"
    # 查找键 case_key 保持不变，已有日志 / 草稿引用不会失效
    assert result["case"]["case_key"] == CASE_KEY
    assert "用例编号" in result["message"] and "用例描述" in result["message"]


def test_update_case_id_rejects_empty():
    session = _session(_case())
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(update_case(
            _request(session),
            CaseUpdateRequest(case_key=CASE_KEY, new_case_id="   "),
        ))
    assert excinfo.value.status_code == 400
    assert "用例编号不能为空" in str(excinfo.value.detail)


def test_update_description_rejects_while_running():
    session = _session(_case(), is_running=True)
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(update_case(
            _request(session),
            CaseUpdateRequest(case_key=CASE_KEY, description="新描述"),
        ))
    assert excinfo.value.status_code == 400
    assert "执行进行中" in str(excinfo.value.detail)


def _build_workbook(path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "功能测试"
    headers = {"B": "测试用例ID", "E": "测试用例描述", "K": "实际结果"}
    for col, title in headers.items():
        ws[f"{col}13"] = title
    ws["B15"] = "FT_001"
    ws["E15"] = "旧描述"
    ws["K15"] = "NT"
    wb.save(path)
    return path


def test_case_id_and_description_are_applied_to_download_copy(tmp_path):
    path = _build_workbook(tmp_path / "cases.xlsx")
    handler = ExcelHandler()
    handler.load(str(path))

    session = _session(_case(case_id="FT_009", description="新描述"))
    applied = _apply_session_case_edits(handler, session)
    assert applied == 1

    handler.save(str(path))
    sheet = load_workbook(str(path))["功能测试"]
    assert sheet["B15"].value == "FT_009"
    assert sheet["E15"].value == "新描述"
