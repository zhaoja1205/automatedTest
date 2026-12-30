"""
单元测试报告。

从测试目录中的 `test_*.cpp` 提取 AI 写入的 `CASE_BEGIN` / `CASE_END`
用例设计注释，结合用例 `doc/test_results.xml` 中的实际执行结果，按
「每个源文件一张表」的形式生成报告数据，并支持导出 Excel。
"""
from __future__ import annotations

import io
import os
import re
import tempfile
import urllib.parse
import zipfile
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.api.unit_run_routes import (
    _SKIP_DIRS,
    _iso,
    _normalize_scan_root,
    _parse_coverage_summary,
    _parse_gtest_results,
    _parse_uncovered_markdown,
    _resolve_existing_dir,
)

router = APIRouter(prefix="/unit-report")

_MAX_TEST_FILES = 2000
_NEAR_LINE_DISTANCE = 20

# CASE_BEGIN 注释字段 → 报告列
_BLOCK_FIELDS = {
    "case序号": "case_no",
    "id": "design_id",
    "unit": "unit",
    "function": "function",
    "testsuite": "suite",
    "testcase": "case_name",
    "测试用例设计方法": "design_method",
    "测试方法": "test_method",
    "测试先决条件": "precondition",
    "测试环境": "environment",
    "casetype": "case_type",
    "priority": "priority",
    "testinput": "test_input",
    "expectedresult": "expected_result",
    "实际输出": "actual_output",
    "判定结论": "conclusion",
    "备注": "remark",
    "测试人员": "tester",
    "测试日期": "test_date",
}

# 报告列（顺序与页面 / Excel 一致）
REPORT_COLUMNS = [
    ("Case 序号", "case_no"),
    ("ID", "design_id"),
    ("Unit", "unit"),
    ("Function", "function"),
    ("Test Suite", "suite"),
    ("Test Case", "case_name"),
    ("测试用例设计方法", "design_method"),
    ("测试方法", "test_method"),
    ("测试先决条件", "precondition"),
    ("测试环境", "environment"),
    ("Case Type", "case_type"),
    ("Priority", "priority"),
    ("Test Input", "test_input"),
    ("Expected Result", "expected_result"),
    ("实际输出", "actual_output"),
    ("判定结论", "conclusion"),
    ("备注", "remark"),
    ("测试人员", "tester"),
    ("测试日期", "test_date"),
]

_TEST_MACRO_RE = re.compile(
    r"\bTEST(?:_F|_P)?\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*,\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)"
)


class UnitReportRequest(BaseModel):
    directory: str = ""
    tester: str = ""
    test_date: str = ""
    environment: str = ""
    cases_only: bool = False  # 只下载用例表格：去掉 Summary / Verification 两个 sheet


# ---------------------------------------------------------------------------
# 源码 / 注释解析
# ---------------------------------------------------------------------------
def _normalize_field_key(raw: str) -> str:
    return re.sub(r"\s+", "", (raw or "").replace("：", ":")).strip().lower()


def _comment_content(line: str) -> Optional[str]:
    stripped = line.strip()
    if stripped.startswith("//"):
        return stripped[2:].strip()
    return None


def _parse_test_source(path: str) -> tuple[list[dict], list[dict]]:
    """解析 CASE_BEGIN/END 注释块与 TEST/TEST_F 宏。"""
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


def _result_lookup(results: Optional[dict]) -> dict:
    lookup: dict[tuple[str, str], dict] = {}
    if not results:
        return lookup
    for suite in results.get("suites") or []:
        suite_name = suite.get("name", "")
        for case in suite.get("cases") or []:
            name = case.get("name", "")
            lookup[(suite_name, name)] = case
            classname = case.get("classname", "")
            if classname:
                lookup.setdefault((classname, name), case)
    return lookup


def _find_result(lookup: dict, suite: str, case_name: str) -> Optional[dict]:
    if not case_name:
        return None
    if (suite, case_name) in lookup:
        return lookup[(suite, case_name)]
    for (_suite, name), case in lookup.items():
        if name == case_name:
            return case
    return None


def _report_date(path: Optional[str]) -> str:
    if path and os.path.isfile(path):
        try:
            return datetime.fromtimestamp(os.stat(path).st_mtime).strftime("%Y-%m-%d")
        except OSError:
            pass
    return date.today().isoformat()


def _conclusion_of(result: Optional[dict]) -> tuple[str, str, str]:
    """返回（判定结论, 实际输出, 备注兜底）。备注只在 Fail / N/A（Skip、Not Run）时填写。"""
    if result is None:
        return "Not Run", "未执行（尚无 gtest 报告）", "尚未运行"
    status = result.get("status")
    message = (result.get("failure_message") or "").strip()
    if status == "failed":
        output = message[:4000] if message else "gtest 断言失败"
        remark = (result.get("failure_type") or "").strip() or "gtest 断言失败"
        return "Fail", output, remark
    if status == "skipped":
        return "Skip", message[:4000] if message else "用例被跳过", "gtest 跳过"
    return "Pass", "断言全部通过", ""


_REMARK_CONCLUSIONS = {"Fail", "Skip", "Not Run", "N/A"}


def _row_remark(block_remark: str, conclusion: str, fallback: str) -> str:
    """仅在 Fail / N/A 时保留备注；Pass 等结论的无效备注直接清空。"""
    if conclusion not in _REMARK_CONCLUSIONS:
        return ""
    return block_remark or fallback


def _build_rows(
    blocks: list[dict],
    tests: list[dict],
    lookup: dict,
    report_date: str,
    tester: str,
    environment: str,
    unit_name: str,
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
        suite = str(block.get("suite") or test.get("suite") or "N/A").strip() or "N/A"
        case_name = str(block.get("case_name") or test.get("case_name") or "N/A").strip() or "N/A"
        result = _find_result(lookup, suite, case_name)
        if result is None and test.get("case_name"):
            result = _find_result(lookup, test["suite"], test["case_name"])
        conclusion, actual, remark_fallback = _conclusion_of(result)

        row_env = str(block.get("environment") or "").strip()
        if not row_env or row_env.upper() == "N/A":
            row_env = environment or "N/A"

        conclusion = str(block.get("conclusion") or conclusion)
        remark = _row_remark(str(block.get("remark") or "").strip(),
                             conclusion, remark_fallback)
        if block and not test:
            conclusion = "Not Run"
            actual = "未执行（CASE 注释后未找到对应的 TEST 宏）"
            remark = "请检查用例代码"

        rows.append({
            "case_no": str(block.get("case_no") or order),
            "design_id": str(block.get("design_id") or "N/A"),
            "unit": str(block.get("unit") or unit_name),
            "function": str(block.get("function") or "N/A"),
            "suite": suite,
            "case_name": case_name,
            "design_method": str(block.get("design_method") or "N/A"),
            "test_method": str(block.get("test_method") or "N/A"),
            "precondition": str(block.get("precondition") or "N/A"),
            "environment": row_env,
            "case_type": str(block.get("case_type") or "N/A"),
            "priority": str(block.get("priority") or "N/A"),
            "test_input": str(block.get("test_input") or "N/A"),
            "expected_result": str(block.get("expected_result") or "N/A"),
            "actual_output": str(block.get("actual_output") or actual),
            "conclusion": conclusion,
            "remark": remark,
            "tester": tester or "N/A",
            "test_date": report_date,
            "source_line": test.get("line") or (block or {}).get("line"),
        })

    warning = ""
    if not blocks and tests:
        warning = "未找到 CASE_BEGIN 注释块，已按 TEST 宏生成基础用例行"
    elif not blocks and not tests:
        warning = "未找到 CASE_BEGIN 注释块与 TEST 宏"
    return rows, warning


def _collect_test_files(root: str) -> list[str]:
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            name for name in dirnames
            if not name.startswith(".") and name not in _SKIP_DIRS
        )
        for filename in sorted(filenames):
            if filename.startswith("test_") and filename.endswith(".cpp"):
                files.append(os.path.join(dirpath, filename))
                if len(files) >= _MAX_TEST_FILES:
                    return files
    return files


