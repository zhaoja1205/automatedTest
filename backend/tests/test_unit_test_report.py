"""单元测试报告：CASE_BEGIN 注释解析、gtest 结果关联与 Excel 导出。"""
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

_HERE = Path(__file__).resolve().parent
_BACKEND_DIR = _HERE.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.api.unit_report_routes import (  # noqa: E402
    REPORT_COLUMNS,
    UnitReportRequest,
    _build_report,
    _export_workbook,
    _TEMPLATE_PATH,
)

_TEST_XML = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites tests="3" failures="1" errors="0" time="0.01" name="AllTests">
  <testsuite name="DemoTest" tests="3" failures="1">
    <testcase name="Pass_A" classname="DemoTest" line="20" time="0.002" />
    <testcase name="Fail_B" classname="DemoTest" line="70" time="0.003">
      <failure message="expect_eq failed" type="Assertion">line 70</failure>
    </testcase>
    <testcase name="Skip_C" classname="DemoTest" line="120" time="0">
      <skipped message="not implemented" />
    </testcase>
  </testsuite>
</testsuites>
"""

_BLOCK = """// CASE_BEGIN
// Case 序号: {case_no}
// 详细设计ID: {design_id}
// Unit: demo.cpp
// Function: Run
// Test Suite: DemoTest
// Test Case: {case_name}
// 测试用例设计方法: 等价类划分
// 测试方法: 单元测试
// 测试先决条件: {precondition}
// 测试环境: {environment}
// Case Type: {case_type}
// Priority: {priority}
// Test Input: {test_input}
// Expected Result: {expected_result}
// CASE_END
"""

_TEST_FILE = (
    _BLOCK.format(case_no=1, design_id="DD-001", case_name="Pass_A",
                  precondition="初始化完成", environment="host gtest + stubs",
                  case_type="正常", priority="P0",
                  test_input="input=A", expected_result="返回 OK")
    + "TEST_F(DemoTest, Pass_A)\n{\n    EXPECT_TRUE(true);\n}\n\n"
    + _BLOCK.format(case_no=2, design_id="DD-002", case_name="Fail_B",
                  precondition="初始化完成", environment="",
                  case_type="异常", priority="P1",
                  test_input="input=B", expected_result="返回错误码")
    + "TEST_F(DemoTest, Fail_B)\n{\n    EXPECT_EQ(1, 2);\n}\n\n"
    + _BLOCK.format(case_no=3, design_id="DD-003", case_name="Skip_C",
                  precondition="依赖未就绪", environment="host gtest + stubs",
                  case_type="边界", priority="P2",
                  test_input="input=C", expected_result="跳过")
    + "TEST_F(DemoTest, Skip_C)\n{\n    GTEST_SKIP();\n}\n\n"
    + _BLOCK.format(case_no=4, design_id="N/A", case_name="NotRun_D",
                  precondition="N/A", environment="N/A",
                  case_type="正常", priority="P2",
                  test_input="input=D", expected_result="返回 OK")
    + "TEST_F(DemoTest, NotRun_D)\n{\n    EXPECT_TRUE(false);\n}\n"
)

_COVERAGE_SUMMARY = """Summary coverage rate:
  lines......: 100.0% (22 of 22 lines)
  functions..: 100.0% (5 of 5 functions)
  branches...: 88.5% (23 of 26 branches)
"""

_FALLBACK_FILE = """#include <gtest/gtest.h>

