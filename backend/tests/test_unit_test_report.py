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
    _comprehensive_conclusion,
    _build_uncovered_report,
    _export_workbook,
    _source_function_names,
    _unit_test_conclusion,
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
// ID: {design_id}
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

_UNCOVERED_DEMO = """# 未覆盖部分报告

## 概要
- 源文件: demo.cpp
- 覆盖率摘要: 行 100.0% / 函数 100.0% / 分支 88.5%
- 未覆盖行数: 1
- 未覆盖分支数: 1
- 未覆盖函数数: 0
- 生成时间: 2024-05-01 10:00:00

## 未覆盖明细

<!-- UNCOVERED_REPORT_BEGIN -->
| 序号 | 范围类型 | 文件 | 函数 | 行号 | 分支/条件 | 未覆盖代码或条件 | 未覆盖原因 | 建议补充用例 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 行 | mirror/demo.cpp | Run | 42 | N/A | if (x < 0) return -1; | 缺少用例：未测试负值输入 | 增加 x=-1 的输入用例 | P1 |
| 2 | 分支 | mirror/demo.cpp | Run | 50 | if (flag) 真分支 | N/A | 缺少用例：flag 未置真 | 增加 flag=true 的用例 | P2 |
<!-- UNCOVERED_REPORT_END -->
"""

_UNCOVERED_FALLBACK = """# 未覆盖部分报告

## 概要
- 源文件: fallback.cpp
- 覆盖率摘要: 行 100.0% / 函数 100.0% / 分支 100.0%
- 未覆盖行数: 0
- 未覆盖分支数: 0
- 未覆盖函数数: 0
- 生成时间: 2024-05-01 10:05:00

## 未覆盖明细

<!-- UNCOVERED_REPORT_BEGIN -->
| 序号 | 范围类型 | 文件 | 函数 | 行号 | 分支/条件 | 未覆盖代码或条件 | 未覆盖原因 | 建议补充用例 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | N/A | N/A | N/A | N/A | N/A | 无未覆盖项 | 覆盖率 100% | N/A | N/A |
<!-- UNCOVERED_REPORT_END -->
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
    _write(case / "doc" / "UNCOVERED_REPORT.md", _UNCOVERED_DEMO)
    _write(case / "Makefile", "all:\n\t@true\n")
    _write(case / "run.sh", "#!/usr/bin/env bash\necho run\n")
    _write(case / "stubs" / "stub_demo.c", "int stub_ok(void) { return 1; }\n")
    _write(case / "build" / "test_runner", "binary")
    _write(case / "doc" / "coverage" / "html" / "index.html", "<html>demo</html>\n")
    _write(case / "doc" / "coverage" / "html" / "style.css", "body { color: #000; }\n")

    fallback = root / "1_Demo" / "1.1_dev" / "1.1.2_fallback"
    _write(fallback / "test_fallback.cpp", _FALLBACK_FILE)
    _write(fallback / "doc" / "test_results.xml", _TEST_XML)
    _write(fallback / "doc" / "UNCOVERED_REPORT.md", _UNCOVERED_FALLBACK)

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
    assert rows[0]["conclusion"] == "Pass"
    assert rows[0]["test_input"] == "input=A"
    assert rows[0]["expected_result"] == "返回 OK"
    assert rows[0]["tester"] == "张三"
    assert rows[0]["test_date"] == "2024-05-01"

    assert rows[1]["conclusion"] == "Fail"
    assert "expect_eq failed" in rows[1]["actual_output"]
    # 注释未填测试环境时使用工作区默认值
    assert rows[1]["environment"] == "host gtest + stubs"
    assert rows[2]["conclusion"] == "Skip"
    assert rows[3]["conclusion"] == "Not Run"
    assert rows[3]["actual_output"].startswith("未执行")
    # 备注只在 Fail / N/A（Skip、Not Run）时填写，Pass 不保留「gtest 耗时」等无效备注
    assert rows[0]["remark"] == ""
    assert rows[1]["remark"] == "Assertion"
    assert rows[2]["remark"] == "gtest 跳过"
    assert rows[3]["remark"] == "尚未运行"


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
    assert fallback["rows"][0]["conclusion"] == "Not Run"


def test_report_marks_empty_test_file(tmp_path):
    root = _make_root(tmp_path)
    report = _build_report(UnitReportRequest(directory=str(root)))
    empty = next(item for item in report["files"] if item["test_file"] == "test_empty.cpp")
    assert empty["rows"] == []
    assert empty["warning"] == "未找到 CASE_BEGIN 注释块与 TEST 宏"
    assert empty["has_report"] is False


def test_source_function_names_extracts_class_and_free_functions():
    source = """#include "foo.hpp"