def _unit_name(test_file: str) -> str:
    name = os.path.basename(test_file)
    if name.startswith("test_"):
        name = name[len("test_"):]
    return name or os.path.basename(test_file)


def _count_rows(rows: list[dict]) -> dict:
    totals = {"cases": len(rows), "passed": 0, "failed": 0, "skipped": 0, "not_run": 0}
    for row in rows:
        conclusion = row.get("conclusion")
        if conclusion == "Pass":
            totals["passed"] += 1
        elif conclusion == "Fail":
            totals["failed"] += 1
        elif conclusion == "Skip":
            totals["skipped"] += 1
        else:
            totals["not_run"] += 1
    return totals


def _default_tester(request: Optional[Request] = None) -> str:
    if request is None:
        return ""
    session = getattr(request.state, "session", None)
    workspace = getattr(session, "workspace", None)
    return str(getattr(workspace, "tester_name", "") or "").strip()


def _build_report(req: UnitReportRequest, request: Optional[Request] = None) -> dict:
    directory = _resolve_existing_dir(req.directory, "单元测试目录")
    root = _normalize_scan_root(directory)
    tester = (req.tester or "").strip() or _default_tester(request)

    test_files = _collect_test_files(root)
    if not test_files:
        raise HTTPException(
            status_code=400,
            detail=f"测试目录中没有找到 test_*.cpp 用例文件: {root}",
        )

    files: list[dict] = []
    for test_file in test_files:
        blocks, tests = _parse_test_source(test_file)
        case_dir = os.path.dirname(test_file)
        unit_name = _unit_name(test_file)
        results_path = os.path.join(case_dir, "doc", "test_results.xml")
        results = _parse_gtest_results(results_path) if os.path.isfile(results_path) else None
        lookup = _result_lookup(results)
        report_date = (req.test_date or "").strip() or _report_date(
            results_path if os.path.isfile(results_path) else None)
        rows, warning = _build_rows(
            blocks, tests, lookup, report_date,
            tester, (req.environment or "").strip(), unit_name,
            )
        coverage_path = os.path.join(case_dir, "doc", "coverage_summary.txt")
        coverage_summary = (
            _parse_coverage_summary(coverage_path)
            if os.path.isfile(coverage_path) else None
        )
        relative_directory = os.path.relpath(case_dir, root).replace(os.sep, "/")
        files.append({
            "directory": case_dir,
            "relative_directory": relative_directory,
            "test_file": os.path.basename(test_file),
            "unit": unit_name,
            "source_file": unit_name,
            "functions": _source_functions(case_dir, unit_name),
            "has_report": results is not None,
            "report_generated_at": (
                _iso(os.stat(results_path).st_mtime)
                if os.path.isfile(results_path) else None
            ),
            "warning": warning,
            "rows": rows,
            "coverage": (
                coverage_summary.get("summary") if coverage_summary else None
            ),
            "totals": _count_rows(rows),
        })

    overall = {"files": len(files), "cases": 0, "passed": 0, "failed": 0,
               "skipped": 0, "not_run": 0}
    for item in files:
        for key in ("cases", "passed", "failed", "skipped", "not_run"):
            overall[key] += item["totals"][key]

    return {
        "directory": root,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "tester": tester,
        "test_date": (req.test_date or "").strip() or date.today().isoformat(),
        "environment": (req.environment or "").strip(),
        "files": files,
        "totals": overall,
    }


_TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "templates", "unit_test", "单元测试用例模板.xlsx",
)
_MODULE_SHEET_NAME = "M01"
_MODULE_FIRST_DATA_ROW = 12
_MODULE_TEMPLATE_DATA_ROWS = 22  # 模板在 12~33 行预留了带样式的数据行
_MODULE_TABLE_COLUMNS = 21      # A~U：19 个用例字段 + 测试日志链接 + BugID
_MODULE_COLUMN_KEYS = [key for _, key in REPORT_COLUMNS]
# 导出时留空、由测试人员手工填写的列：实际输出 / 判定结论 / 备注 / 测试人员 / 测试日期
_MODULE_BLANK_KEYS = {
    "actual_output", "conclusion", "remark", "tester", "test_date",
}
_MIN_TABLE_ROWS = 5             # 各数据表最少保留的数据行数（无数据也保留 5 行）


def _module_sheet_title(item: dict, used: set[str], index: int) -> str:
    """新模板 Module 表命名：M01_<源文件名>（与 Outline 2.4 的 I 列说明一致）。"""
    source = os.path.basename(
        str(item.get("unit") or item.get("test_file") or "Unit").replace("\\", "/"))
    source = re.sub(r"[\[\]:*?/\\]", "_", source) or "Unit"
    base = f"M{index:02d}_{source}"
    if len(base) > 31:
        base = base[:31].rstrip("_")
    title = base
    suffix = 1
    while title in used:
        suffix += 1
        tail = f"_{suffix}"
        title = f"{base[:31 - len(tail)]}{tail}"
    used.add(title)
    return title


def _copy_row_style(sheet, source_row: int, target_row: int, max_column: int) -> None:
    from copy import copy

    for column in range(1, max_column + 1):
        source = sheet.cell(source_row, column)
        target = sheet.cell(target_row, column)
        target._style = copy(source._style)
    height = sheet.row_dimensions[source_row].height
    if height:
        sheet.row_dimensions[target_row].height = height


def _percent(part: int, total: int) -> str:
    if not total:
        return "0.0%"
    return f"{part * 100.0 / total:.1f}%"


def _ratio(part: int, total: int) -> float:
    if not total:
        return 0.0
    return part / total


def _fill_module_sheet(
    sheet, item: dict, title: str, cases_only: bool = False,
) -> None:
    sheet.title = title
    rows = item.get("rows") or []

    for index, row in enumerate(rows):
        excel_row = _MODULE_FIRST_DATA_ROW + index
        if excel_row >= _MODULE_FIRST_DATA_ROW + _MODULE_TEMPLATE_DATA_ROWS:
            # 扩充行必须复制整行（A~U）的样式，未填写的 T/U 列也要有边框
            _copy_row_style(
                sheet, _MODULE_FIRST_DATA_ROW, excel_row, _MODULE_TABLE_COLUMNS)
        for column, key in enumerate(_MODULE_COLUMN_KEYS, 1):
            # 只有「下载用例」模式留空实测填写列，完整测试报告仍填写全部字段
            if cases_only and key in _MODULE_BLANK_KEYS:
                continue
            value = row.get(key, "")
            if key == "case_no" and isinstance(value, str) and value.isdigit():
                value = int(value)
            sheet.cell(excel_row, column, value)

    # 无用例的源文件也保留至少 5 行带边框的空白数据行，让报告里仍能看到完整空表
    kept_rows = max(len(rows), _MIN_TABLE_ROWS)
    if kept_rows < _MODULE_TEMPLATE_DATA_ROWS:
        sheet.delete_rows(
            _MODULE_FIRST_DATA_ROW + kept_rows,
            _MODULE_TEMPLATE_DATA_ROWS - kept_rows,
        )

    # 新模板统计区位于 O2:Q8，沿用模板的公式统计，但引用范围改为实际保留的
    # 数据行（12 ~ last_row），这样修改「判定结论」列时统计结果会动态更新。
    first_row = _MODULE_FIRST_DATA_ROW
    last_row = first_row + kept_rows - 1
    conclusion_range = f"P{first_row}:P{last_row}"
    sheet["P3"] = f"=COUNTA(B{first_row}:B{last_row})"
    sheet["P4"] = f'=COUNTIF({conclusion_range},"Pass")'
    sheet["Q4"] = "=IF(P3=0,0,P4/P3)"
    sheet["P5"] = f'=COUNTIF({conclusion_range},"Fail")'
    sheet["Q5"] = "=IF(P3=0,0,P5/P3)"
    sheet["P6"] = (
        f'=COUNTIF({conclusion_range},"N/A")'
        f'+COUNTIF({conclusion_range},"Skip")'
        f'+COUNTIF({conclusion_range},"Not Run")'
    )
    sheet["Q6"] = "=IF(P3=0,0,P6/P3)"
    sheet["P7"] = f'=COUNTIF({conclusion_range},"Block")'
    sheet["Q7"] = "=IF(P3=0,0,P7/P3)"
    sheet["P8"] = "=P3"


