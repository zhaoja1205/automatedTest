"""集成测试报告：CASE_BEGIN 注释解析、gtest 结果关联与集成测试模板导出。"""
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

_HERE = Path(__file__).resolve().parent
_BACKEND_DIR = _HERE.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.api.integration_report_routes import (  # noqa: E402
    REPORT_COLUMNS,
    IntegrationReportRequest,
    _TEMPLATE_PATH,
    _build_report,
    _export_workbook,
    _parse_integration_test_source,
)

_TEST_XML = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites tests="3" failures="1" errors="0" time="0.01" name="AllTests">
  <testsuite name="CdiDevTest" tests="3" failures="1">
    <testcase name="Init_Normal" classname="CdiDevTest" line="20" time="0.002" />
    <testcase name="Power_Fail" classname="CdiDevTest" line="70" time="0.003">
      <failure message="expect_eq failed" type="Assertion">line 70</failure>
    </testcase>
    <testcase name="Close_Skip" classname="CdiDevTest" line="120" time="0">
      <skipped message="not implemented" />
    </testcase>
  </testsuite>
</testsuites>
"""

_BLOCK = """// CASE_BEGIN
// Test Class: {suite}
// Test API: {api}
// Test Case ID: {case_id}
// Test Case: {case_name}
// Test Case Types: {case_type}
// Test method: 集成测试
// Test case design method: 等价类划分
// precondition: {precondition}
// Test Procedure: {procedure}
// Expect Result: {expect_result}
// Automation: 是
// Test Module: {module}
// CASE_END
"""


def _block(suite, api, case_id, case_name, case_type="正常",
           precondition="初始化完成", procedure="调用接口；检查返回值",
           expect_result="返回 OK", module="cdi_dev"):
    return _BLOCK.format(
        suite=suite, api=api, case_id=case_id, case_name=case_name,
        case_type=case_type, precondition=precondition, procedure=procedure,
        expect_result=expect_result, module=module,
    )


_TEST_FILE = (
    _block("CdiDevTest", "dev_init", "TC_cdi_dev_001", "Init_Normal")
    + "TEST_F(CdiDevTest, Init_Normal)\n{\n    EXPECT_TRUE(true);\n}\n\n"
    + _block("CdiDevTest", "dev_power_on", "TC_cdi_dev_002", "Power_Fail",
             case_type="异常", procedure="断开电源\\n调用 dev_power_on")
    + "TEST_F(CdiDevTest, Power_Fail)\n{\n    EXPECT_EQ(1, 2);\n}\n\n"
    + _block("CdiDevTest", "dev_close", "TC_cdi_dev_003", "Close_Skip",
             case_type="边界")
    + "TEST_F(CdiDevTest, Close_Skip)\n{\n    GTEST_SKIP();\n}\n\n"
    + _block("CdiDevTest", "dev_io", "TC_cdi_dev_004", "NotRun_D",
             precondition="N/A", expect_result="返回 OK")
    + "TEST_F(CdiDevTest, NotRun_D)\n{\n    EXPECT_TRUE(false);\n}\n"
)

_COVERAGE_INFO = """TN:
SF:/src/mirror/lib/cdi_dev.c
FN:10,dev_init
FNDA:2,dev_init
FN:20,dev_power_on
FNDA:0,dev_power_on
FNF:2
FNH:1
DA:10,2
DA:11,2
DA:12,0
DA:13,1
LF:4
LH:3
BRDA:12,0,0,0
BRDA:12,0,1,1
BRF:2
BRH:1
end_of_record
"""

_FALLBACK_FILE = """#include <gtest/gtest.h>