namespace nvsipl
{
class Foo {
public:
    Foo(int value);
    ~Foo();
    int Inline() { return 3; }
};

Foo::Foo(int value) : m_value(value) {
    Init();
}

Foo::~Foo() {
}

int Foo::Bar(int value) const
{
    return value;
}

Foo* Foo::Create() {
    return new Foo(1);
}

static void Helper() {}

int freeFunction(int value)
{
    return value;
}
}
"""
    assert _source_function_names(source) == [
        "Foo::Inline",
        "Foo::Foo",
        "Foo::~Foo",
        "Foo::Bar",
        "Foo::Create",
        "Helper",
        "freeFunction",
    ]


def test_summary_test_and_comprehensive_conclusions():
    assert _unit_test_conclusion({"cases": 3, "passed": 3}) == "Pass"
    assert _unit_test_conclusion({"cases": 3, "passed": 2, "failed": 1}) == "Fail"
    assert _unit_test_conclusion({"cases": 2, "passed": 1, "not_run": 1}) == "Not Run"
    assert _unit_test_conclusion({"cases": 2, "passed": 1, "skipped": 1}) == "Skip"
    assert _unit_test_conclusion({"cases": 0}) == "-"

    assert _comprehensive_conclusion(["Pass", "Pass", "Pass"]) == "Pass"
    assert _comprehensive_conclusion(["Pass", "Pass", "Fail"]) == "Fail"
    assert _comprehensive_conclusion(["Pass", "Pass", "Not Run"]) == "Not Run"
    assert _comprehensive_conclusion(["Pass", "Pass", "-"]) == "Pass"
    assert _comprehensive_conclusion(["-", "-", "-"]) == "-"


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

    # 模板原有页面保留，「模板修改版本」始终排在最后
    assert workbook.sheetnames[:7] == [
        "文件封面Cover", "文件修改控制Document Change Control",
        "Introduction 简介", "Outline", "Summary results of software",
        "Software Unit Verfication A",
        "覆盖率结果统计Coverage Statistics",
    ]
    assert workbook.sheetnames[-1] == "模板修改版本"
    cover = workbook["文件封面Cover"]
    assert cover["A15"].value == "Software Unit Test Report软件单元测试报告"

    # 文件修改控制第一行：V0.1 / 草稿/Draft / 报告日期 / 测试人员
    control = workbook["文件修改控制Document Change Control"]
    assert control["B4"].value == "V0.1"
    assert control["C4"].value == "草稿/Draft"
    assert control["D4"].value.date().isoformat() == "2024-05-01"
    assert control["E4"].value == "张三"
    assert control["F4"].value is None
    assert control["G4"].value is None
    assert control["H4"].value is None

    # 每个源文件对应一张模板 Module 表（M01_<源文件>），没有测试的文件也导出空表
    module_sheets = [name for name in workbook.sheetnames if name.startswith("M")]
    assert module_sheets == [
        "M01_demo.cpp", "M02_fallback.cpp", "M03_empty.cpp",
    ]

    sheet = workbook["M01_demo.cpp"]
    headers = [sheet.cell(11, column).value for column in range(1, 22)]
    assert headers == [
        "Case 序号", "ID", "Unit", "Function", "Test Suite",
        "Test Case", "测试用例设计方法/Test case design method",
        "测试方法/Test method", "测试先决条件/Test precondition",
        "测试环境/Test environment", "Case Type", "Priority", "Test Input",
        "Expected Result", "实际输出/Actual output",
        "判定结论/Test conclusion", "备注/Remark", "测试人员/Tester",
        "测试日期/Test date", "测试日志链接/Test log link", "BugID",
    ]
    assert sheet["A12"].value == 1
    assert sheet["B12"].value == "DD-001"
    assert sheet["F12"].value == "Pass_A"
    assert sheet["P12"].value == "Pass"
    assert sheet["R12"].value == "张三"
    assert sheet["S12"].value == "2024-05-01"
    assert sheet["A15"].value == 4
    assert sheet["P15"].value == "Not Run"
    # 完整测试报告保留实际输出与备注
    assert sheet["O12"].value == "断言全部通过"
    assert sheet["Q12"].value is None
    assert sheet["Q13"].value == "Assertion"
    assert sheet["Q14"].value == "gtest 跳过"
    assert sheet["Q15"].value == "尚未运行"
    # 只有 4 条用例，但数据表最少保留 5 行（第 12~16 行）
    assert sheet.max_row == 16

    # 新模板统计区位于 O2:Q8，保留公式并引用实际数据行（12~16），修改判定结论后动态刷新
    assert sheet["P3"].value == "=COUNTA(B12:B16)"
    assert sheet["P4"].value == '=COUNTIF(P12:P16,"Pass")'
    assert sheet["Q4"].value == "=IF(P3=0,0,P4/P3)"
    assert sheet["P5"].value == '=COUNTIF(P12:P16,"Fail")'
    assert sheet["Q5"].value == "=IF(P3=0,0,P5/P3)"
    assert sheet["P6"].value == (
        '=COUNTIF(P12:P16,"N/A")'
        '+COUNTIF(P12:P16,"Skip")'
        '+COUNTIF(P12:P16,"Not Run")'
    )
    assert sheet["Q6"].value == "=IF(P3=0,0,P6/P3)"
    assert sheet["P7"].value == '=COUNTIF(P12:P16,"Block")'
    assert sheet["Q7"].value == "=IF(P3=0,0,P7/P3)"
    assert sheet["P8"].value == "=P3"

    coverage = workbook["覆盖率结果统计Coverage Statistics"]
    # 完整测试报告填写覆盖率与命中数
    assert coverage["A3"].value == 1
    assert coverage["B3"].value == "demo.cpp"
    assert coverage["C3"].value == "100.0%"
    assert coverage["D3"].value == "22/22"
    assert coverage["G3"].value == "88.5%"
    assert coverage["A4"].value == 2
    assert coverage["B4"].value == "fallback.cpp"
    # 只有 2 个有用例的文件，模板多余空行已删除，最少保留 5 行（第 3~7 行）
    assert coverage.max_row == 7

    # Summary results of software 按源文件填写（供 Software Unit Verfication A 汇总）
    summary = workbook["Summary results of software"]
    assert summary["C4"].value == "M01_demo.cpp"
    assert summary["D4"].value == "demo.cpp"
    assert summary["E4"].value == "Pass"
    assert summary["G4"].value == "Run"
    assert summary["L4"].value == "Pass"
    # 是否与特定功能相关（T 列）填 No
    assert summary["T4"].value == "No"
    assert summary["T5"].value == "No"
    # 未填写的列统一填 "-"（B/F/H~K/S/U~W）
    for column in ("B", "F", "H", "I", "J", "K", "S", "U", "V", "W"):
        assert summary[f"{column}4"].value == "-"
    # 测试结论按单元测试结果（含 Fail）为 Fail，综合结论据此综合为 Fail
    assert summary["X4"].value == "Fail"
    assert summary["Y4"].value == "Fail"
    assert summary["M4"].value == pytest.approx(0.885)
    assert summary["N4"].value == 4
    assert summary["O4"].value == 3
    assert summary["P4"].value == 1
    assert summary["Q4"].value == pytest.approx(0.75)
    assert summary["R4"].value == pytest.approx(0.25)
    # 没有 mirror 源文件时 Function name 回退到用例中的 Function，缺失时填 "-"
    assert summary["G5"].value == "-"
    assert summary["E5"].value == "Pass"
    assert summary["L5"].value == "Pass"
    # 仅有一条未执行用例：测试结论 / 综合结论为 Not Run
    assert summary["X5"].value == "Not Run"
    assert summary["Y5"].value == "Not Run"
    # 3 个源文件按最少 5 行保留（第 4~8 行），完全无内容的保留行不补 "-"
    assert summary.max_row == 8
    for column in range(2, 26):
        assert summary.cell(7, column).value is None
        assert summary.cell(8, column).value is None
    verification = workbook["Software Unit Verfication A"]
    assert verification["B13"].value == "=SUM('Summary results of software'!N4:N8)"
    assert verification["C13"].value == "=SUM('Summary results of software'!O4:O8)"
    assert verification["D13"].value == "=SUM('Summary results of software'!P4:P8)"
    # Number of units 按实际源文件数（demo.cpp / fallback.cpp / empty.cpp）填写
    assert [verification.cell(row, 5).value for row in (4, 5, 6, 7, 8)] == [3] * 5

    # 第二个模块表的行数与用例数一致（少于 5 行按 5 行保留）
    fallback = workbook["M02_fallback.cpp"]
    assert fallback.cell(12, 6).value == "OnlyMacro"
    assert fallback.max_row == 16

    empty = workbook["M03_empty.cpp"]
    assert empty["A12"].value is None
    assert empty["P3"].value == "=COUNTA(B12:B16)"
    assert empty.max_row == 16
    assert empty["A12"].border.left.style == "thin"

    # Outline 2.2 Test object：B 为大单元格，右侧按 Module 层级填充
    outline = workbook["Outline"]
    assert outline["B10"].value == "2.2Test object"
    assert outline["C10"].value == "Module 1: Demo"
    assert outline["D10"].value == "Module 1.1: dev"
    assert outline["H10"].value == "Module 1.1.1: demo.cpp"
    assert outline["I10"].value == "M01_demo.cpp"
    assert outline["H11"].value == "Module 1.1.2: fallback.cpp"
    assert outline["I11"].value == "M02_fallback.cpp"
    assert outline["H12"].value == "Module 1.1.3: empty.cpp"
    assert outline["I12"].value == "M03_empty.cpp"
    assert outline["J10"].value == "Run"
    # 2.2 表格最少保留 5 行（10~14 行），说明行紧随其后（15/16 行）
    assert outline.max_row == 16
    assert outline["C15"].value.startswith("Software compilers")
    assert outline["C16"].value.startswith("D004-F086.001")
    ranges = {str(rng) for rng in outline.merged_cells.ranges}
    assert {
        "B10:B14", "C10:C12", "D10:G12", "C15:R15", "C16:R16",
    } <= ranges
    assert outline.row_dimensions[10].height == 22.0
    assert outline.row_dimensions[15].height == 57.0
    assert outline.row_dimensions[16].height == 90.0


def test_export_fills_coverage_rows_for_multiple_files(tmp_path):
    root = _make_root(tmp_path)
    third = root / "1_Demo" / "1.1_dev" / "1.1.4_third"
    _write(third / "test_third.cpp", _FALLBACK_FILE)
    report = _build_report(UnitReportRequest(directory=str(root)))
    workbook = __import__("openpyxl").load_workbook(_export_workbook(report))

    coverage = workbook["覆盖率结果统计Coverage Statistics"]
    assert [coverage.cell(row, 1).value for row in (3, 4, 5)] == [1, 2, 3]
    assert [coverage.cell(row, 2).value for row in (3, 4, 5)] == [
        "demo.cpp", "fallback.cpp", "third.cpp",
    ]
    # 完整测试报告填写 demo.cpp 的覆盖率与命中数
    assert coverage["C3"].value == "100.0%"
    assert coverage["D3"].value == "22/22"
    assert coverage["G3"].value == "88.5%"
    # 新模板覆盖率统计表没有脚注行，按 3 个文件内容行自动裁掉多余空行并保留最少 5 行
    assert coverage.max_row == 7
    assert coverage.cell(7, 8).value is None
    assert coverage.cell(7, 8).border.bottom.style == "thin"


def test_export_extends_rows_with_full_borders(tmp_path):
    root = tmp_path / "many_root"
    case = root / "1_Demo" / "1.1_dev" / "1.1.5_many"
    macros = "\n".join(
        f"TEST(FallbackTest, Case_{index})\n{{\n    EXPECT_TRUE(true);\n}}"
        for index in range(1, 26)
    )
    _write(case / "test_many.cpp", "#include <gtest/gtest.h>\n\n" + macros + "\n")

    report = _build_report(UnitReportRequest(directory=str(root)))
    workbook = __import__("openpyxl").load_workbook(_export_workbook(report))
    sheet = workbook["M01_many.cpp"]

    assert sheet.cell(36, 1).value == 25
    assert sheet.max_row == 36
    for row in (35, 36):
        for column in (1, 19, 20, 21):
            cell = sheet.cell(row, column)
            assert cell.border.left.style == "thin"
            assert cell.border.right.style == "thin"
            assert cell.border.top.style == "thin"
            assert cell.border.bottom.style == "thin"


def test_export_outline_keeps_only_needed_module_rows(tmp_path):
    root = tmp_path / "outline_root"
    case = root / "2_Driver" / "2.1_ic" / "2.1.1_uut"
    test_source = ""
    for index, (function, case_name) in enumerate((
            ("SetConfig", "Config_A"),
            ("GetErrorSize", "ErrorSize_B"),
            ("GetErrorInfo", "ErrorInfo_C"),
    )):
        block = _BLOCK.replace("Function: Run", f"Function: {function}").format(
            case_no=index + 1, design_id=f"DD-10{index}", case_name=case_name,
            precondition="初始化完成", environment="host gtest + stubs",
            case_type="正常", priority="P0",
            test_input=f"input={index}", expected_result="返回 OK",
        )
        test_source += block + f"TEST_F(DemoTest, {case_name})\n{{\n    EXPECT_TRUE(true);\n}}\n\n"
    _write(case / "test_uut.cpp", test_source)

    report = _build_report(UnitReportRequest(directory=str(root)))
    workbook = __import__("openpyxl").load_workbook(_export_workbook(report))
    outline = workbook["Outline"]

    assert outline["C10"].value == "Module 2: Driver"
    assert outline["D10"].value == "Module 2.1: ic"
    assert outline["H10"].value == "Module 2.1.1: uut.cpp"
    assert outline["I10"].value == "M01_uut.cpp"
    assert [outline.cell(10, column).value for column in (10, 11, 12)] == [
        "SetConfig", "GetErrorSize", "GetErrorInfo",
    ]
    # 多余的 2.2 模块行全部删除，2.2 表格最少保留 5 行（10~14 行），说明行紧随其后
    assert outline.max_row == 16
    assert "D10:G10" in {str(rng) for rng in outline.merged_cells.ranges}
    assert "C15:R15" in {str(rng) for rng in outline.merged_cells.ranges}
    assert "C16:R16" in {str(rng) for rng in outline.merged_cells.ranges}


def test_export_keeps_empty_module_table_and_outline_for_untested_file(tmp_path):
    root = tmp_path / "empty_root"
    case = root / "1_Demo" / "1.1_dev" / "1.1.1_empty"
    _write(case / "test_empty.cpp", "")

    report = _build_report(UnitReportRequest(directory=str(root), tester="张三"))
    workbook = __import__("openpyxl").load_workbook(_export_workbook(report))

    assert [name for name in workbook.sheetnames if name.startswith("M")] == [
        "M01_empty.cpp",
    ]
    sheet = workbook["M01_empty.cpp"]
    assert sheet["A11"].value == "Case 序号"
    # 无用例文件也保留 5 行空白数据行（第 12~16 行）
    assert sheet.max_row == 16
    assert sheet["A12"].value is None
    assert sheet["P3"].value == "=COUNTA(B12:B16)"
    assert sheet["P4"].value == '=COUNTIF(P12:P16,"Pass")'
    assert sheet["Q7"].value == "=IF(P3=0,0,P7/P3)"
    assert sheet["A12"].border.left.style == "thin"

    outline = workbook["Outline"]
    assert outline["B10"].value == "2.2Test object"
    assert outline["C10"].value == "Module 1: Demo"
    assert outline["D10"].value == "Module 1.1: dev"
    assert outline["H10"].value == "Module 1.1.1: empty.cpp"
    assert outline["I10"].value == "M01_empty.cpp"
    assert outline["J10"].value is None
    assert outline.max_row == 16
    ranges = {str(rng) for rng in outline.merged_cells.ranges}
    assert {"D10:G10", "C15:R15", "C16:R16"} <= ranges

    coverage = workbook["覆盖率结果统计Coverage Statistics"]
    assert [coverage.cell(3, column).value for column in range(1, 9)] == [None] * 8
    assert coverage.max_row == 7
    assert workbook["Summary results of software"].max_row == 8


def test_export_extends_coverage_and_summary_rows_beyond_template(tmp_path):
    root = tmp_path / "many_files_root"
    for index in range(1, 42):
        case = root / "1_Demo" / "1.1_dev" / f"1.1.{index}_unit{index}"
        _write(case / f"test_unit{index}.cpp", _FALLBACK_FILE)

    report = _build_report(UnitReportRequest(directory=str(root)))
    expected_units = [item["unit"] for item in report["files"] if item["rows"]]
    assert len(expected_units) == 41
    workbook = __import__("openpyxl").load_workbook(_export_workbook(report))

    coverage = workbook["覆盖率结果统计Coverage Statistics"]
    assert coverage.max_row == 43
    assert coverage.cell(43, 1).value == 41
    assert coverage.cell(43, 2).value == expected_units[-1]
    assert coverage.cell(43, 8).value is None
    assert coverage.cell(43, 8).border.bottom.style == "thin"

    summary = workbook["Summary results of software"]
    assert summary.max_row == 44
    assert summary["C44"].value == f"M41_{expected_units[-1]}"
    assert summary["D44"].value == expected_units[-1]
    assert summary["E44"].value == "Pass"
    assert summary["L44"].value == "Pass"
    assert summary["X44"].value == "Not Run"
    assert summary["Y44"].value == "Not Run"
    assert summary["N44"].value == 1
    assert summary.cell(44, 25).border.bottom.style == "thin"
    verification = workbook["Software Unit Verfication A"]
    assert verification["B13"].value == "=SUM('Summary results of software'!N4:N44)"
    assert verification["C13"].value == "=SUM('Summary results of software'!O4:O44)"
    assert verification["D13"].value == "=SUM('Summary results of software'!P4:P44)"
    assert [verification.cell(row, 5).value for row in (4, 5, 6, 7, 8)] == [41] * 5


def test_export_cases_only_removes_summary_sheets(tmp_path):
    root = _make_root(tmp_path)
    report = _build_report(UnitReportRequest(directory=str(root)))
    buffer = _export_workbook(report, cases_only=True)
    workbook = __import__("openpyxl").load_workbook(buffer)

    assert "Summary results of software" not in workbook.sheetnames
    assert "Software Unit Verfication A" not in workbook.sheetnames
    assert workbook.sheetnames == [
        "文件封面Cover", "文件修改控制Document Change Control",
        "Introduction 简介", "Outline",
        "覆盖率结果统计Coverage Statistics",
        "M01_demo.cpp", "M02_fallback.cpp", "M03_empty.cpp",
        "模板修改版本",
    ]
    # 下载用例：封面保持「测试用例」
    assert workbook["文件封面Cover"]["A15"].value == "Software Unit Test Case软件单元测试用例"
    case_sheet = workbook["M01_demo.cpp"]
    assert case_sheet["A12"].value == 1
    assert case_sheet["F12"].value == "Pass_A"
    # 下载用例：实际输出 / 判定结论 / 备注 / 测试人员 / 测试日期（O~S 列）留空
    for row in range(12, 16):
        for column in range(15, 20):
            assert case_sheet.cell(row, column).value is None
    assert workbook["Outline"]["I10"].value == "M01_demo.cpp"
    # 下载用例：覆盖率统计只填序号与文件名称，覆盖率列留空
    coverage = workbook["覆盖率结果统计Coverage Statistics"]
    assert coverage["A3"].value == 1
    assert coverage["B3"].value == "demo.cpp"
    for column in range(3, 9):
        assert coverage.cell(3, column).value is None
    # 修改控制表第一行同样填写
    control = workbook["文件修改控制Document Change Control"]
    assert control["B4"].value == "V0.1"
    assert control["C4"].value == "草稿/Draft"
    assert control["D4"].value is not None


def test_export_endpoint_cases_only_flag(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app

    root = _make_root(tmp_path)
    client = TestClient(app)
    response = client.post(
        "/api/casegen/unit-report/export",
        json={"directory": str(root), "cases_only": True},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    import io
    workbook = __import__("openpyxl").load_workbook(io.BytesIO(response.content))
    assert "Summary results of software" not in workbook.sheetnames
    assert "Software Unit Verfication A" not in workbook.sheetnames
    assert "M01_demo.cpp" in workbook.sheetnames


def test_export_endpoint_is_exempt_from_session_header(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app

    root = _make_root(tmp_path)
    client = TestClient(app)
    response = client.post(
        "/api/casegen/unit-report/export", json={"directory": str(root)},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "attachment" in response.headers["content-disposition"]
    assert len(response.content) > 0

    # 同组的 build 接口仍要求 X-Session-ID
    build = client.post(
        "/api/casegen/unit-report/build", json={"directory": str(root)},
    )
    assert build.status_code == 400
    assert "X-Session-ID" in build.json()["detail"]


def test_uncovered_report_merges_all_units(tmp_path):
    root = _make_root(tmp_path)
    report = _build_report(UnitReportRequest(directory=str(root)))
    text = _build_uncovered_report(report)

    assert text.startswith("# 未覆盖部分报告（全部单元）")
    assert f"- 测试目录: {root}" in text
    assert "- 单元数: 3" in text
    assert "- 已生成未覆盖报告单元数: 2" in text
    assert "- 未生成未覆盖报告单元数: 1" in text
    assert "- 未覆盖条目总数: 2" in text

    # 单元概要：覆盖率、有效未覆盖条数、报告状态
    assert "| 1 | demo.cpp | 1_Demo/1.1_dev/1.1.1_demo | 100.0% | 100.0% | 88.5% | 2 | 已生成 |" in text
    assert "| 2 | fallback.cpp | 1_Demo/1.1_dev/1.1.2_fallback | N/A | N/A | N/A | 0 | 已生成 |" in text
    assert "| 3 | empty.cpp | 1_Demo/1.1_dev/1.1.3_empty | N/A | N/A | N/A | - | 未生成 |" in text

    # 各单元原始报告内容合并，标题降级
    assert "## 1. demo.cpp" in text
    assert "### 未覆盖部分报告" in text
    assert "| 1 | 行 | mirror/demo.cpp | Run | 42 |" in text
    assert "| 2 | 分支 | mirror/demo.cpp | Run | 50 |" in text
    assert "## 2. fallback.cpp" in text
    assert "| 1 | N/A | N/A | N/A | N/A | N/A | 无未覆盖项 |" in text

    # 没有未覆盖报告的单元也列出并提示
    assert "## 3. empty.cpp" in text
    assert "未找到 `doc/UNCOVERED_REPORT.md`，该单元尚未生成未覆盖报告。" in text


def test_export_uncovered_endpoint_returns_markdown(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app

    root = _make_root(tmp_path)
    client = TestClient(app)
    response = client.post(
        "/api/casegen/unit-report/export-uncovered",
        json={"directory": str(root)},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert "attachment" in response.headers["content-disposition"]
    assert "uncovered_report.md" in response.headers["content-disposition"]
    body = response.content.decode("utf-8")
    assert "# 未覆盖部分报告（全部单元）" in body
    assert "## 1. demo.cpp" in body
    assert "## 3. empty.cpp" in body


def test_export_artifacts_archive_contains_three_parts(tmp_path):
    import io
    import zipfile
    from app.api.unit_report_routes import _write_artifact_archive

    root = _make_root(tmp_path)
    report = _build_report(UnitReportRequest(directory=str(root)))
    archive = _write_artifact_archive(report)
    try:
        archive.seek(0)
        payload = archive.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            names = zf.namelist()
            top_level = {name.split("/", 1)[0] for name in names}
            assert top_level == {
                "01_测试用例与测试报告",
                "02_coverage_html",
                "03_未覆盖报告",
                "04_测试代码",
            }
            xlsx_names = sorted(
                name for name in names
                if name.startswith("01_测试用例与测试报告/") and name.endswith(".xlsx")
            )
            assert len(xlsx_names) == 2
            assert any("单元测试用例_" in name for name in xlsx_names)
            assert any("单元测试报告_" in name for name in xlsx_names)

            cases_name = next(name for name in xlsx_names if "单元测试用例_" in name)
            report_name = next(name for name in xlsx_names if "单元测试报告_" in name)
            cases_wb = __import__("openpyxl").load_workbook(io.BytesIO(zf.read(cases_name)))
            report_wb = __import__("openpyxl").load_workbook(io.BytesIO(zf.read(report_name)))
            assert "Summary results of software" not in cases_wb.sheetnames
            assert "Summary results of software" in report_wb.sheetnames

            # coverage HTML：只包含存在 html 的单元，保留相对目录结构
            html_names = sorted(
                name for name in names if name.startswith("02_coverage_html/")
            )
            assert "02_coverage_html/1_Demo/1.1_dev/1.1.1_demo/index.html" in html_names
            assert "02_coverage_html/1_Demo/1.1_dev/1.1.1_demo/style.css" in html_names
            assert not any("1.1.2_fallback" in name for name in html_names)
            assert zf.read("02_coverage_html/1_Demo/1.1_dev/1.1.1_demo/index.html") == b"<html>demo</html>\n"

            # 未覆盖报告：整合所有单元的 Markdown
            uncovered = zf.read("03_未覆盖报告/未覆盖报告.md").decode("utf-8")
            assert "# 未覆盖部分报告（全部单元）" in uncovered
            assert "## 1. demo.cpp" in uncovered
            assert "## 3. empty.cpp" in uncovered

            # 测试代码：代码 + Makefile + run.sh，跳过 doc/ 与 build/
            code_names = sorted(
                name for name in names if name.startswith("04_测试代码/")
            )
            code_prefix = "04_测试代码/1_Demo/1.1_dev/1.1.1_demo"
            assert f"{code_prefix}/test_demo.cpp" in code_names
            assert f"{code_prefix}/mirror/demo.cpp" in code_names
            assert f"{code_prefix}/stubs/stub_demo.c" in code_names
            assert f"{code_prefix}/Makefile" in code_names
            assert f"{code_prefix}/run.sh" in code_names
            assert not any("/doc/" in name for name in code_names)
            assert not any("/build/" in name for name in code_names)
            assert f"{code_prefix}/doc/" not in code_names
            assert f"{code_prefix}/build/" not in code_names
            assert zf.read(f"{code_prefix}/run.sh") == b"#!/usr/bin/env bash\necho run\n"
            # 工具链随测试代码一起打包，解压后可直接在单元目录执行 bash run.sh
            assert "04_测试代码/tools/gtest/" in code_names
            assert "04_测试代码/tools/lcov/" in code_names
            assert "04_测试代码/tools/gtest/include/gtest/gtest.h" in code_names
            assert "04_测试代码/tools/gtest/lib/libgtest.a" in code_names
            assert "04_测试代码/tools/lcov/bin/lcov" in code_names
            assert zf.read("04_测试代码/tools/gtest/include/gtest/gtest.h")
    finally:
        archive.close()


def test_export_artifacts_endpoint_returns_zip(tmp_path):
    import io
    import zipfile
    from fastapi.testclient import TestClient
    from app.main import app

    root = _make_root(tmp_path)
    client = TestClient(app)
    response = client.post(
        "/api/casegen/unit-report/export-artifacts",
        json={"directory": str(root)},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    assert "attachment" in response.headers["content-disposition"]
    assert "unit_test_artifacts.zip" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        names = zf.namelist()
        assert any(name.endswith("单元测试报告_") or ".xlsx" in name for name in names)
        assert any(name.endswith("未覆盖报告.md") for name in names)