_OUTLINE_TABLE_START = 10
_OUTLINE_TEMPLATE_TABLE_ROWS = 40   # 模板 10~49 行
_OUTLINE_SOURCE_COLUMN = 8          # H：Module 编号 + 源文件名
_OUTLINE_SHEET_COLUMN = 9           # I：源文件对应的单元测试 sheet 名
_OUTLINE_FUNCTION_COLUMNS = tuple(range(10, 19))  # J~R
_OUTLINE_FUNCTIONS_PER_ROW = len(_OUTLINE_FUNCTION_COLUMNS)


def _hierarchy_labels(item: dict) -> tuple[str, str, str]:
    """从相对目录的编号名称生成 类别 / 器件 / 用例 三级 Module 标签。"""
    series: list[tuple[str, str]] = []
    for part in (item.get("relative_directory") or "").split("/"):
        matched = re.match(r"^(\d+(?:\.\d+)*)_(.*)$", part)
        if matched:
            series.append((matched.group(1), matched.group(2)))
    unit = item.get("unit") or "Unit"
    category = (f"Module {series[0][0]}: {series[0][1]}"
                if len(series) > 0 else f"Module: {unit}")
    device = (f"Module {series[1][0]}: {series[1][1]}"
              if len(series) > 1 else category)
    source = (f"Module {series[2][0]}: {unit}"
              if len(series) > 2 else f"Module: {unit}")
    return category, device, source


def _unique_functions(item: dict) -> list[str]:
    names: list[str] = []
    for row in item.get("rows") or []:
        name = str(row.get("function") or "").strip()
        if name and name.upper() != "N/A" and name not in names:
            names.append(name)
    return names


# ---------------------------------------------------------------------------
# 被测源文件函数名提取（用于 Summary results of software 的 Function name 列）
# ---------------------------------------------------------------------------
_FN_KEYWORDS = {
    "if", "else", "for", "while", "do", "switch", "case", "default", "break",
    "continue", "return", "goto", "try", "catch", "throw", "sizeof", "alignof",
    "decltype", "static_assert", "namespace", "using", "typedef", "class",
    "struct", "union", "enum", "template", "typename", "operator",
}
_FN_RETURN_MODIFIERS = {
    "virtual", "static", "inline", "explicit", "constexpr", "consteval",
    "friend", "extern", "register", "thread_local",
}
_FN_TAIL_RE = re.compile(
    r"^(?:(?:const|volatile|mutable|override|final|try)\b|"
    r"noexcept(?:\s*\([^()]*\))?|throw\s*\([^()]*\)|"
    r"__attribute__\s*\(\([^()]*\)\)|&|&&|\s)*"
    r"(?:->\s*[^;{}]+)?"
    r"(?:(?<!:):(?!:)[^;{}]*)?$",
    re.S,
)


def _strip_c_literals(text: str) -> str:
    """去掉注释与字符串/字符字面量内容，保留换行以维持语句边界。"""
    out: list[str] = []
    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        if ch == "/" and i + 1 < length and text[i + 1] == "/":
            end = text.find("\n", i)
            if end < 0:
                break
            out.append("\n")
            i = end + 1
            continue
        if ch == "/" and i + 1 < length and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            stop = end + 2 if end >= 0 else length
            out.append("\n" * text.count("\n", i, stop))
            i = stop
            continue
        if ch in ('"', "'"):
            quote = ch
            out.append(quote)
            i += 1
            while i < length:
                current = text[i]
                if current == "\\":
                    i += 2
                    continue
                if current == quote:
                    out.append(quote)
                    i += 1
                    break
                if current == "\n":
                    out.append("\n")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_preprocessor_lines(text: str) -> str:
    out: list[str] = []
    continuation = False
    for line in text.split("\n"):
        if continuation or line.lstrip().startswith("#"):
            continuation = line.rstrip().endswith("\\")
            out.append("")
            continue
        out.append(line)
    return "\n".join(out)


