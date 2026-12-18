"""Excel 出口状态映射：Unresolved → NT、HwMismatch → BLOCK（Phase 2.6）。

内部状态（Unresolved / HwMismatch）是给后续统计和前端细粒度展示用的；
Excel 的「实际结果」列只认消费级状态，保证 Total == Pass+Fail+NT+BLOCK+NA。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from openpyxl import Workbook, load_workbook  # noqa: E402

from app.core.excel_handler import ExcelHandler  # noqa: E402
from app.core.test_case import TestCase  # noqa: E402

SHEET = "功能测试"
RESULT_COL = ExcelHandler.RESULT_COLUMN_MAP["actual_result"]   # 12 -> L
JUDGMENT_COL = ExcelHandler.RESULT_COLUMN_MAP["judgment"]      # 13 -> M
REMARKS_COL = ExcelHandler.RESULT_COLUMN_MAP["remarks"]        # 14 -> N


def _build_workbook(path):
    """最小用例表：第 4~9 行是统计块，第 14 行起是 4 条用例。"""
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    stat_labels = ["Total", "Pass", "Fail", "NT", "BLOCK", "NA"]
    for offset, label in enumerate(stat_labels):
        ws.cell(row=4 + offset, column=2, value=label)
        ws.cell(row=4 + offset, column=3, value=0)

    ws["B13"] = "测试用例ID"
    ws["C13"] = "测试类型"
    ws["F13"] = "测试用例描述"
    ws["L13"] = "实际结果"
    ws["M13"] = "BUG"
    ws["N13"] = "备注"
    for index in range(4):
        row = 14 + index
        ws.cell(row=row, column=2, value=f"TC-{index + 1:03d}")
        ws.cell(row=row, column=3, value="功能")
        ws.cell(row=row, column=6, value=f"用例 {index + 1}")
    wb.save(path)
    return path


def _load_handler(path):
    handler = ExcelHandler(path)
    handler.load(path)
    by_id = {tc.case_id: tc for tc in handler.test_cases}
    assert len(by_id) == 4, sorted(by_id)
    return handler, by_id


def test_export_map_covers_internal_states():
    assert ExcelHandler.STATUS_EXPORT_MAP["Unresolved"] == "NT"
    assert ExcelHandler.STATUS_EXPORT_MAP["HwMismatch"] == "BLOCK"


def test_export_status_is_identity_for_consumer_states():
    for status in ("Pass", "Fail", "NT", "BLOCK", "NA", "Review"):
        assert ExcelHandler.export_status(status) == status


def test_export_status_handles_case_and_space_variants():
    assert ExcelHandler.export_status("  hwmismatch ") == "BLOCK"
    assert ExcelHandler.export_status("UNRESOLVED") == "NT"


def test_export_status_empty_and_unknown_fall_back_to_nt():
    assert ExcelHandler.export_status("") == "NT"
    assert ExcelHandler.export_status(None) == "NT"
    assert ExcelHandler.export_status("SomethingNew") == "NT"


def test_status_color_resolves_for_internal_states():
    colors = ExcelHandler.status_color("HwMismatch")
    assert colors == ExcelHandler.STATUS_COLORS["BLOCK"]
    assert ExcelHandler.status_color("Unresolved") == ExcelHandler.STATUS_COLORS["NT"]


def test_save_results_maps_internal_states(tmp_path):
    path = _build_workbook(str(tmp_path / "cases.xlsx"))
    handler, by_id = _load_handler(path)

    by_id["TC-001"].status = "Pass"
    by_id["TC-002"].status = "HwMismatch"
    by_id["TC-002"].hardware_reason = "第1位不可用"
    by_id["TC-003"].status = "Unresolved"
    by_id["TC-003"].unresolved_reason = "故障用例缺少故障名"
    by_id["TC-004"].status = "Fail"

    handler.save_results()
    handler.save()

    ws = load_workbook(path)[SHEET]
    values = {
        "TC-001": ws.cell(row=14, column=RESULT_COL).value,
        "TC-002": ws.cell(row=15, column=RESULT_COL).value,
        "TC-003": ws.cell(row=16, column=RESULT_COL).value,
        "TC-004": ws.cell(row=17, column=RESULT_COL).value,
    }
    assert values == {
        "TC-001": "Pass",
        "TC-002": "BLOCK",
        "TC-003": "NT",
        "TC-004": "Fail",
    }
    # 内存状态保持细粒度，供统计 / 前端使用
    assert by_id["TC-002"].status == "HwMismatch"
    assert by_id["TC-003"].status == "Unresolved"


def test_save_results_colors_follow_export_status(tmp_path):
    path = _build_workbook(str(tmp_path / "cases.xlsx"))
    handler, by_id = _load_handler(path)

    by_id["TC-001"].status = "HwMismatch"
    by_id["TC-002"].status = "Unresolved"
    handler.save_results()
    handler.save()

    ws = load_workbook(path)[SHEET]
    assert ws.cell(row=14, column=RESULT_COL).fill.start_color.rgb.endswith(
        ExcelHandler.STATUS_COLORS["BLOCK"]
    )
    assert ws.cell(row=15, column=RESULT_COL).fill.start_color.rgb.endswith(
        ExcelHandler.STATUS_COLORS["NT"]
    )


def test_update_case_status_maps_internal_state(tmp_path):
    path = _build_workbook(str(tmp_path / "cases.xlsx"))
    handler, by_id = _load_handler(path)
    key = by_id["TC-001"].case_key or f"{SHEET}:14:TC-001"

    assert handler.update_case_status(key, "HwMismatch", save=False)
    ws = load_workbook(path) if False else handler.workbook[SHEET]
    assert ws.cell(row=14, column=RESULT_COL).value == "BLOCK"
    # 细粒度状态留在用例对象上，不被出口值覆盖
    assert by_id["TC-001"].status == "HwMismatch"


def test_get_statistics_follow_export_map():
    cases = [
        TestCase(case_id="A", status="Pass"),
        TestCase(case_id="B", status="Fail"),
        TestCase(case_id="C", status="HwMismatch"),
        TestCase(case_id="D", status="HwMismatch"),
        TestCase(case_id="E", status="Unresolved"),
        TestCase(case_id="F", status="NT"),
        TestCase(case_id="G", status="NA"),
    ]
    handler = ExcelHandler()
    stats = handler.get_statistics(cases)
    assert stats["total"] == 7
    assert stats["pass"] == 1
    assert stats["fail"] == 1
    assert stats["block"] == 2
    assert stats["nt"] == 2
    assert stats["na"] == 1
    assert (
        stats["pass"] + stats["fail"] + stats["block"] + stats["nt"] + stats["na"]
        == stats["total"]
    )
    # 细粒度明细不挤占消费级统计，但可单独取用
    assert stats["hw_mismatch"] == 2
    assert stats["unresolved"] == 1


def test_statistics_keep_review_out_of_consumer_buckets():
    handler = ExcelHandler()
    stats = handler.get_statistics([TestCase(case_id="A", status="Review")])
    assert stats["review"] == 1
    assert stats["pass"] + stats["fail"] + stats["block"] + stats["nt"] + stats["na"] == 0


def test_sheet_stat_cells_unchanged_layout(tmp_path):
    path = _build_workbook(str(tmp_path / "cases.xlsx"))
    handler, _ = _load_handler(path)
    cells = ExcelHandler._sheet_stat_cells(handler.workbook[SHEET])
    assert cells["total"] == "C4"
    assert cells["nt"] == "C7"
    assert cells["block"] == "C8"


def test_internal_status_reason_lands_in_bug_column(tmp_path):
    """没有 AI 判定的 HwMismatch / Unresolved，原因必须写进 BUG 列。"""
    path = _build_workbook(str(tmp_path / "cases.xlsx"))
    handler, by_id = _load_handler(path)

    by_id["TC-001"].status = "HwMismatch"
    by_id["TC-001"].judgment = (
        "[HwMismatch] 第1位本板不可用（实测可用位：[3]）；建议：可改用第3位"
    )
    by_id["TC-002"].status = "Unresolved"
    by_id["TC-002"].judgment = "[Unresolved] 测试步骤里还有未替换的占位符 <待补充>"
    by_id["TC-003"].status = "Pass"      # 普通用例且无 AI 判定：不写 BUG
    by_id["TC-003"].judgment = "用户手填的 BUG"

    handler.save_results()
    handler.save()

    ws = load_workbook(path)[SHEET]
    bug_1 = ws.cell(row=14, column=JUDGMENT_COL).value
    bug_2 = ws.cell(row=15, column=JUDGMENT_COL).value
    bug_3 = ws.cell(row=16, column=JUDGMENT_COL).value
    assert bug_1.startswith("[HwMismatch]") and "第1位" in bug_1
    assert bug_2.startswith("[Unresolved]") and "<待补充>" in bug_2
    assert bug_3 is None


def test_ai_judged_takes_precedence_over_internal_note(tmp_path):
    path = _build_workbook(str(tmp_path / "cases.xlsx"))
    handler, by_id = _load_handler(path)

    tc = by_id["TC-001"]
    tc.status = "HwMismatch"
    tc.judgment = "[HwMismatch] 旧原因"
    tc.ai_judged = True
    tc.ai_status = "Fail"
    tc.ai_confidence = 0.9
    tc.ai_reason = "AI 给出的失败依据"

    handler.save_results()
    handler.save()

    value = load_workbook(path)[SHEET].cell(row=14, column=JUDGMENT_COL).value
    assert "AI 给出的失败依据" in value
    assert "[HwMismatch] 旧原因" not in value


def test_internal_status_note_helper():
    assert ExcelHandler._internal_status_note(TestCase(status="HwMismatch")) is True
    assert ExcelHandler._internal_status_note(TestCase(status="Unresolved")) is True
    assert ExcelHandler._internal_status_note(TestCase(status="Pass")) is False
    assert ExcelHandler._internal_status_note(TestCase(status="")) is False

