"""
集成测试报告。

解析集成测试目录内 ``test_*.cpp`` 中 AI 写入的 ``CASE_BEGIN`` / ``CASE_END``
用例注释（Test Class / Test API / Test Case ID / Test Case / Test Case Types /
Test method / Test case design method / precondition / Test Procedure /
Expect Result / Automation / Test Module），结合 ``doc/test_results.xml``
的 gtest 执行结果与 ``doc/coverage_uut.info`` 的 API 覆盖率，生成集成测试
报告数据，并按《软件集成测试用例模板.xlsx》导出 Excel。
"""
from __future__ import annotations

import io
import os
import re
import urllib.parse
from copy import copy
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.api.unit_report_routes import (
    _NEAR_LINE_DISTANCE,
    _TEST_MACRO_RE,
    _collect_test_files,
    _comment_content,
    _conclusion_of,
    _default_tester,
    _find_result,
    _normalize_field_key,
    _report_date,
    _resolve_existing_dir,
    _result_lookup,
)
from app.api.unit_run_routes import (
    _iso,
    _normalize_scan_root,
    _parse_coverage_summary,
    _parse_gtest_results,
    _parse_lcov_info,
)

router = APIRouter(prefix="/integration-report")

# CASE_BEGIN 注释字段（归一化后的 key）→ 报告行字段
_BLOCK_FIELDS = {
    "testclass": "suite",
    "测试类名": "suite",
    "testapi": "api",
    "测试接口": "api",
    "testcaseid": "case_id",
    "测试用例id": "case_id",
    "testcase": "case_name",
    "测试用例名称": "case_name",
    "testcasetypes": "case_type",
    "用例类型": "case_type",
    "testmethod": "test_method",
    "测试方法": "test_method",
    "testcasedesignmethod": "design_method",
    "测试用例设计方法": "design_method",
    "precondition": "precondition",
    "前置条件": "precondition",
    "testprocedure": "procedure",
    "测试步骤": "procedure",
    "expectresult": "expected_result",
    "预期结果": "expected_result",
    "automation": "automation",
    "是否可以自动化": "automation",
    "testmodule": "module",
    "被测试模块": "module",
}

# 报告列（顺序与 Excel 模板「2-测试用例」B~R 列一致）
REPORT_COLUMNS = [
    ("Test Class", "suite"),
    ("Test API", "api"),
    ("Test Case ID", "case_id"),
    ("Test Case", "case_name"),
    ("Test Case Types", "case_type"),
    ("Test method", "test_method"),
    ("Test case design method", "design_method"),
    ("precondition", "precondition"),
    ("Test Procedure", "procedure"),
    ("Version Change Record", "version_record"),
    ("Expect Result", "expected_result"),
    ("Actual Result", "actual_result"),
    ("Created By", "created_by"),
    ("Automation", "automation"),
    ("Test Module", "module"),
    ("Architecture ID", "architecture_id"),
    ("Comments", "comments"),
]


class IntegrationReportRequest(BaseModel):
    directory: str = ""
    tester: str = ""
    test_date: str = ""
    software_version: str = ""


# ---------------------------------------------------------------------------
# 源码 / 注释解析
# ---------------------------------------------------------------------------
def _parse_integration_test_source(path: str) -> tuple[list[dict], list[dict]]:
    """解析 CASE_BEGIN / CASE_END 注释块与 TEST / TEST_F 宏。"""
    blocks: list[dict] = []
    tests: list[dict] = []
    current: Optional[dict] = None
    try:
        handle = open(path, "r", encoding="utf-8", errors="ignore")
    except OSError:
        return blocks, tests
    with handle:
        for lineno, line in enumerate(handle, 1):
            content = _comment_content(line)
            if content is not None:
                normalized = content.strip()
                if normalized.startswith("CASE_BEGIN"):
                    current = {"line": lineno, "end_line": None}
                    continue
                if normalized.startswith("CASE_END"):
                    if current is not None:
                        current["end_line"] = lineno
                        blocks.append(current)
                        current = None
                    continue
                if current is not None and ":" in normalized:
                    key, _, value = normalized.partition(":")
                    field = _BLOCK_FIELDS.get(_normalize_field_key(key))
                    if field:
                        current[field] = value.strip()
                continue
            matched = _TEST_MACRO_RE.search(line)
            if matched:
                tests.append({
                    "line": lineno,
                    "suite": matched.group(1),
                    "case_name": matched.group(2),
                })
    return blocks, tests