def _matching_pair(text: str, start: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for index in range(start, len(text)):
        if text[index] == open_ch:
            depth += 1
        elif text[index] == close_ch:
            depth -= 1
            if depth == 0:
                return index
    return len(text) - 1


def _strip_template_and_labels(header: str) -> str:
    while True:
        matched = re.match(r"^\s*template\s*<", header)
        if not matched:
            break
        start = header.find("<", matched.start())
        header = header[_matching_pair(header, start, "<", ">") + 1:]
    return re.sub(
        r"^(?:\s*(?:public|private|protected)\s*:\s*)+", "", header)


def _scope_of_header(header: str) -> tuple[Optional[str], str]:
    if re.match(r"^(?:inline\s+)?namespace\b", header):
        matched = re.search(r"\bnamespace\s+([A-Za-z_]\w*)", header)
        return "namespace", matched.group(1) if matched else ""
    if re.match(r"^extern\b", header) and "(" not in header:
        return "namespace", ""
    matched = re.match(
        r"^(?:typedef\s+)?(?:class|struct|union|enum(?:\s+class)?)\b", header)
    if matched:
        name = re.match(r"\s+([A-Za-z_]\w*)", header[matched.end():])
        return "class", name.group(1) if name else ""
    return None, ""


def _function_name_of_header(header: str, scopes: list[tuple[str, str]]) -> Optional[str]:
    header = _strip_template_and_labels(header).strip()
    if not header:
        return None
    scope_kind, _ = _scope_of_header(header)
    if scope_kind:
        return None
    paren = None
    angle = 0
    bracket = 0
    for index, ch in enumerate(header):
        if ch == "<":
            angle += 1
        elif ch == ">" and angle > 0:
            angle -= 1
        elif ch == "[":
            bracket += 1
        elif ch == "]" and bracket > 0:
            bracket -= 1
        elif ch == "(" and angle == 0 and bracket == 0:
            paren = index
            break
    if paren is None:
        return None
    close = _matching_pair(header, paren, "(", ")")
    if close >= len(header):
        return None
    tail = header[close + 1:].strip()
    if tail and not _FN_TAIL_RE.match(tail):
        return None
    prefix = header[:paren].rstrip()
    matched = re.search(
        r"(?:(?P<qual>[A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*)\s*::\s*)?"
        r"(?P<name>~?[A-Za-z_]\w*)\s*$", prefix)
    if not matched:
        return None
    name = matched.group("name")
    if name in _FN_KEYWORDS:
        return None
    qualifier = re.sub(r"\s+", "", matched.group("qual") or "")
    ret_prefix = prefix[:matched.start()].strip()
    ret_tokens = [token for token in re.split(r"\s+", ret_prefix) if token]
    while ret_tokens and ret_tokens[-1] in _FN_RETURN_MODIFIERS:
        ret_tokens.pop()
    while ret_tokens and ret_tokens[0] in _FN_RETURN_MODIFIERS:
        ret_tokens.pop(0)
    has_return_type = bool(ret_tokens)
    if ret_prefix.endswith((".", "->", "=")):
        return None
    active_class = next(
        (name for kind, name in reversed(scopes) if kind == "class" and name), "")
    active_namespaces = [
        name for kind, name in scopes if kind == "namespace" and name]
    if qualifier:
        parts = qualifier.split("::")
        while parts and parts[0] in active_namespaces:
            parts.pop(0)
        return "::".join(parts + [name])
    if active_class:
        if not has_return_type and name not in (active_class, f"~{active_class}"):
            return None
        return f"{active_class}::{name}"
    if not has_return_type:
        return None
    return name


def _source_function_names(text: str) -> list[str]:
    """提取 C/C++ 源文件中定义的全部函数名（类成员带 Class:: 作用域）。"""
    cleaned = _strip_preprocessor_lines(_strip_c_literals(text))
    names: list[str] = []
    scopes: list[tuple[str, str]] = []
    stmt_start = 0
    index = 0
    length = len(cleaned)
    while index < length:
        ch = cleaned[index]
        if ch == "{":
            header = cleaned[stmt_start:index]
            scope_kind, scope_name = _scope_of_header(
                _strip_template_and_labels(header).strip())
            if scope_kind:
                scopes.append((scope_kind, scope_name))
                index += 1
                stmt_start = index
                continue
            function = _function_name_of_header(header, scopes)
            if function:
                if function not in names:
                    names.append(function)
                index = _matching_pair(cleaned, index, "{", "}") + 1
                stmt_start = index
                continue
            scopes.append(("block", ""))
            index += 1
            stmt_start = index
            continue
        if ch == "}":
            if scopes:
                scopes.pop()
            index += 1
            stmt_start = index
            continue
        if ch == ";":
            stmt_start = index + 1
        index += 1
    return names


def _source_functions(case_dir: str, unit: str) -> list[str]:
    path = os.path.join(case_dir, "mirror", os.path.basename(unit or ""))
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            return _source_function_names(handle.read())
    except OSError:
        return []


def _outline_layout(items: list[dict], titles: list[str]) -> list[dict]:
    layout: list[dict] = []
    cursor = _OUTLINE_TABLE_START
    for item, title in zip(items, titles):
        functions = _unique_functions(item)
        blocks = max(1, -(-len(functions) // _OUTLINE_FUNCTIONS_PER_ROW))
        rows = blocks
        category, device, source = _hierarchy_labels(item)
        layout.append({
            "start": cursor,
            "end": cursor + rows - 1,
            "rows": rows,
            "category": category,
            "device": device,
            "source": source,
            "sheet_title": title,
            "functions": functions,
        })
        cursor += rows
    return layout


def _fill_outline_sheet(workbook, items: list[dict], titles: list[str]) -> None:
    """填充 Outline 的 2.2 Test object：按 Module 分层写入右侧单元格，并删除多余行。"""
    from copy import copy

    sheet = workbook["Outline"]
    layout = _outline_layout(items, titles)
    needed_rows = max(
        layout[-1]["end"] - _OUTLINE_TABLE_START + 1, _MIN_TABLE_ROWS)

    tool_start_row = _OUTLINE_TABLE_START + _OUTLINE_TEMPLATE_TABLE_ROWS
    template_height = sheet.row_dimensions[_OUTLINE_TABLE_START].height or 45.6

    # 记录 2.2 表格下方两行说明文字的样式 / 行高 / 内容
    tool_rows: list[dict] = []
    for source_row in (tool_start_row, tool_start_row + 1):
        cells = []
        for column in range(3, 19):
            cell = sheet.cell(source_row, column)
            cells.append((copy(cell._style), cell.value))
        tool_rows.append({
            "height": sheet.row_dimensions[source_row].height,
            "cells": cells,
        })

    # 解除 2.2 表格及下方说明行的全部合并，便于删除 / 插入行
    for rng in list(sheet.merged_cells.ranges):
        if rng.min_row >= _OUTLINE_TABLE_START:
            try:
                sheet.unmerge_cells(str(rng))
            except (ValueError, KeyError):
                pass

    delta = needed_rows - _OUTLINE_TEMPLATE_TABLE_ROWS
    if delta > 0:
        sheet.insert_rows(tool_start_row, delta)
    elif delta < 0:
        sheet.delete_rows(_OUTLINE_TABLE_START + needed_rows, -delta)
    new_tool_row = _OUTLINE_TABLE_START + needed_rows
    new_ref_row = new_tool_row + 1

    # 恢复说明行的样式 / 行高（delete_rows / insert_rows 不会移动单元格样式）
    for offset, saved in enumerate(tool_rows):
        row_index = new_tool_row + offset
        for index, column in enumerate(range(3, 19)):
            style, _value = saved["cells"][index]
            sheet.cell(row_index, column)._style = copy(style)
        if saved["height"]:
            sheet.row_dimensions[row_index].height = saved["height"]

    base_style = copy(sheet.cell(_OUTLINE_TABLE_START, 12)._style)
    for row_index in range(_OUTLINE_TABLE_START, _OUTLINE_TABLE_START + needed_rows):
        sheet.row_dimensions[row_index].height = template_height
        for column in range(2, 19):
            cell = sheet.cell(row_index, column)
            cell._style = copy(base_style)
            cell.value = None

    # 填充分层：C=类别，D:G=器件，H=用例（源文件），I=单元测试 sheet 名，J~R=函数名
    for entry in layout:
        sheet.cell(entry["start"], 3, entry["category"])
        sheet.cell(entry["start"], 4, entry["device"])
        sheet.cell(entry["start"], _OUTLINE_SOURCE_COLUMN, entry["source"])
        sheet.cell(entry["start"], _OUTLINE_SHEET_COLUMN, entry["sheet_title"])
        functions = entry["functions"]
        for block in range(entry["rows"]):
            row_index = entry["start"] + block
            chunk = functions[block * _OUTLINE_FUNCTIONS_PER_ROW:
                              (block + 1) * _OUTLINE_FUNCTIONS_PER_ROW]
            for index, name in enumerate(chunk):
                sheet.cell(row_index, _OUTLINE_FUNCTION_COLUMNS[index], name)

    # 合并单元格：B 大单元格 + 类别 / 器件 / 源文件分层
    sheet["B10"] = "2.2Test object"
    if needed_rows > 1:
        sheet.merge_cells(
            start_row=_OUTLINE_TABLE_START, start_column=2,
            end_row=_OUTLINE_TABLE_START + needed_rows - 1, end_column=2)

    category_groups: list[dict] = []
    device_groups: list[dict] = []
    for entry in layout:
        if category_groups and category_groups[-1]["label"] == entry["category"]:
            category_groups[-1]["end"] = entry["end"]
        else:
            category_groups.append({"label": entry["category"],
                                    "start": entry["start"],
                                    "end": entry["end"]})
        if device_groups and device_groups[-1]["label"] == entry["device"]:
            device_groups[-1]["end"] = entry["end"]
        else:
            device_groups.append({"label": entry["device"],
                                  "start": entry["start"],
                                  "end": entry["end"]})

    for group in category_groups:
        if group["start"] != group["end"]:
            sheet.merge_cells(
                start_row=group["start"], start_column=3,
                end_row=group["end"], end_column=3)
    for group in device_groups:
        sheet.merge_cells(
            start_row=group["start"], start_column=4,
            end_row=group["end"], end_column=7)
    for entry in layout:
        if entry["rows"] > 1:
            for column in (_OUTLINE_SOURCE_COLUMN, _OUTLINE_SHEET_COLUMN):
                sheet.merge_cells(
                    start_row=entry["start"], start_column=column,
                    end_row=entry["end"], end_column=column)

    sheet.merge_cells(
        start_row=new_tool_row, start_column=3,
        end_row=new_tool_row, end_column=18)
    sheet.merge_cells(
        start_row=new_ref_row, start_column=3,
        end_row=new_ref_row, end_column=18)


_COVER_SHEET_NAME = "文件封面Cover"
_COVER_TITLE_CELL = "A15"
_COVER_CASE_TITLE = "Software Unit Test Case软件单元测试用例"
_COVER_REPORT_TITLE = "Software Unit Test Report软件单元测试报告"


def _fill_cover_sheet(workbook, cases_only: bool = False) -> None:
    """完整测试报告封面标题为「测试报告」，下载用例保持「测试用例」。"""
    sheet = workbook[_COVER_SHEET_NAME]
    sheet[_COVER_TITLE_CELL] = _COVER_CASE_TITLE if cases_only else _COVER_REPORT_TITLE


_COVERAGE_SHEET_NAME = "覆盖率结果统计Coverage Statistics"
_COVERAGE_FIRST_DATA_ROW = 3
_COVERAGE_TEMPLATE_DATA_ROWS = 40  # 模板 3~42 行
_COVERAGE_COLUMNS = 8              # A~H：Number + 文件 + 覆盖率和命中数


def _resize_template_rows(
    sheet, first_row: int, template_rows: int, needed_rows: int,
    max_column: int,
) -> None:
    """按内容行数增删模板数据行：多则复制首行样式插入，少则删除多余空行。"""
    delta = needed_rows - template_rows
    if delta > 0:
        insert_at = first_row + template_rows
        template_merges = [
            (rng.min_col, rng.max_col) for rng in sheet.merged_cells.ranges
            if rng.min_row == first_row and rng.max_row == first_row
        ]
        sheet.insert_rows(insert_at, delta)
        for offset in range(delta):
            row_index = insert_at + offset
            _copy_row_style(sheet, first_row, row_index, max_column)
            for min_col, max_col in template_merges:
                sheet.merge_cells(
                    start_row=row_index, start_column=min_col,
                    end_row=row_index, end_column=max_col)
    elif delta < 0:
        delete_at = first_row + needed_rows
        # openpyxl 的 delete_rows 不会移动 / 删除合并区域，先清掉被删行的合并
        for rng in list(sheet.merged_cells.ranges):
            if rng.min_row >= delete_at:
                sheet.unmerge_cells(str(rng))
        sheet.delete_rows(delete_at, -delta)


def _fill_coverage_sheet(
    workbook, items: list[dict], cases_only: bool = False,
) -> None:
    sheet = workbook[_COVERAGE_SHEET_NAME]
    template_rows = max(
        sheet.max_row - _COVERAGE_FIRST_DATA_ROW + 1, 0)
    kept_rows = max(len(items), _MIN_TABLE_ROWS)
    _resize_template_rows(
        sheet, _COVERAGE_FIRST_DATA_ROW, template_rows,
        kept_rows, _COVERAGE_COLUMNS)
    if not items:
        for column in range(1, _COVERAGE_COLUMNS + 1):
            sheet.cell(_COVERAGE_FIRST_DATA_ROW, column).value = None
        return

    if cases_only:
        # 下载用例：覆盖率统计只填 Number（A 列序号）与文件名称（B 列），
        # 覆盖率列留空由测试人员填写
        for index, item in enumerate(items):
            row_index = _COVERAGE_FIRST_DATA_ROW + index
            for column in range(1, _COVERAGE_COLUMNS + 1):
                sheet.cell(row_index, column).value = None
            sheet.cell(row_index, 1, index + 1)
            sheet.cell(row_index, 2, item.get("unit", ""))
        return

    # 完整测试报告：填写覆盖率与命中数
    for index, item in enumerate(items):
        row_index = _COVERAGE_FIRST_DATA_ROW + index
        coverage = item.get("coverage") or {}
        lines = coverage.get("lines") or {}
        functions = coverage.get("functions") or {}
        branches = coverage.get("branches") or {}

        sheet.cell(row_index, 1, index + 1)
        sheet.cell(row_index, 2, item.get("unit", ""))
        sheet.cell(row_index, 3,
                   f"{lines.get('pct')}%" if lines.get("pct") is not None else "")
        sheet.cell(row_index, 4,
                   f"{lines.get('hit', 0)}/{lines.get('total', 0)}" if lines else "")
        sheet.cell(row_index, 5,
                   f"{functions.get('pct')}%" if functions.get("pct") is not None else "")
        sheet.cell(row_index, 6,
                   f"{functions.get('hit', 0)}/{functions.get('total', 0)}" if functions else "")
        sheet.cell(row_index, 7,
                   f"{branches.get('pct')}%" if branches.get("pct") is not None else "")
        sheet.cell(row_index, 8,
                   f"{branches.get('hit', 0)}/{branches.get('total', 0)}" if branches else "")


_SUMMARY_SHEET_NAME = "Summary results of software"
_VERIFICATION_SHEET_NAME = "Software Unit Verfication A"
_SUMMARY_FIRST_DATA_ROW = 4
_SUMMARY_LAST_COLUMN = 31         # A~AE
_SUMMARY_MAIN_LAST_COLUMN = 25    # A~Y：未填写的单元格统一补 "-"


def _unit_test_conclusion(totals: dict) -> str:
    """根据单元测试用例执行结果给出测试结论，与逐条用例的判定结论取值一致。"""
    cases = int(totals.get("cases") or 0)
    if cases <= 0:
        return "-"
    if int(totals.get("failed") or 0) > 0:
        return "Fail"
    if int(totals.get("not_run") or 0) > 0:
        return "Not Run"
    if int(totals.get("skipped") or 0) > 0:
        return "Skip"
    return "Pass"


def _comprehensive_conclusion(conclusions: list[str]) -> str:
    """综合评审 / 验证 / 测试结论：全部通过为 Pass，任一失败为 Fail，否则取未通过项。"""
    values = [value for value in conclusions if value and value != "-"]
    if not values:
        return "-"
    if any(value == "Fail" for value in values):
        return "Fail"
    if all(value == "Pass" for value in values):
        return "Pass"
    return next(value for value in values if value != "Pass")


def _fill_summary_sheet(
    workbook, items: list[dict], titles: Optional[list[str]] = None,
) -> None:
    """填写 Summary results of software，并同步 Software Unit Verfication A 的合计公式。"""
    sheet = workbook[_SUMMARY_SHEET_NAME]
    template_rows = max(
        sheet.max_row - _SUMMARY_FIRST_DATA_ROW + 1, 0)
    kept_rows = max(len(items), _MIN_TABLE_ROWS)
    _resize_template_rows(
        sheet, _SUMMARY_FIRST_DATA_ROW, template_rows,
        kept_rows, _SUMMARY_LAST_COLUMN)
    if kept_rows != template_rows:
        last_row = _SUMMARY_FIRST_DATA_ROW + kept_rows - 1
        verification = workbook[_VERIFICATION_SHEET_NAME]
        verification["B13"] = (
            f"=SUM('{_SUMMARY_SHEET_NAME}'!N{_SUMMARY_FIRST_DATA_ROW}:N{last_row})")
        verification["C13"] = (
            f"=SUM('{_SUMMARY_SHEET_NAME}'!O{_SUMMARY_FIRST_DATA_ROW}:O{last_row})")
        verification["D13"] = (
            f"=SUM('{_SUMMARY_SHEET_NAME}'!P{_SUMMARY_FIRST_DATA_ROW}:P{last_row})")

    titles = list(titles or [])
    for index, item in enumerate(items):
        row_index = _SUMMARY_FIRST_DATA_ROW + index
        coverage = item.get("coverage") or {}
        branches = coverage.get("branches") or {}
        totals = item.get("totals") or {}
        cases = int(totals.get("cases") or 0)
        passed = int(totals.get("passed") or 0)
        not_run = int(totals.get("not_run") or 0)
        executed = max(0, cases - not_run)
        functions = list(item.get("functions") or []) or _unique_functions(item)
        title = titles[index] if index < len(titles) else item.get("unit", "")
        review_conclusion = "Pass"
        verification_conclusion = "Pass"
        test_conclusion = _unit_test_conclusion(totals)

        sheet.cell(row_index, 3, title)
        sheet.cell(row_index, 4, item.get("source_file") or item.get("unit", ""))
        sheet.cell(row_index, 5, review_conclusion)
        sheet.cell(row_index, 7, ", ".join(functions) or "-")
        sheet.cell(row_index, 12, verification_conclusion)
        sheet.cell(row_index, 20, "No")   # T 列：是否与特定功能相关
        if branches.get("pct") is not None:
            sheet.cell(row_index, 13, float(branches["pct"]) / 100.0)
        sheet.cell(row_index, 14, cases)
        sheet.cell(row_index, 15, executed)
        sheet.cell(row_index, 16, passed)
        sheet.cell(row_index, 17, _ratio(executed, cases))
        sheet.cell(row_index, 18, _ratio(passed, cases))
        sheet.cell(row_index, 24, test_conclusion)
        sheet.cell(row_index, 25, _comprehensive_conclusion([
            review_conclusion, verification_conclusion, test_conclusion,
        ]))

    # 有用例数据的行：未填写的单元格统一填 "-"
    for row_index in range(
            _SUMMARY_FIRST_DATA_ROW, _SUMMARY_FIRST_DATA_ROW + len(items)):
        for column in range(2, _SUMMARY_MAIN_LAST_COLUMN + 1):
            cell = sheet.cell(row_index, column)
            if cell.value is None or cell.value == "":
                cell.value = "-"

    # 无内容的保留行不补 "-"，清空模板自带的占位符，保持整行为空
    for row_index in range(
            _SUMMARY_FIRST_DATA_ROW + len(items),
            _SUMMARY_FIRST_DATA_ROW + kept_rows):
        for column in range(2, _SUMMARY_MAIN_LAST_COLUMN + 1):
            sheet.cell(row_index, column).value = None


_VERIFICATION_UNIT_ROWS = (4, 5, 6, 7, 8)  # E4:E8：各测试项的单元数
_VERIFICATION_UNIT_COLUMN = 5              # E


def _unit_count(items: list[dict]) -> int:
    """按实际源文件统计单元数（同一源文件只计一次，空测试文件也计入）。"""
    names: set[str] = set()
    for item in items:
        name = str(item.get("source_file") or item.get("unit")
                   or item.get("test_file") or "").strip()
        if name:
            names.add(name)
    return len(names) or len(items)


def _fill_verification_sheet(workbook, items: list[dict]) -> None:
    """Software Unit Verfication A：测试结果统计表的 Number of units 按实际单元数填写。"""
    sheet = workbook[_VERIFICATION_SHEET_NAME]
    count = _unit_count(items)
    for row in _VERIFICATION_UNIT_ROWS:
        sheet.cell(row, _VERIFICATION_UNIT_COLUMN, count)


_CASES_ONLY_REMOVED_SHEETS = (
    _SUMMARY_SHEET_NAME,
    _VERIFICATION_SHEET_NAME,
)

_CHANGE_CONTROL_SHEET_NAME = "文件修改控制Document Change Control"
_TEMPLATE_VERSION_SHEET_NAME = "模板修改版本"


def _move_sheet_to_end(workbook, name: str) -> None:
    """把指定 sheet 移到工作簿最后，用例下载与完整报告都保持它在末尾。"""
    if name not in workbook.sheetnames:
        return
    index = workbook.sheetnames.index(name)
    last = len(workbook.sheetnames) - 1
    if index != last:
        workbook.move_sheet(workbook[name], offset=last - index)
_CHANGE_CONTROL_FIRST_ROW = 4  # 第一行版本记录（B~H 列）


def _report_revision_date(value) -> date:
    """把报告日期字符串解析为日期，无法解析时取今天。"""
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return date.today()


def _fill_change_control_sheet(workbook, report: dict) -> None:
    """文件修改控制：第一行填 V0.1、草稿/Draft、实际报告日期与测试人员。"""
    if _CHANGE_CONTROL_SHEET_NAME not in workbook.sheetnames:
        return
    sheet = workbook[_CHANGE_CONTROL_SHEET_NAME]
    row = _CHANGE_CONTROL_FIRST_ROW
    sheet.cell(row, 2, "V0.1")
    sheet.cell(row, 3, "草稿/Draft")
    sheet.cell(row, 4, _report_revision_date(report.get("test_date")))
    tester = str(report.get("tester") or "").strip()
    if tester:
        sheet.cell(row, 5, tester)


def _export_workbook(report: dict, cases_only: bool = False) -> io.BytesIO:
    """把报告数据填写到项目内的单元测试用例模板，而不是新建工作簿。

    ``cases_only`` 为 True 时只保留用例表格，去掉 Summary results of software
    与 Software Unit Verfication A 两个汇总 sheet。
    """
    from openpyxl import load_workbook

    if not os.path.isfile(_TEMPLATE_PATH):
        raise HTTPException(
            status_code=500,
            detail=f"单元测试报告模板不存在: {_TEMPLATE_PATH}",
        )

    items = list(report.get("files") or [])
    if not items:
        raise HTTPException(status_code=400, detail="没有可写入报告的测试文件")

    workbook = load_workbook(_TEMPLATE_PATH)
    module_template = workbook[_MODULE_SHEET_NAME]
    used_titles = {name for name in workbook.sheetnames if name != _MODULE_SHEET_NAME}
    titles = [
        _module_sheet_title(item, used_titles, index)
        for index, item in enumerate(items, 1)
    ]

    # 先基于未填写的模板复制全部 Module 表，再逐表填写；
    # 避免后续表复制到已删除空行的第一张表而丢失模板行样式。
    module_sheets = [workbook.copy_worksheet(module_template) for _ in items]
    workbook.remove(module_template)
    for sheet, item, title in zip(module_sheets, items, titles):
        _fill_module_sheet(sheet, item, title, cases_only=cases_only)

    _fill_cover_sheet(workbook, cases_only=cases_only)
    _fill_outline_sheet(workbook, items, titles)
    _fill_change_control_sheet(workbook, report)
    if cases_only:
        for name in _CASES_ONLY_REMOVED_SHEETS:
            if name in workbook.sheetnames:
                workbook.remove(workbook[name])
    else:
        _fill_summary_sheet(workbook, items, titles)
        _fill_verification_sheet(workbook, items)
    # 覆盖率统计只为有用例 / 有覆盖率数据的文件生成数据行
    _fill_coverage_sheet(
        workbook, [item for item in items if item.get("rows")],
        cases_only=cases_only)
    # 模板修改版本始终放在最后（用例下载与完整报告一致）
    _move_sheet_to_end(workbook, _TEMPLATE_VERSION_SHEET_NAME)

    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return buffer


_UNCOVERED_REPORT_FILENAME = "UNCOVERED_REPORT.md"
_UNCOVERED_SCOPE_TYPES = {"函数", "行", "分支", "条件"}


def _uncovered_valid_count(parsed: dict) -> int:
    """统计有效未覆盖条目数；100% 覆盖时 AI 写的占位行（范围类型 N/A）不计入。"""
    rows = parsed.get("rows") or []
    return sum(
        1 for row in rows
        if str(row.get("范围类型", "")).strip() in _UNCOVERED_SCOPE_TYPES
    )


def _markdown_cell(value) -> str:
    text = str(value if value is not None else "").strip()
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _demote_markdown_headings(text: str, levels: int = 2) -> str:
    """把各单元原始报告的一级标题降级，便于合并到同一份报告里。"""
    output: list[str] = []
    in_fence = False
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            output.append(line)
            continue
        if not in_fence:
            matched = re.match(r"^(#{1,6})(\s+.*)$", line)
            if matched:
                level = min(len(matched.group(1)) + levels, 6)
                line = "#" * level + matched.group(2)
        output.append(line)
    return "\n".join(output)


def _coverage_percent_text(coverage: Optional[dict], key: str) -> str:
    if not coverage:
        return "N/A"
    metric = coverage.get(key) or {}
    pct = metric.get("pct")
    if pct is None:
        return "N/A"
    try:
        return f"{float(pct):.1f}%"
    except (TypeError, ValueError):
        return "N/A"


def _build_uncovered_report(report: dict) -> str:
    """把报告目录下所有单元的 doc/UNCOVERED_REPORT.md 整合为一份 Markdown。"""
    items = list(report.get("files") or [])
    overview_rows: list[str] = []
    sections: list[str] = []
    generated = 0
    total_uncovered = 0

    for index, item in enumerate(items, 1):
        unit = item.get("source_file") or item.get("unit") or ""
        relative = item.get("relative_directory") or "."
        case_dir = item.get("directory") or ""
        uncovered_path = os.path.join(case_dir, "doc", _UNCOVERED_REPORT_FILENAME)
        parsed = _parse_uncovered_markdown(uncovered_path)
        exists = bool(parsed.get("exists"))
        count = _uncovered_valid_count(parsed) if exists else None
        if exists:
            generated += 1
            total_uncovered += count or 0
        coverage = item.get("coverage")
        overview_rows.append(
            "| {index} | {unit} | {directory} | {lines} | {functions} | {branches} | {count} | {status} |".format(
                index=index,
                unit=_markdown_cell(unit),
                directory=_markdown_cell(relative),
                lines=_coverage_percent_text(coverage, "lines"),
                functions=_coverage_percent_text(coverage, "functions"),
                branches=_coverage_percent_text(coverage, "branches"),
                count=count if exists else "-",
                status="已生成" if exists else "未生成",
            )
        )

        lines = [
            f"## {index}. {unit}",
            "",
            f"> 测试目录：{relative}",
            f"> 未覆盖报告：doc/{_UNCOVERED_REPORT_FILENAME}（"
            + (f"已生成，有效未覆盖条目 {count} 条" if exists else "未生成")
            + "）",
            "",
        ]
        if not exists:
            lines.append("未找到 `doc/UNCOVERED_REPORT.md`，该单元尚未生成未覆盖报告。")
        elif parsed.get("text"):
            lines.append(_demote_markdown_headings(parsed["text"].strip(), levels=2))
        else:
            lines.append("`doc/UNCOVERED_REPORT.md` 内容为空。")
        sections.append("\n".join(lines))

    header = [
        "# 未覆盖部分报告（全部单元）",
        "",
        "## 概要",
        "",
        f"- 测试目录: {report.get('directory') or '-'}",
        f"- 生成时间: {report.get('generated_at') or '-'}",
        f"- 单元数: {len(items)}",
        f"- 已生成未覆盖报告单元数: {generated}",
        f"- 未生成未覆盖报告单元数: {len(items) - generated}",
        f"- 未覆盖条目总数: {total_uncovered}",
        "",
        "## 单元概要",
        "",
        "| 序号 | 单元 | 测试目录 | 行覆盖率 | 函数覆盖率 | 分支覆盖率 | 未覆盖条目数 | 报告状态 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        *overview_rows,
        "",
    ]
    body = "\n\n".join(sections)
    return "\n".join(header) + body + "\n"


@router.post("/build")
def build_unit_test_report(payload: UnitReportRequest, request: Request):
    """按源文件解析单元测试用例表。"""
    return _build_report(payload, request)


@router.post("/export")
def export_unit_test_report(payload: UnitReportRequest, request: Request):
    """导出 Excel：汇总页 + 每个源文件一张用例表；cases_only 时去掉两个汇总 sheet。"""
    report = _build_report(payload, request)
    buffer = _export_workbook(report, cases_only=payload.cases_only)
    prefix = "单元测试用例" if payload.cases_only else "单元测试报告"
    filename = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    quoted = urllib.parse.quote(filename)
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"unit_test_report.xlsx\"; filename*=UTF-8''{quoted}"
        )
    }
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


@router.post("/export-uncovered")
def export_uncovered_report(payload: UnitReportRequest, request: Request):
    """下载未覆盖报告：整合测试目录下所有单元的 doc/UNCOVERED_REPORT.md。"""
    report = _build_report(payload, request)
    content = _build_uncovered_report(report)
    buffer = io.BytesIO(content.encode("utf-8"))
    filename = f"未覆盖报告_{datetime.now().strftime('%Y%m%d_%H%M')}.md"
    quoted = urllib.parse.quote(filename)
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"uncovered_report.md\"; filename*=UTF-8''{quoted}"
        )
    }
    return StreamingResponse(
        buffer,
        media_type="text/markdown; charset=utf-8",
        headers=headers,
    )


