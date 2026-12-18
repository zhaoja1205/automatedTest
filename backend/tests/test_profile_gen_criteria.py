"""用例库统计 → criterion_mapping 草稿（Phase 3.2）。"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from openpyxl import Workbook  # noqa: E402

from app.core.profile_gen import generate_criterion_draft  # noqa: E402

SHEET = "功能测试"


def _write_cases(path, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    headers = ["测试用例ID", "测试类型", "测试用例描述", "前置条件", "测试步骤", "预期结果"]
    for col, name in enumerate(headers, start=1):
        ws.cell(row=1, column=col, value=name)
    for offset, row in enumerate(rows, start=2):
        for col, value in enumerate(row, start=1):
            ws.cell(row=offset, column=col, value=value)
    wb.save(path)
    return path


CASES = [
    # 关键字存在
    ["TC-001", "功能", "出图正常", "无", "1. 运行 nvsipl_camera",
     "log 中出现 IMX728 streaming 关键字，无报错"],
    ["TC-002", "功能", "出图正常2", "无", "1. 运行 nvsipl_camera",
     "输出包含 SENSOR_STREAMING_ON"],
    # 关键字缺失
    ["TC-003", "功能", "掉流检测", "无", "1. 断开链接",
     "日志中不出现 ERROR，链路断开后无异常"],
    # 文件检查
    ["TC-004", "功能", "出图文件", "无", "1. 运行 10 秒",
     "生成两个.yuv文件"],
    # fps 数值
    ["TC-005", "稳定", "帧率", "无", "1. 运行 5 分钟",
     "fps 稳定在 30 fps，波动不超过 ±2"],
    # 长跑
    ["TC-006", "稳定", "长时间运行", "无", "1. 运行 30 分钟",
     "长时间运行 30 分钟无报错，稳定出图"],
]


def test_draft_covers_every_criterion_type_present(tmp_path):
    path = _write_cases(str(tmp_path / "cases.xlsx"), CASES)
    draft = generate_criterion_draft([path])

    types = set(draft["criterion_mapping"])
    assert "log_keyword_present" in types
    assert "log_keyword_absent" in types
    assert "file_exists_yuv" in types
    assert "numeric_fps" in types
    assert "long_run_no_error" in types


def test_draft_only_lists_types_that_appear(tmp_path):
    path = _write_cases(str(tmp_path / "cases.xlsx"), [CASES[0]])
    draft = generate_criterion_draft([path])
    assert "file_exists_yuv" not in draft["criterion_mapping"]
    assert "log_keyword_present" in draft["criterion_mapping"]


def test_draft_counts_cases_per_type(tmp_path):
    path = _write_cases(str(tmp_path / "cases.xlsx"), CASES)
    draft = generate_criterion_draft([path])
    counts = draft["case_counts"]
    assert counts["log_keyword_present"] >= 2
    assert draft["total_cases"] == len(CASES)


def test_draft_specs_reuse_default_oracle_and_threshold(tmp_path):
    path = _write_cases(str(tmp_path / "cases.xlsx"), CASES)
    draft = generate_criterion_draft([path], defaults={
        "criterion_mapping": {
            "log_keyword_present": {"oracle": "keyword", "threshold": 0.75},
        }
    })
    spec = draft["criterion_mapping"]["log_keyword_present"]
    assert spec["oracle"] == "keyword"
    assert spec["threshold"] == 0.75


def test_draft_falls_back_to_builtin_spec_without_defaults(tmp_path):
    path = _write_cases(str(tmp_path / "cases.xlsx"), CASES)
    draft = generate_criterion_draft([path])
    assert draft["criterion_mapping"]["log_keyword_present"]["oracle"] == "keyword"


def test_draft_marks_pending_review(tmp_path):
    path = _write_cases(str(tmp_path / "cases.xlsx"), CASES)
    draft = generate_criterion_draft([path])
    assert draft["needs_review"] is True


def test_draft_with_no_usable_files_is_empty(tmp_path):
    draft = generate_criterion_draft([str(tmp_path / "missing.xlsx")])
    assert draft["criterion_mapping"] == {}
    assert draft["total_cases"] == 0
    assert draft["warnings"]


def test_draft_accepts_prebuilt_cases():
    cases = [
        {"case_id": "X1", "expected_result": "生成 1 张 .yuv 文件"},
        {"case_id": "X2", "expected_result": "生成 2 张 .yuv 文件"},
    ]
    draft = generate_criterion_draft(cases=cases)
    assert draft["case_counts"]["file_exists_yuv"] == 2
    assert draft["total_cases"] == 2


def test_draft_yaml_serializable(tmp_path):
    import yaml

    path = _write_cases(str(tmp_path / "cases.xlsx"), CASES)
    draft = generate_criterion_draft([path])
    text = yaml.safe_dump(
        {"criterion_mapping": draft["criterion_mapping"]},
        allow_unicode=True, sort_keys=False,
    )
    assert "oracle:" in text
