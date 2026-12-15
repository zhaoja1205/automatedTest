"""单条用例执行耗时字段：序列化、会话同步与新执行清零。"""
import os
import sys
import types
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.test_case import TestCase, TestResult  # noqa: E402
from app.api.routes import _reset_selected_case_results, _sync_cases_to_state  # noqa: E402


def test_test_result_duration_and_case_model_dump():
    now = datetime.now()
    result = TestResult(case_id="C1", start_time=now, end_time=now + timedelta(seconds=2.5))
    assert result.duration == 2.5
    assert result.model_dump()["duration"] == 2.5

    case = TestCase(case_id="C1", duration_seconds=2.5)
    assert case.model_dump()["duration_seconds"] == 2.5


def test_sync_cases_to_state_keeps_duration():
    session = types.SimpleNamespace(test_cases=[{
        "case_key": "Sheet:15:C1",
        "case_id": "C1",
        "status": "NT",
        "duration_seconds": 0.0,
    }])
    case = TestCase(
        case_id="C1", case_key="Sheet:15:C1", selected=True,
        status="Pass", duration_seconds=3.25,
    )
    _sync_cases_to_state(session, [case], {"Sheet:15:C1"})
    assert session.test_cases[0]["duration_seconds"] == 3.25


def test_reset_selected_results_clears_duration():
    cases = [{"selected": True, "duration_seconds": 8.0}]
    _reset_selected_case_results(cases)
    assert cases[0]["duration_seconds"] == 0.0