_ARTIFACT_TIME_FORMAT = "%Y%m%d_%H%M"
_ARTIFACT_CHUNK_BYTES = 1024 * 1024
_ARTIFACT_SPOOL_BYTES = 64 * 1024 * 1024
_ARTIFACT_CASE_DIR = "01_测试用例与测试报告"
_ARTIFACT_COVERAGE_DIR = "02_coverage_html"
_ARTIFACT_UNCOVERED_DIR = "03_未覆盖报告"
_ARTIFACT_CODE_DIR = "04_测试代码"
# 测试代码部分不打包运行产物与提示词：doc/（gtest 结果与覆盖率）、build/（编译产物）、AI_PROMPT.md
_ARTIFACT_CODE_SKIP_DIRS = {"doc", "build", "__pycache__"}
_ARTIFACT_CODE_SKIP_FILES = {"AI_PROMPT.md"}
_ARTIFACT_TOOLS_DIR = "tools"
# 内置工具链：测试目录根 tools/ 下的 gtest 与 lcov（与生成测试目录时复制的一致）
_ARTIFACT_TOOL_NAMES = ("gtest", "lcov")


def _artifact_unit_relative(item: dict) -> str:
    """coverage HTML 在压缩包内的单元子目录：优先相对测试目录，兜底单元名。"""
    relative = (item.get("relative_directory") or "").strip().strip("/")
    if relative and relative != ".":
        return relative
    return item.get("source_file") or item.get("unit") or "unit"