def _unescape(text: str) -> str:
    """把注释中以字面量 \\n 表示的换行还原为真实换行。"""
    value = str(text or "").replace("\\r\\n", "\n").replace("\\n", "\n")
    return value.strip("\n")


def _clean(value: object, default: str = "N/A") -> str:
    text = str(value or "").strip()
    return text if text else default


def _build_rows(
    blocks: list[dict],
    tests: list[dict],
    lookup: dict,
    report_date: str,
    tester: str,
    software_version: str,
    source_name: str,
) -> tuple[list[dict], str]:
    pairs: list[tuple[Optional[dict], Optional[dict]]] = []
    used_blocks: set[int] = set()
    used_tests: set[int] = set()

    for block_index, block in enumerate(blocks):
        end_line = block.get("end_line") or block.get("line") or 0
        candidates = [
            (test_index, test)
            for test_index, test in enumerate(tests)
            if test_index not in used_tests
            and 0 < test["line"] - end_line <= _NEAR_LINE_DISTANCE
        ]
        matched = None
        for test_index, test in candidates:
            if (str(block.get("suite", "")).strip() == test["suite"]
                    and str(block.get("case_name", "")).strip() == test["case_name"]):
                matched = (test_index, test)
                break
        if matched is None and candidates:
            matched = candidates[0]
        if matched is not None:
            used_blocks.add(block_index)
            used_tests.add(matched[0])
            pairs.append((matched[1], block))

    for test_index, test in enumerate(tests):
        if test_index not in used_tests:
            pairs.append((test, None))
    for block_index, block in enumerate(blocks):
        if block_index not in used_blocks:
            pairs.append((None, block))

    pairs.sort(key=lambda item: (
        (item[0] or {}).get("line") or (item[1] or {}).get("line") or 0
    ))

    rows: list[dict] = []
    for order, (test, block) in enumerate(pairs, 1):
        block = block or {}
        test = test or {}
        suite = _clean(block.get("suite") or test.get("suite"))
        case_name = _clean(block.get("case_name") or test.get("case_name"))
        result = _find_result(lookup, suite, case_name)
        if result is None and test.get("case_name"):
            result = _find_result(lookup, test["suite"], test["case_name"])
        conclusion, actual, remark_fallback = _conclusion_of(result)

        actual_result = actual
        if block and not test:
            actual_result = "未执行（CASE 注释后未找到对应的 TEST 宏）"

        case_id = _clean(block.get("case_id"), f"TC_{order:03d}")
        rows.append({
            "case_no": str(order),
            "suite": suite,
            "api": _clean(block.get("api")),
            "case_id": case_id,
            "case_name": case_name,
            "case_type": _clean(block.get("case_type")),
            "test_method": _clean(block.get("test_method")),
            "design_method": _clean(block.get("design_method")),
            "precondition": _clean(_unescape(block.get("precondition")), "N/A"),
            "procedure": _clean(_unescape(block.get("procedure")), "N/A"),
            "expected_result": _clean(_unescape(block.get("expected_result")), "N/A"),
            "actual_result": actual_result,
            "conclusion": conclusion,
            "remark": remark_fallback,
            "automation": _clean(block.get("automation")),
            "module": _clean(block.get("module"), source_name),
            "version_record": "N/A",
            "created_by": tester or "N/A",
            "architecture_id": "N/A",
            "comments": "",
            "tester": tester or "N/A",
            "test_date": report_date,
            "software_version": software_version,
            "source_file": source_name,
            "source_line": test.get("line") or block.get("line"),
        })

    warning = ""
    if not blocks and tests:
        warning = "未找到 CASE_BEGIN 注释块，已按 TEST 宏生成基础用例行"
    elif not blocks and not tests:
        warning = "未找到 CASE_BEGIN 注释块与 TEST 宏"
    return rows, warning


def _count_rows(rows: list[dict]) -> dict:
    totals = {"cases": len(rows), "passed": 0, "failed": 0, "skipped": 0, "executed": 0}
    for row in rows:
        conclusion = row.get("conclusion")
        if conclusion == "Pass":
            totals["passed"] += 1
            totals["executed"] += 1
        elif conclusion == "Fail":
            totals["failed"] += 1
            totals["executed"] += 1
        elif conclusion == "Skip":
            totals["skipped"] += 1
    totals["not_run"] = totals["cases"] - totals["executed"] - totals["skipped"]
    return totals