TEST(FallbackTest, OnlyMacro)
{
    EXPECT_TRUE(true);
}
"""


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _make_root(tmp_path: Path) -> Path:
    root = tmp_path / "test_root"
    case = root / "1_Demo" / "1.1_dev" / "1.1.1_demo"
    _write(case / "test_demo.cpp", _TEST_FILE)
    _write(case / "doc" / "test_results.xml", _TEST_XML)
    _write(case / "doc" / "coverage_summary.txt", _COVERAGE_SUMMARY)
    _write(case / "mirror" / "demo.cpp", "int Run() { return 0; }\n")

    fallback = root / "1_Demo" / "1.1_dev" / "1.1.2_fallback"
    _write(fallback / "test_fallback.cpp", _FALLBACK_FILE)
    _write(fallback / "doc" / "test_results.xml", _TEST_XML)

    empty = root / "1_Demo" / "1.1_dev" / "1.1.3_empty"
    _write(empty / "test_empty.cpp", "")
    return root


def test_report_parses_case_blocks_and_results(tmp_path):
    root = _make_root(tmp_path)
    report = _build_report(UnitReportRequest(
        directory=str(root), tester="张三", test_date="2024-05-01",
        environment="host gtest + stubs",
    ))
    assert report["tester"] == "张三"
    assert report["totals"] == {
        "files": 3, "cases": 5, "passed": 1, "failed": 1,
        "skipped": 1, "not_run": 2,
    }

    demo = next(item for item in report["files"] if item["test_file"] == "test_demo.cpp")
    assert demo["unit"] == "demo.cpp"
    assert demo["has_report"] is True
    rows = demo["rows"]
    assert len(rows) == 4
    assert set(rows[0]) >= {key for _, key in REPORT_COLUMNS}

    assert rows[0]["case_no"] == "1"
    assert rows[0]["design_id"] == "DD-001"
    assert rows[0]["suite"] == "DemoTest"
    assert rows[0]["case_name"] == "Pass_A"
    assert rows[0]["conclusion"] == "通过"
    assert rows[0]["test_input"] == "input=A"
    assert rows[0]["expected_result"] == "返回 OK"
    assert rows[0]["tester"] == "张三"
    assert rows[0]["test_date"] == "2024-05-01"

    assert rows[1]["conclusion"] == "失败"
    assert "expect_eq failed" in rows[1]["actual_output"]
    # 注释未填测试环境时使用工作区默认值
    assert rows[1]["environment"] == "host gtest + stubs"
    assert rows[2]["conclusion"] == "跳过"
    assert rows[3]["conclusion"] == "未执行"
    assert rows[3]["actual_output"].startswith("未执行")


def test_report_falls_back_to_test_macros(tmp_path):
    root = _make_root(tmp_path)
    report = _build_report(UnitReportRequest(directory=str(root)))
    fallback = next(item for item in report["files"] if item["test_file"] == "test_fallback.cpp")
    assert fallback["warning"] == "未找到 CASE_BEGIN 注释块，已按 TEST 宏生成基础用例行"
    assert len(fallback["rows"]) == 1
    assert fallback["rows"][0]["suite"] == "FallbackTest"
    assert fallback["rows"][0]["case_name"] == "OnlyMacro"
    assert fallback["rows"][0]["unit"] == "fallback.cpp"
    # 没有用例名匹配的 gtest 结果 → 未执行
    assert fallback["rows"][0]["conclusion"] == "未执行"


def test_report_marks_empty_test_file(tmp_path):
    root = _make_root(tmp_path)
    report = _build_report(UnitReportRequest(directory=str(root)))
    empty = next(item for item in report["files"] if item["test_file"] == "test_empty.cpp")
    assert empty["rows"] == []
    assert empty["warning"] == "未找到 CASE_BEGIN 注释块与 TEST 宏"
    assert empty["has_report"] is False


def test_report_requires_test_files(tmp_path):
    root = tmp_path / "nothing"
    root.mkdir()
    with pytest.raises(HTTPException) as raised:
        _build_report(UnitReportRequest(directory=str(root)))
    assert raised.value.status_code == 400


def test_report_export_uses_project_template(tmp_path):
    root = _make_root(tmp_path)
    report = _build_report(UnitReportRequest(
        directory=str(root), tester="张三", test_date="2024-05-01"))
    buffer = _export_workbook(report)

    from openpyxl import load_workbook
    assert Path(_TEMPLATE_PATH).is_file()
    workbook = load_workbook(buffer)

    # 模板原有页面保留
    assert workbook.sheetnames[:6] == [
        "文件封面Cover", "文件修改控制Document Change Control",
        "Introduction 简介", "Outline", "覆盖率结果统计Coverage Statistics",
        "模板修改版本",
    ]
    cover = workbook["文件封面Cover"]
    assert cover["A15"].value == "Software Unit Test Case软件单元测试用例"

    # 每个有效源文件对应一张模板 Module 表，空用例文件不导出
    module_sheets = [name for name in workbook.sheetnames if name.startswith("Module")]
    assert module_sheets == ["Module1.1.1", "Module1.1.2"]

    sheet = workbook["Module1.1.1"]
    headers = [sheet.cell(9, column).value for column in range(1, 22)]
    assert headers == [
        "Case 序号", "详细设计ID", "Unit", "Function", "Test Suite",
        "Test Case", "测试用例设计方法", "测试方法", "测试先决条件",
        "测试环境", "Case Type", "Priority", "Test Input",
        "Expected Result", "实际输出", "判定结论", "备注",
        "测试人员", "测试日期", "测试日志链接", "BugID",
    ]
    assert sheet["A10"].value == 1
    assert sheet["B10"].value == "DD-001"
    assert sheet["F10"].value == "Pass_A"
    assert sheet["P10"].value == "通过"
    assert sheet["R10"].value == "张三"
    assert sheet["S10"].value == "2024-05-01"
    assert sheet["A13"].value == 4
    assert sheet["P13"].value == "未执行"

    # 模板内统计区与覆盖率统计表同步填写
    assert sheet["P2"].value == 4
    assert sheet["P3"].value == 1
    assert sheet["P4"].value == 1
    assert sheet["P5"].value == 1
    assert sheet["P6"].value == 1
    assert sheet["Q7"].value == "25.0%"

    coverage = workbook["覆盖率结果统计Coverage Statistics"]
    assert coverage["A3"].value == 1
    assert coverage["B3"].value == "demo.cpp"
    assert coverage["C3"].value == "100.0%"
    assert coverage["D3"].value == "22/22"
    assert coverage["G3"].value == "88.5%"

    # 第二个模块表的行数与用例数一致（模板空行已清理）
    fallback = workbook["Module1.1.2"]
    assert fallback.cell(10, 6).value == "OnlyMacro"
    assert fallback.max_row == 10


def test_export_moves_coverage_note_for_multiple_files(tmp_path):
    root = _make_root(tmp_path)
    third = root / "1_Demo" / "1.1_dev" / "1.1.4_third"
    _write(third / "test_third.cpp", _FALLBACK_FILE)
    report = _build_report(UnitReportRequest(directory=str(root)))
    workbook = __import__("openpyxl").load_workbook(_export_workbook(report))

    coverage = workbook["覆盖率结果统计Coverage Statistics"]
    assert [coverage.cell(row, 1).value for row in (3, 4, 5)] == [1, 2, 3]
    assert "注：" in str(coverage["A7"].value)
    assert "A7:I7" in {str(rng) for rng in coverage.merged_cells.ranges}


def test_export_extends_rows_with_full_borders(tmp_path):
    root = tmp_path / "many_root"
    case = root / "1_Demo" / "1.1_dev" / "1.1.5_many"
    macros = "\n".join(
        f"TEST(FallbackTest, Case_{index})\n{{\n    EXPECT_TRUE(true);\n}}"
        for index in range(1, 13)
    )
    _write(case / "test_many.cpp", "#include <gtest/gtest.h>\n\n" + macros + "\n")

    report = _build_report(UnitReportRequest(directory=str(root)))
    workbook = __import__("openpyxl").load_workbook(_export_workbook(report))
    sheet = workbook["Module1.1.5"]

    assert sheet.cell(21, 1).value == 12
    assert sheet.max_row == 21
    for row in (20, 21):
        for column in (1, 19, 20, 21):
            cell = sheet.cell(row, column)
            assert cell.border.left.style == "thin"
            assert cell.border.right.style == "thin"
            assert cell.border.top.style == "thin"
            assert cell.border.bottom.style == "thin"