def _write_coverage_html(zf: zipfile.ZipFile, item: dict, prefix: str) -> None:
    """把单个单元 doc/coverage/html 下的全部文件写入压缩包（保留目录结构）。"""
    html_dir = os.path.join(item.get("directory") or "", "doc", "coverage", "html")
    if not os.path.isdir(html_dir):
        return
    html_real = os.path.realpath(html_dir)
    for current, dirs, names in os.walk(html_dir, topdown=True):
        dirs[:] = sorted(
            name for name in dirs
            if not os.path.islink(os.path.join(current, name))
        )
        rel_dir = os.path.relpath(current, html_dir).replace(os.sep, "/")
        arc_dir = prefix if rel_dir == "." else f"{prefix}/{rel_dir}"
        for name in sorted(names):
            full = os.path.join(current, name)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            try:
                if os.path.commonpath([html_real, os.path.realpath(full)]) != html_real:
                    continue
            except ValueError:
                continue
            zf.write(full, arcname=f"{arc_dir}/{name}")


def _write_test_code(zf: zipfile.ZipFile, item: dict, prefix: str) -> None:
    """把单个单元的测试代码写入压缩包：test_*.cpp、stubs/、mirror/、Makefile、run.sh 等。

    跳过 doc/、build/ 等运行产物目录与 AI_PROMPT.md，保留测试目录内的相对结构。
    """
    case_dir = item.get("directory") or ""
    if not os.path.isdir(case_dir):
        return
    case_real = os.path.realpath(case_dir)
    for current, dirs, names in os.walk(case_dir, topdown=True):
        rel_dir = os.path.relpath(current, case_dir).replace(os.sep, "/")
        if rel_dir == ".":
            dirs[:] = sorted(
                name for name in dirs
                if name not in _ARTIFACT_CODE_SKIP_DIRS
                and not os.path.islink(os.path.join(current, name))
            )
        else:
            dirs[:] = sorted(
                name for name in dirs
                if not os.path.islink(os.path.join(current, name))
            )
        arc_dir = prefix if rel_dir == "." else f"{prefix}/{rel_dir}"
        zf.writestr(arc_dir + "/", b"")
        for name in sorted(names):
            if rel_dir == "." and name in _ARTIFACT_CODE_SKIP_FILES:
                continue
            full = os.path.join(current, name)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            try:
                if os.path.commonpath([case_real, os.path.realpath(full)]) != case_real:
                    continue
            except ValueError:
                continue
            zf.write(full, arcname=f"{arc_dir}/{name}")