def _coverage_metrics(info_files: list[dict]) -> dict:
    """从 coverage_uut.info 汇总行 / 函数 / 分支覆盖率（格式与 doc 报告一致）。"""
    line_hit = line_total = func_hit = func_total = branch_hit = branch_total = 0
    for item in info_files or []:
        lines = item.get("lines") or {}
        functions = item.get("functions") or {}
        branches = item.get("branches") or {}
        line_hit += int(lines.get("hit") or 0)
        line_total += int(lines.get("total") or 0)
        func_hit += int(functions.get("hit") or 0)
        func_total += int(functions.get("total") or 0)
        branch_hit += int(branches.get("hit") or 0)
        branch_total += int(branches.get("total") or 0)
    if not line_total and not func_total and not branch_total:
        return {}
    return {
        "lines": {
            "hit": line_hit,
            "total": line_total,
            "pct": round(line_hit * 100.0 / line_total, 1) if line_total else None,
        },
        "functions": {
            "hit": func_hit,
            "total": func_total,
            "pct": round(func_hit * 100.0 / func_total, 1) if func_total else None,
        },
        "branches": {
            "hit": branch_hit,
            "total": branch_total,
            "pct": round(branch_hit * 100.0 / branch_total, 1) if branch_total else None,
        },
    }


def _parse_lcov_metrics(info_path: str) -> dict:
    if not os.path.isfile(info_path):
        return {}
    try:
        files = _parse_lcov_info(info_path)
    except Exception:
        return {}
    if not files:
        return {}
    return _coverage_metrics(files)


def _build_report(req: IntegrationReportRequest, request: Optional[Request] = None) -> dict:
    directory = _resolve_existing_dir(req.directory, "集成测试目录")
    root = _normalize_scan_root(directory)
    tester = (req.tester or "").strip() or _default_tester(request)
    software_version = (req.software_version or "").strip() or "N/A"

    test_files = _collect_test_files(root)
    if not test_files:
        raise HTTPException(
            status_code=400,
            detail=f"测试目录中没有找到 test_*.cpp 用例文件: {root}",
        )

    files: list[dict] = []
    for test_file in test_files:
        blocks, tests = _parse_integration_test_source(test_file)
        case_dir = os.path.dirname(test_file)
        results_path = os.path.join(case_dir, "doc", "test_results.xml")
        results = _parse_gtest_results(results_path) if os.path.isfile(results_path) else None
        lookup = _result_lookup(results)
        report_date = (req.test_date or "").strip() or _report_date(
            results_path if os.path.isfile(results_path) else None)
        source_name = os.path.basename(test_file)
        rows, warning = _build_rows(
            blocks, tests, lookup, report_date, tester, software_version, source_name)

        summary_path = os.path.join(case_dir, "doc", "coverage_summary.txt")
        info_path = os.path.join(case_dir, "doc", "coverage_uut.info")
        coverage_summary = (
            _parse_coverage_summary(summary_path)
            if os.path.isfile(summary_path) else None
        )
        coverage = (
            (coverage_summary or {}).get("summary")
            or _parse_lcov_metrics(info_path)
            or None
        )

        files.append({
            "directory": case_dir,
            "relative_directory": ".",
            "test_file": source_name,
            "unit": source_name,
            "source_file": source_name,
            "has_report": results is not None,
            "report_generated_at": (
                _iso(os.stat(results_path).st_mtime)
                if os.path.isfile(results_path) else None
            ),
            "warning": warning,
            "rows": rows,
            "coverage": coverage,
            "totals": _count_rows(rows),
        })

    overall = {"files": len(files), "cases": 0, "passed": 0, "failed": 0,
               "skipped": 0, "executed": 0, "not_run": 0}
    for item in files:
        for key in ("cases", "passed", "failed", "skipped", "executed", "not_run"):
            overall[key] += item["totals"][key]

    all_rows = [row for item in files for row in item["rows"]]
    return {
        "directory": root,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "tester": tester,
        "test_date": (req.test_date or "").strip() or datetime.now().strftime("%Y-%m-%d"),
        "environment": "",
        "software_version": software_version,
        "files": files,
        "rows": all_rows,
        "totals": overall,
    }


# ---------------------------------------------------------------------------
# Excel 导出
# ---------------------------------------------------------------------------
_TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "templates", "integration_test", "软件集成测试用例模板.xlsx",
)
_CASE_SHEET_NAME = "2-测试用例"
_STATS_SHEET_NAME = "1-测试用例统计"
_INTRO_SHEET_NAME = "Introduction 简介"
_CASE_FIRST_DATA_ROW = 3
_CASE_TEMPLATE_DATA_ROWS = 4       # 模板在 3~6 行预留了带样式的数据行
_CASE_COLUMN_COUNT = 18            # A~R（B~R 为 17 个用例字段）
_STATS_FIRST_DATA_ROW = 4
_STATS_TEMPLATE_DATA_ROWS = 13     # 模板在 4~16 行预留了带样式的数据行
_STATS_COLUMN_COUNT = 10           # B~J