TEST(SecondSuite, OnlyMacro)
{
    EXPECT_TRUE(true);
}
"""


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _make_root(tmp_path: Path) -> Path:
    root = tmp_path / "integration_tests"
    _write(root / "test_integration.cpp", _TEST_FILE)
    _write(root / "doc" / "test_results.xml", _TEST_XML)
    _write(root / "doc" / "coverage_uut.info", _COVERAGE_INFO)
    _write(root / "mirror" / "lib" / "cdi_dev.c", "int dev_init(void) { return 0; }\n")

    other = root / "power" / "test_power.cpp"
    _write(other, _FALLBACK_FILE)
    _write(root / "power" / "doc" / "test_results.xml", _TEST_XML)
    return root


def test_parse_integration_source_reads_all_fields(tmp_path):
    path = tmp_path / "test_suite.cpp"
    path.write_text(_TEST_FILE, encoding="utf-8")
    blocks, tests = _parse_integration_test_source(str(path))
    assert len(blocks) == 4
    assert len(tests) == 4
    first = blocks[0]
    assert first["suite"] == "CdiDevTest"
    assert first["api"] == "dev_init"
    assert first["case_id"] == "TC_cdi_dev_001"
    assert first["case_name"] == "Init_Normal"
    assert first["case_type"] == "正常"
    assert first["test_method"] == "集成测试"
    assert first["design_method"] == "等价类划分"
    assert first["precondition"] == "初始化完成"
    assert first["procedure"] == "调用接口；检查返回值"
    assert first["expected_result"] == "返回 OK"
    assert first["automation"] == "是"
    assert first["module"] == "cdi_dev"


def test_report_parses_blocks_results_and_coverage(tmp_path):
    root = _make_root(tmp_path)
    report = _build_report(IntegrationReportRequest(
        directory=str(root), tester="张三", test_date="2024-05-01",
        software_version="V1.2.0",
    ))
    assert report["tester"] == "张三"
    assert report["software_version"] == "V1.2.0"
    assert report["totals"] == {
        "files": 2, "cases": 5, "passed": 1, "failed": 1,
        "skipped": 1, "executed": 2, "not_run": 2,
    }
    assert len(report["rows"]) == 5

    main_file = next(item for item in report["files"] if item["test_file"] == "test_integration.cpp")
    assert main_file["has_report"] is True
    rows = main_file["rows"]
    assert len(rows) == 4
    assert set(rows[0]) >= {key for _, key in REPORT_COLUMNS}

    assert rows[0]["suite"] == "CdiDevTest"
    assert rows[0]["api"] == "dev_init"
    assert rows[0]["case_id"] == "TC_cdi_dev_001"
    assert rows[0]["case_name"] == "Init_Normal"
    assert rows[0]["conclusion"] == "Pass"
    assert rows[0]["actual_result"] == "断言全部通过"
    assert rows[0]["created_by"] == "张三"
    assert rows[0]["test_date"] == "2024-05-01"
    assert rows[0]["module"] == "cdi_dev"

    # Test Procedure 中的字面量 \n 还原为真实换行
    assert rows[1]["procedure"] == "断开电源\n调用 dev_power_on"
    assert rows[1]["conclusion"] == "Fail"
    assert "expect_eq failed" in rows[1]["actual_result"]
    assert rows[2]["conclusion"] == "Skip"
    assert rows[3]["conclusion"] == "Not Run"
    assert rows[3]["actual_result"].startswith("未执行")

    # 覆盖率从 coverage_uut.info 汇总
    coverage = main_file["coverage"]
    assert coverage["lines"]["hit"] == 3
    assert coverage["lines"]["total"] == 4
    assert coverage["lines"]["pct"] == 75.0
    assert coverage["functions"]["hit"] == 1
    assert coverage["functions"]["total"] == 2
    assert coverage["functions"]["pct"] == 50.0
    assert coverage["branches"]["pct"] == 50.0


def test_report_falls_back_to_test_macros(tmp_path):
    root = _make_root(tmp_path)
    report = _build_report(IntegrationReportRequest(directory=str(root)))
    other = next(item for item in report["files"] if item["test_file"] == "test_power.cpp")
    assert other["warning"] == "未找到 CASE_BEGIN 注释块，已按 TEST 宏生成基础用例行"
    assert len(other["rows"]) == 1
    row = other["rows"][0]
    assert row["suite"] == "SecondSuite"
    assert row["case_name"] == "OnlyMacro"
    assert row["case_id"] == "TC_001"
    assert row["module"] == "test_power.cpp"
    # 没有同名 gtest 结果 → 未执行
    assert row["conclusion"] == "Not Run"


def test_report_marks_empty_test_file(tmp_path):
    root = tmp_path / "empty_root"
    _write(root / "test_empty.cpp", "")
    report = _build_report(IntegrationReportRequest(directory=str(root)))
    assert report["files"][0]["rows"] == []
    assert report["files"][0]["warning"] == "未找到 CASE_BEGIN 注释块与 TEST 宏"
    assert report["files"][0]["has_report"] is False


def test_report_requires_test_files(tmp_path):
    root = tmp_path / "nothing"
    root.mkdir()
    with pytest.raises(HTTPException) as raised:
        _build_report(IntegrationReportRequest(directory=str(root)))
    assert raised.value.status_code == 400


def test_export_uses_integration_template(tmp_path):
    from openpyxl import load_workbook

    root = _make_root(tmp_path)
    report = _build_report(IntegrationReportRequest(
        directory=str(root), tester="张三", test_date="2024-05-01",
        software_version="V1.2.0",
    ))
    buffer = _export_workbook(report)
    assert Path(_TEMPLATE_PATH).is_file()
    workbook = load_workbook(buffer)

    # V2.1 报告模板原有页面保留
    assert workbook.sheetnames == [
        "Cover文件封面", "File Change Control文件修改控制", "Introduction 简介",
        "1-Test Summary", "2.1-Test Results", "3-Bug List", "模板修改控制",
    ]
    # 封面版本号保留，日期随测试日期更新（A18）
    cover = workbook["Cover文件封面"]
    assert cover["A17"].value == "版本：V2.1"
    assert cover["A18"].value.strftime("%Y-%m-%d") == "2024-05-01"

    sheet = workbook["2.1-Test Results"]
    assert sheet["B11"].value == "CdiDevTest"
    expected_columns = (
        "suite", "api", "case_id", "case_name", "case_type", "test_method",
        "design_method", "precondition", "procedure", "version_record",
        "expected_result", "actual_result", "status", "tester", "automation",
        "test_date", "module", "architecture_id", "comments",
    )
    row = report["rows"][0]
    for column, key in enumerate(expected_columns, start=2):
        actual = sheet.cell(11, column).value
        if key == "status":
            expected = "PASS"
        elif key == "tester":
            expected = row["tester"]
        elif key == "test_date":
            assert actual.strftime("%Y-%m-%d") == "2024-05-01"
            continue
        else:
            expected = row[key]
        assert (actual or "") == (expected or "")
    assert sheet["D11"].value == "TC_cdi_dev_001"
    assert sheet["M11"].value == "断言全部通过"
    assert sheet["N11"].value == "PASS"
    assert sheet["O11"].value == "张三"
    assert sheet["Q11"].value.strftime("%Y-%m-%d") == "2024-05-01"
    assert sheet["R11"].value == "cdi_dev"
    # 状态映射：Pass→PASS，Fail→FAIL，Skip / Not Run→N/A
    assert sheet["N12"].value == "FAIL"
    assert sheet["N13"].value == "N/A"
    assert sheet["N14"].value == "N/A"
    assert sheet["N15"].value == "N/A"
    # 5 条用例少于模板 8 行数据行，保留 5 行并裁剪多余行
    assert sheet.max_row == 15
    for column in range(2, 21):
        assert sheet.cell(15, column).border.left.style == "thin"
        assert sheet.cell(15, column).border.bottom.style == "thin"
    # 右上角统计公式改为引用实际保留的数据行
    assert sheet["N2"].value == '=COUNTIF(N11:N15,"*")'
    assert sheet["N6"].value == '=COUNTIF(N11:N15,"Block")'
    assert sheet["N7"].value == "=SUM(N3,N4,N5,N6)"

    stats = workbook["1-Test Summary"]
    assert "V1.2.0" in stats["C2"].value
    # 按 Test Module 汇总：cdi_dev 4 条用例（1 Pass / 1 Fail / 2 NT）
    assert stats["B9"].value == "cdi_dev"
    assert stats["C9"].value == 4
    assert stats["D9"].value == 1
    assert stats["E9"].value == 1
    assert stats["F9"].value == 2
    assert stats["G9"].value == pytest.approx(0.5)
    assert stats["H9"].value == pytest.approx(0.5)
    # API 覆盖：4 个 API（2 个已覆盖）
    assert stats["O9"].value == 4
    assert stats["P9"].value == 2
    assert stats["Q9"].value == pytest.approx(0.5)
    # 第二个模块来自未写 CASE_BEGIN 的兜底用例，模板多余统计行已裁剪
    assert stats["B10"].value == "test_power.cpp"
    assert stats["C10"].value == 1
    assert stats["D10"].value == 0
    assert stats["E10"].value == 0
    assert stats["F10"].value == 1
    assert stats["O10"].value == 0
    assert stats.max_row == 10
    assert "R9:R10" in {str(rng) for rng in stats.merged_cells.ranges}

    intro = workbook["Introduction 简介"]
    assert intro["B30"].value == "cdi_dev"
    assert "dev_init" in intro["C30"].value
    assert intro["F30"].value == "V1.2.0"
    assert intro["B31"].value == "test_power.cpp"
    assert intro["C31"].value == "N/A"
    ranges = {str(rng) for rng in intro.merged_cells.ranges}
    assert {"C30:E30", "F30:H30", "C31:E31", "F31:H31"} <= ranges


def test_export_keeps_one_empty_case_row_and_scales_stats(tmp_path):
    from openpyxl import load_workbook

    root = tmp_path / "multi_root"
    source = ""
    for index in range(1, 11):
        module = f"mod_{index}"
        source += _block(
            "MultiTest", f"api_{index % 3}", f"TC_{index:03d}", f"Case_{index}",
            module=module,
        ) + f"TEST(MultiTest, Case_{index})\n{{\n    EXPECT_TRUE(true);\n}}\n"
    _write(root / "test_multi.cpp", source)

    report = _build_report(IntegrationReportRequest(directory=str(root)))
    workbook = load_workbook(_export_workbook(report))

    sheet = workbook["2.1-Test Results"]
    assert sheet["B11"].value == "MultiTest"
    assert sheet["D20"].value == "TC_010"
    assert sheet["R20"].value == "mod_10"
    assert sheet.max_row == 20
    # 10 条用例超过模板 8 行：扩展行复制模板样式
    for column in range(2, 21):
        assert sheet.cell(20, column).border.bottom.style == "thin"
    assert sheet["N2"].value == '=COUNTIF(N11:N20,"*")'

    stats = workbook["1-Test Summary"]
    assert [stats.cell(row, 2).value for row in range(9, 19)] == [
        f"mod_{index}" for index in range(1, 11)
    ]
    assert stats.max_row == 18
    # 每个模块一行，模板多余行删除，新增行复制模板样式
    for column in range(2, 20):
        assert stats.cell(18, column).border.bottom.style == "thin"
    assert "R9:R18" in {str(rng) for rng in stats.merged_cells.ranges}

    intro = workbook["Introduction 简介"]
    assert intro["B30"].value == "mod_1"
    assert intro["B39"].value == "mod_10"
    assert intro["C39"].value == "api_1"

    # 空测试文件导出时保留一行带边框的空用例行
    empty_root = tmp_path / "empty_root"
    _write(empty_root / "test_empty.cpp", "")
    empty_report = _build_report(IntegrationReportRequest(directory=str(empty_root)))
    empty_book = load_workbook(_export_workbook(empty_report))
    empty_sheet = empty_book["2.1-Test Results"]
    assert empty_sheet["B11"].value is None
    assert empty_sheet.max_row == 11
    assert empty_sheet["B11"].border.left.style == "thin"
    assert empty_sheet["N2"].value == '=COUNTIF(N11:N11,"*")'
    empty_stats = empty_book["1-Test Summary"]
    assert empty_stats["B9"].value is None
    assert empty_stats.max_row == 9


def test_export_endpoint_is_exempt_from_session_header(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app

    root = _make_root(tmp_path)
    client = TestClient(app)
    response = client.post(
        "/api/casegen/integration-report/export", json={"directory": str(root)},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "attachment" in response.headers["content-disposition"]
    assert len(response.content) > 0

    build = client.post(
        "/api/casegen/integration-report/build", json={"directory": str(root)},
    )
    assert build.status_code == 400
    assert "X-Session-ID" in build.json()["detail"]