def _write_toolchain(zf: zipfile.ZipFile, prefix: str) -> None:
    """把内置工具链（gtest / lcov）写入压缩包，保证解压后 04_测试代码 可直接 bash run.sh。"""
    template_root = os.path.dirname(_TEMPLATE_PATH)
    for tool_name in _ARTIFACT_TOOL_NAMES:
        tool_src = os.path.join(template_root, tool_name)
        if not os.path.isdir(tool_src):
            continue
        tool_real = os.path.realpath(tool_src)
        zf.writestr(f"{prefix}/{tool_name}/", b"")
        for current, dirs, names in os.walk(tool_src, topdown=True):
            dirs[:] = sorted(
                name for name in dirs
                if not os.path.islink(os.path.join(current, name))
            )
            rel_dir = os.path.relpath(current, tool_src).replace(os.sep, "/")
            arc_dir = (
                f"{prefix}/{tool_name}" if rel_dir == "."
                else f"{prefix}/{tool_name}/{rel_dir}"
            )
            zf.writestr(arc_dir + "/", b"")
            for name in sorted(names):
                full = os.path.join(current, name)
                if os.path.islink(full) or not os.path.isfile(full):
                    continue
                try:
                    if os.path.commonpath([tool_real, os.path.realpath(full)]) != tool_real:
                        continue
                except ValueError:
                    continue
                zf.write(full, arcname=f"{arc_dir}/{name}")