def _copy_row_style(sheet, source_row: int, target_row: int, max_column: int) -> None:
    for column in range(1, max_column + 1):
        source = sheet.cell(source_row, column)
        target = sheet.cell(target_row, column)
        target._style = copy(source._style)
    height = sheet.row_dimensions[source_row].height
    if height:
        sheet.row_dimensions[target_row].height = height


def _fill_case_sheet(sheet, rows: list[dict]) -> None:
    """把用例行写入「2-测试用例」B~R 列，按需扩展 / 裁剪模板数据行。"""
    total_rows = len(rows)
    if total_rows > _CASE_TEMPLATE_DATA_ROWS:
        for offset in range(_CASE_TEMPLATE_DATA_ROWS, total_rows):
            excel_row = _CASE_FIRST_DATA_ROW + offset
            _copy_row_style(sheet, _CASE_FIRST_DATA_ROW, excel_row, _CASE_COLUMN_COUNT)
    elif total_rows < _CASE_TEMPLATE_DATA_ROWS:
        # 保留至少一行带边框的空数据行，保证空白报告也有完整表格
        keep = max(total_rows, 1)
        if keep < _CASE_TEMPLATE_DATA_ROWS:
            sheet.delete_rows(
                _CASE_FIRST_DATA_ROW + keep,
                _CASE_TEMPLATE_DATA_ROWS - keep,
            )

    # 模板列顺序：B Test Class/C Test API/D Test Case ID/E Test Case/F Test Case Types/
    # G Test method/H Test case design method/I precondition/J Test Procedure/
    # K Version Change Record/L Expect Result/M Actual Result/N Created By/
    # O Automation/P Test Module/Q Architecture ID/R Comments
    column_keys = (
        "suite", "api", "case_id", "case_name", "case_type", "test_method",
        "design_method", "precondition", "procedure", "version_record",
        "expected_result", "actual_result", "created_by", "automation",
        "module", "architecture_id", "comments",
    )
    for index, row in enumerate(rows):
        excel_row = _CASE_FIRST_DATA_ROW + index
        sheet.cell(excel_row, 1, index + 1)
        for offset, key in enumerate(column_keys):
            sheet.cell(excel_row, 2 + offset, row.get(key, ""))


def _first_module(row: dict) -> str:
    module = str(row.get("module") or "").strip()
    return module or "N/A"


def _module_stats(rows: list[dict]) -> list[dict]:
    """按被测试模块（Test Module）汇总 API 覆盖与用例执行统计。"""
    order: list[str] = []
    groups: dict[str, list[dict]] = {}
    for row in rows:
        module = _first_module(row)
        if module not in groups:
            groups[module] = []
            order.append(module)
        groups[module].append(row)

    stats: list[dict] = []
    for module in order:
        group = groups[module]
        apis = []
        for row in group:
            api = str(row.get("api") or "").strip()
            if api and api.upper() != "N/A" and api not in apis:
                apis.append(api)
        executed_rows = [row for row in group if row.get("conclusion") in {"Pass", "Fail"}]
        covered_apis: list[str] = []
        for row in executed_rows:
            api = str(row.get("api") or "").strip()
            if api and api.upper() != "N/A" and api not in covered_apis:
                covered_apis.append(api)
        passed = sum(1 for row in group if row.get("conclusion") == "Pass")
        stats.append({
            "module": module,
            "api_total": len(apis),
            "api_covered": len(covered_apis),
            "cases": len(group),
            "executed": len(executed_rows),
            "passed": passed,
        })
    return stats


def _fill_stats_sheet(sheet, stats: list[dict]) -> None:
    total_rows = len(stats)
    if total_rows > _STATS_TEMPLATE_DATA_ROWS:
        for offset in range(_STATS_TEMPLATE_DATA_ROWS, total_rows):
            excel_row = _STATS_FIRST_DATA_ROW + offset
            _copy_row_style(sheet, _STATS_FIRST_DATA_ROW, excel_row, _STATS_COLUMN_COUNT)
    elif total_rows < _STATS_TEMPLATE_DATA_ROWS:
        keep = max(total_rows, 1)
        if keep < _STATS_TEMPLATE_DATA_ROWS:
            sheet.delete_rows(
                _STATS_FIRST_DATA_ROW + keep,
                _STATS_TEMPLATE_DATA_ROWS - keep,
            )

    for index, item in enumerate(stats):
        excel_row = _STATS_FIRST_DATA_ROW + index
        api_total = item["api_total"]
        api_covered = item["api_covered"]
        cases = item["cases"]
        executed = item["executed"]
        passed = item["passed"]
        sheet.cell(excel_row, 2, item["module"])
        sheet.cell(excel_row, 3, api_total)
        sheet.cell(excel_row, 4, api_covered)
        sheet.cell(excel_row, 5, api_covered / api_total if api_total else 0)
        sheet.cell(excel_row, 6, cases)
        sheet.cell(excel_row, 7, executed)
        sheet.cell(excel_row, 8, passed)
        sheet.cell(excel_row, 9, executed / cases if cases else 0)
        sheet.cell(excel_row, 10, passed / executed if executed else 0)


