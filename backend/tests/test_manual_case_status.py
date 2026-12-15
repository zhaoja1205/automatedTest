"""执行测试页手动修改用例状态：入参归一化与下载副本写回。"""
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
    normalize_case_status,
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
        "status": "Pass",
        "actual_result": "[AI判定] 旧证据",
        "judgment": "[AI判定] 旧判定",
        "remarks": "--- 执行日志 ---\nold log line",
        "test_steps": "",
        "expected_result": "",
        "log_file": "",
        "tester": "",
        "test_date": "",
    }
    case.update(overrides)
    return case


def test_normalize_case_status_accepts_case_insensitive_and_chinese():
    assert normalize_case_status("pass") == "Pass"
    assert normalize_case_status("FAIL") == "Fail"
    assert normalize_case_status("block") == "BLOCK"
    assert normalize_case_status("Review") == "Review"
    assert normalize_case_status("待确认") == "Review"
    assert normalize_case_status("不适用") == "NA"
    assert normalize_case_status("") == ""
    assert normalize_case_status("bogus") == ""


def test_update_case_changes_only_status():
    case = _case()
    session = _session(case)

    result = asyncio.run(update_case(
        _request(session),
        CaseUpdateRequest(case_key=CASE_KEY, status="fail"),
    ))

    assert result["case"]["status"] == "Fail"
    # 实际结果 / BUG 判定 / 日志不随状态编辑改变
    assert result["case"]["actual_result"] == "[AI判定] 旧证据"
    assert result["case"]["judgment"] == "[AI判定] 旧判定"
    assert result["case"]["remarks"] == "--- 执行日志 ---\nold log line"
    assert "测试状态" in result["message"]


def test_update_case_rejects_invalid_status():
    session = _session(_case())

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(update_case(
            _request(session),
            CaseUpdateRequest(case_key=CASE_KEY, status="Running"),
        ))

    assert excinfo.value.status_code == 400
    assert "无效的测试状态" in str(excinfo.value.detail)


def test_update_case_rejects_status_edit_while_running():
    session = _session(_case(), is_running=True)

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(update_case(
            _request(session),
            CaseUpdateRequest(case_key=CASE_KEY, status="Pass"),
        ))

    assert excinfo.value.status_code == 400
    assert "执行进行中" in str(excinfo.value.detail)


def _build_workbook(path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "功能测试"
    ws["B13"] = "测试用例ID"
    ws["L13"] = "实际结果"
    ws["B15"] = "FT_001"
    ws["L15"] = "Pass"
    wb.save(path)
    return path


def test_manual_status_is_applied_to_download_copy(tmp_path):
    path = _build_workbook(tmp_path / "cases.xlsx")
    handler = ExcelHandler()
    handler.load(str(path))

    session = _session(_case(status="Fail"))
    applied = _apply_session_case_edits(handler, session)
    assert applied == 1

    # 下载副本写入手动状态，未执行用例以外的内容保持原样
    handler.save(str(path))
    row = load_workbook(str(path))["功能测试"]["L15"].value
    assert row == "Fail"