def _write_artifact_archive(report: dict) -> io.BytesIO | tempfile.SpooledTemporaryFile:
    """生成产物压缩包：测试用例/测试报告文档、coverage HTML、未覆盖报告、测试代码（含 gtest / lcov 工具链）。"""
    stamp = datetime.now().strftime(_ARTIFACT_TIME_FORMAT)
    archive = tempfile.SpooledTemporaryFile(max_size=_ARTIFACT_SPOOL_BYTES)
    try:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            # 四个部分目录始终存在（即使某一类内容为空）
            for folder in (
                _ARTIFACT_CASE_DIR, _ARTIFACT_COVERAGE_DIR,
                _ARTIFACT_UNCOVERED_DIR, _ARTIFACT_CODE_DIR,
            ):
                zf.writestr(folder + "/", b"")

            # 1) 测试用例文档 + 测试报告文档
            cases_buffer = _export_workbook(report, cases_only=True)
            zf.writestr(
                f"{_ARTIFACT_CASE_DIR}/单元测试用例_{stamp}.xlsx",
                cases_buffer.getvalue(),
            )
            report_buffer = _export_workbook(report, cases_only=False)
            zf.writestr(
                f"{_ARTIFACT_CASE_DIR}/单元测试报告_{stamp}.xlsx",
                report_buffer.getvalue(),
            )

            # 2) 各单元 coverage HTML 覆盖率文件
            for item in report.get("files") or []:
                prefix = (
                    f"{_ARTIFACT_COVERAGE_DIR}/{_artifact_unit_relative(item)}"
                )
                _write_coverage_html(zf, item, prefix)

            # 3) 整合后的未覆盖说明文档
            zf.writestr(
                f"{_ARTIFACT_UNCOVERED_DIR}/未覆盖报告.md",
                _build_uncovered_report(report).encode("utf-8"),
            )

            # 4) 测试代码：测试源码、stubs/、mirror/、Makefile、run.sh
            for item in report.get("files") or []:
                prefix = (
                    f"{_ARTIFACT_CODE_DIR}/{_artifact_unit_relative(item)}"
                )
                _write_test_code(zf, item, prefix)
            # 工具链：04_测试代码/tools/{gtest,lcov}，与用例目录的 ../../.. 相对路径对应
            _write_toolchain(zf, f"{_ARTIFACT_CODE_DIR}/{_ARTIFACT_TOOLS_DIR}")
        archive.seek(0)
        return archive
    except Exception:
        archive.close()
        raise


@router.post("/export-artifacts")
def export_unit_test_artifacts(payload: UnitReportRequest, request: Request):
    """下载产物压缩包：测试用例/报告文档 + coverage HTML + 未覆盖报告 + 测试代码。"""
    report = _build_report(payload, request)
    archive = _write_artifact_archive(report)
    filename = f"单元测试产物_{datetime.now().strftime(_ARTIFACT_TIME_FORMAT)}.zip"
    quoted = urllib.parse.quote(filename)
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"unit_test_artifacts.zip\"; filename*=UTF-8''{quoted}"
        ),
        "Cache-Control": "no-store",
    }

    def _iter_archive():
        try:
            while True:
                chunk = archive.read(_ARTIFACT_CHUNK_BYTES)
                if not chunk:
                    break
                yield chunk
        finally:
            archive.close()

    return StreamingResponse(
        _iter_archive(), media_type="application/zip", headers=headers,
    )