def _fill_intro_sheet(sheet, report: dict) -> None:
    """在 Introduction 简介「5 Test Object 测试对象」写入被测模块 / 功能 / 版本。"""
    rows = report.get("rows") or []
    order: list[str] = []
    modules: dict[str, list[str]] = {}
    for row in rows:
        module = _first_module(row)
        if module not in modules:
            modules[module] = []
            order.append(module)
        api = str(row.get("api") or "").strip()
        if api and api.upper() != "N/A" and api not in modules[module]:
            modules[module].append(api)

    if not order:
        return
    version = str(report.get("software_version") or "N/A")
    # 模板在 28 行是表头，29 行是带样式的数据行；写入多行时按 29 行样式扩展
    first_row = 29
    extra = len(order) - 1
    if extra > 0:
        for rng in list(sheet.merged_cells.ranges):
            if rng.min_row >= first_row:
                try:
                    sheet.unmerge_cells(str(rng))
                except (ValueError, KeyError):
                    pass
        sheet.insert_rows(first_row + 1, extra)
    base_style = [sheet.cell(first_row, column)._style for column in range(2, 9)]
    base_height = sheet.row_dimensions[first_row].height
    for index, module in enumerate(order):
        row_index = first_row + index
        if index > 0:
            for offset, style in enumerate(base_style):
                sheet.cell(row_index, 2 + offset)._style = copy(style)
            if base_height:
                sheet.row_dimensions[row_index].height = base_height
        sheet.cell(row_index, 2, module)
        sheet.cell(row_index, 3, "、".join(modules[module]) if modules[module] else "N/A")
        sheet.cell(row_index, 6, version)
        # 还原模板 C:E（功能）与 F:H（软件版本）的合并单元格
        sheet.merge_cells(
            start_row=row_index, start_column=3, end_row=row_index, end_column=5)
        sheet.merge_cells(
            start_row=row_index, start_column=6, end_row=row_index, end_column=8)


def _export_workbook(report: dict) -> io.BytesIO:
    """把集成测试报告数据填写到项目内的软件集成测试用例模板。"""
    from openpyxl import load_workbook

    if not os.path.isfile(_TEMPLATE_PATH):
        raise HTTPException(
            status_code=503,
            detail=f"集成测试报告模板不存在: {_TEMPLATE_PATH}",
        )

    try:
        workbook = load_workbook(_TEMPLATE_PATH)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"加载集成测试报告模板失败: {exc}") from exc

    rows = list(report.get("rows") or [])
    case_sheet = workbook[_CASE_SHEET_NAME]
    _fill_case_sheet(case_sheet, rows)

    stats_sheet = workbook[_STATS_SHEET_NAME]
    _fill_stats_sheet(stats_sheet, _module_stats(rows))

    intro = workbook[_INTRO_SHEET_NAME]
    _fill_intro_sheet(intro, report)

    # 封面日期与测试日期保持一致
    cover = workbook["Cover文件封面"]
    try:
        test_date = datetime.strptime(str(report.get("test_date") or ""), "%Y-%m-%d")
        cover["A17"] = test_date
    except (ValueError, TypeError):
        pass

    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return buffer


@router.post("/build")
def build_integration_test_report(payload: IntegrationReportRequest, request: Request):
    """按集成测试目录解析 CASE_BEGIN 用例表并关联 gtest 结果。"""
    return _build_report(payload, request)


@router.post("/export")
def export_integration_test_report(payload: IntegrationReportRequest, request: Request):
    """导出 Excel：按《软件集成测试用例模板》填写用例表与统计表。"""
    report = _build_report(payload, request)
    buffer = _export_workbook(report)
    filename = f"集成测试报告_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    quoted = urllib.parse.quote(filename)
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"integration_test_report.xlsx\"; filename*=UTF-8''{quoted}"
        )
    }
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )
