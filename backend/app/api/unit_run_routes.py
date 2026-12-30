"""
单元测试执行模块 API 路由。

提供：
- 扫描测试目录：识别 ``类别 / 器件 / 用例`` 三级 Module 分层与每个用例的产物概况
- 单个用例的执行 / 清除：分别调用用例目录内的 ``run.sh`` 与 ``Makefile`` 目标
- 解析 ``doc/`` 下 gtest XML、lcov 覆盖率、``UNCOVERED_REPORT.md`` 与日志产物
- 按目录 token 提供 lcov HTML 报告与产物文件访问
"""
import asyncio
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from typing import BinaryIO, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel

router = APIRouter(prefix="/unit-test")

_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 扫描时跳过的目录：工具链 / 构建产物 / 用例内部目录
_SKIP_DIRS = {"tools", "build", "doc", "mirror", "stubs", "__pycache__", "node_modules"}
# 扫描 / 产物深度与数量上限
_MAX_CASE_DEPTH = 3
_MAX_CASES = 500
_MAX_TEST_FILES = 200

# 脚本执行超时（build + gtest + coverage）
_RUN_TIMEOUT_SECONDS = 900
_CLEAR_TIMEOUT_SECONDS = 120
# 返回给前端的运行日志最多保留尾部字符数
_MAX_LOG_CHARS = 300_000
# 单个产物文件在线预览上限
_MAX_TEXT_BYTES = 5 * 1024 * 1024
_TEXT_SUFFIXES = {".log", ".txt", ".md", ".xml", ".info", ".json", ".csv"}

# 已扫描过（允许访问产物）的测试目录根：root <-> 随机 token
_token_root: dict[str, str] = {}
_root_token: dict[str, str] = {}
_registry_lock = threading.Lock()

# 正在执行的用例目录（避免同一用例被重复点击运行）
_running_cases: dict[str, float] = {}
_running_lock = threading.Lock()

_NUMBERED_RE = re.compile(r"^(\d+(?:\.\d+)*)_(.*)$")
_COVERAGE_LINE_RE = re.compile(
    r"^\s*(lines|functions|branches)\S*\s*:\s*([\d.]+)%\s*\((\d+)\s+of\s+(\d+)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# 路径与目录识别
# ---------------------------------------------------------------------------
def _iso(ts: Optional[float]) -> Optional[str]:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


def _resolve_existing_dir(raw: str, label: str = "测试目录") -> str:
    """解析用户输入的本机目录；不存在或不是文件夹时报 400。"""
    text = (raw or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail=f"请提供{label}路径")
    target = os.path.expanduser(text)
    if not os.path.isabs(target):
        target = os.path.join(_BACKEND_ROOT, target)
    target = os.path.abspath(target)
    if not os.path.exists(target):
        raise HTTPException(status_code=400, detail=f"{label}不存在: {target}")
    if not os.path.isdir(target):
        raise HTTPException(status_code=400, detail=f"{label}不是文件夹: {target}")
    return target


def _is_under(root: str, path: str) -> bool:
    try:
        root_real = os.path.realpath(root)
        path_real = os.path.realpath(path)
        return os.path.commonpath([root_real, path_real]) == root_real
    except ValueError:
        return False


def _register_root(root: str) -> str:
    """登记测试目录根，返回用于访问产物文件的随机 token。"""
    with _registry_lock:
        token = _root_token.get(root)
        if token:
            return token
        token = secrets.token_hex(12)
        _token_root[token] = root
        _root_token[root] = token
        return token


def _find_registered_root(path: str) -> Optional[str]:
    with _registry_lock:
        roots = list(_token_root.values())
    for root in roots:
        if _is_under(root, path):
            return root
    return None


def _relative_posix(root: str, path: str) -> str:
    return os.path.relpath(path, root).replace(os.sep, "/")


def _artifact_url(token: str, root: str, path: str) -> str:
    rel = _relative_posix(root, path)
    return f"/api/casegen/unit-test/files/{token}/" + urllib.parse.quote(rel, safe="/")


def _split_numbered_name(name: str) -> tuple[str, str]:
    """把 ``1.1.2_CNvMMax96717F`` 拆成编号与显示名。"""
    matched = _NUMBERED_RE.match(name or "")
    if matched:
        return matched.group(1), matched.group(2)
    return "", name or ""


def _iter_subdirs(path: str) -> list[os.DirEntry]:
    try:
        entries = sorted(os.scandir(path), key=lambda item: item.name)
    except OSError:
        return []
    return [
        entry
        for entry in entries
        if entry.is_dir(follow_symlinks=False)
        and not entry.name.startswith(".")
        and entry.name not in _SKIP_DIRS
    ]


def _normalize_scan_root(path: str) -> str:
    """允许直接传入用例内部的 doc/、build/ 等目录，自动回到所属用例目录。"""
    name = os.path.basename(path).lower()
    if name in {"doc", "build", "mirror", "stubs"}:
        parent = os.path.dirname(path)
        if os.path.isdir(parent) and _looks_like_case_dir(parent):
            return parent
    return path


def _looks_like_case_dir(path: str) -> bool:
    """用例目录特征：含 run.sh / Makefile / mirror / test_*.cpp 之一。"""
    try:
        entries = os.listdir(path)
    except OSError:
        return False
    names = set(entries)
    if "run.sh" in names or "Makefile" in names or "mirror" in names:
        return True
    return any(name.startswith("test_") and name.endswith(".cpp") for name in names)


def _count_lines(path: str, size: int) -> int:
    if size > 20 * 1024 * 1024:
        return -1
    try:
        with open(path, "rb") as handle:
            return handle.read().count(b"\n")
    except OSError:
        return -1


def _file_is_empty(path: str, size: int) -> bool:
    """测试用例文件是否还是空占位（0 字节或只有空白字符）。"""
    if size <= 0:
        return True
    if size > 1024 * 1024:
        return False
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            return not handle.read().strip()
    except OSError:
        return False


# ---------------------------------------------------------------------------
# doc/ 产物解析
# ---------------------------------------------------------------------------
def _parse_gtest_results(path: str) -> Optional[dict]:
    """解析 gtest XML 报告。"""
    try:
        root_node = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return None

    if root_node.tag == "testsuites":
        suite_nodes = root_node.findall("testsuite")
    elif root_node.tag == "testsuite":
        suite_nodes = [root_node]
    else:
        suite_nodes = root_node.findall(".//testsuite")

    totals = {"tests": 0, "passed": 0, "failed": 0, "skipped": 0,
              "errors": 0, "disabled": 0, "duration_ms": 0}
    suites: list[dict] = []
    for suite in suite_nodes:
        cases: list[dict] = []
        for case in suite.findall("testcase"):
            failure = case.find("failure")
            if failure is None:
                failure = case.find("error")
            skipped = case.find("skipped")
            if failure is not None:
                status = "failed"
            elif skipped is not None:
                status = "skipped"
            else:
                status = "passed"
            try:
                duration_ms = int(float(case.get("time", "0") or "0") * 1000)
            except ValueError:
                duration_ms = 0
            message = ""
            if failure is not None:
                message = (failure.get("message") or "").strip()
                if failure.text:
                    message = (message + "\n" + failure.text.strip()).strip()
                message = message[:8000]
            try:
                line = int(case.get("line", ""))
            except (TypeError, ValueError):
                line = None
            item = {
                "name": case.get("name", ""),
                "classname": case.get("classname") or suite.get("name", ""),
                "file": case.get("file", ""),
                "line": line,
                "status": status,
                "time_ms": duration_ms,
                "failure_type": failure.get("type", "") if failure is not None else "",
                "failure_message": message,
            }
            cases.append(item)
            totals["tests"] += 1
            totals[status] += 1
            totals["duration_ms"] += duration_ms
        suites.append({"name": suite.get("name", ""), "tests": len(cases), "cases": cases})

    return {
        "exists": True,
        "name": root_node.get("name", ""),
        "timestamp": root_node.get("timestamp", "") or None,
        "totals": totals,
        "suites": suites,
    }


def _coverage_metric(pct: Optional[float], hit: int, total: int) -> dict:
    return {"pct": pct, "hit": hit, "total": total}


def _parse_coverage_summary(path: str) -> Optional[dict]:
    """解析 ``coverage_summary.txt``（lcov --summary 输出）。"""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            text = handle.read()
    except OSError:
        return None

    metrics: dict[str, dict] = {
        "lines": _coverage_metric(None, 0, 0),
        "functions": _coverage_metric(None, 0, 0),
        "branches": _coverage_metric(None, 0, 0),
    }
    for raw_line in text.splitlines():
        matched = _COVERAGE_LINE_RE.match(raw_line)
        if not matched:
            continue
        key = matched.group(1).lower()
        try:
            pct = float(matched.group(2))
        except ValueError:
            continue
        hit = int(matched.group(3))
        total = int(matched.group(4))
        metrics[key] = _coverage_metric(pct, hit, total)

    return {"summary": metrics, "summary_text": text[:20000]}


def _parse_lcov_info(path: str) -> list[dict]:
    """解析 lcov ``coverage_uut.info``，得到按文件 / 函数的覆盖率明细。"""
    files: list[dict] = []
    current: Optional[dict] = None
    functions: dict[str, dict] = {}
    line_hit = 0
    line_total = 0
    branch_hit = 0
    branch_total = 0

    def flush():
        nonlocal line_hit, line_total, branch_hit, branch_total
        if current is None:
            return
        funcs = list(functions.values())
        func_hit = sum(1 for func in funcs if func["covered"])
        files.append({
            "source_file": os.path.basename(current["source"]),
            "source_path": current["source"],
            "lines": _coverage_metric(
                round(line_hit * 100.0 / line_total, 1) if line_total else None,
                line_hit, line_total),
            "functions": _coverage_metric(
                round(func_hit * 100.0 / len(funcs), 1) if funcs else None,
                func_hit, len(funcs)),
            "branches": _coverage_metric(
                round(branch_hit * 100.0 / branch_total, 1) if branch_total else None,
                branch_hit, branch_total),
            "function_details": funcs[:200],
        })

    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if line.startswith("SF:"):
                    flush()
                    current = {"source": line[3:]}
                    functions = {}
                    line_hit = line_total = branch_hit = branch_total = 0
                elif current is None:
                    continue
                elif line.startswith("FN:"):
                    parts = line[3:].split(",", 1)
                    if len(parts) == 2:
                        try:
                            line_no = int(parts[0])
                        except ValueError:
                            line_no = 0
                        name = parts[1]
                        functions[name] = {"name": name, "line": line_no,
                                           "calls": 0, "covered": False}
                elif line.startswith("FNDA:"):
                    parts = line[5:].split(",", 1)
                    if len(parts) == 2:
                        try:
                            calls = int(parts[0])
                        except ValueError:
                            calls = 0
                        name = parts[1]
                        entry = functions.setdefault(
                            name, {"name": name, "line": 0, "calls": 0, "covered": False})
                        entry["calls"] = calls
                        entry["covered"] = calls > 0
                elif line.startswith("DA:"):
                    parts = line[3:].split(",")
                    if len(parts) >= 2:
                        line_total += 1
                        try:
                            if int(parts[1]) > 0:
                                line_hit += 1
                        except ValueError:
                            pass
                elif line.startswith("BRDA:"):
                    parts = line[5:].split(",")
                    if len(parts) >= 4:
                        branch_total += 1
                        if parts[3] not in ("", "-", "0"):
                            try:
                                if int(parts[3]) > 0:
                                    branch_hit += 1
                            except ValueError:
                                branch_hit += 1
                elif line == "end_of_record":
                    flush()
                    current = None
                    functions = {}
                    line_hit = line_total = branch_hit = branch_total = 0
        flush()
    except OSError:
        return []

    return files


def _split_markdown_row(line: str) -> list[str]:
    """按未转义的 ``|`` 拆分 Markdown 表格行，并清理粗体 / 反引号标记。"""
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    cells: list[str] = []
    buffer = ""
    escaped = False
    for char in text:
        if escaped:
            buffer += char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            cells.append(buffer)
            buffer = ""
        else:
            buffer += char
    cells.append(buffer)
    result: list[str] = []
    for cell in cells:
        cleaned = cell.replace("**", "").replace("`", "").strip()
        result.append(re.sub(r"^\.{3}$", "…", cleaned))
    return result


def _parse_uncovered_markdown(path: str) -> dict:
    """解析 AI 生成的 ``UNCOVERED_REPORT.md`` 固定列表格。"""
    result = {
        "exists": False,
        "path": path,
        "columns": [],
        "rows": [],
        "count": 0,
        "text": "",
        "modified_at": None,
    }
    if not os.path.isfile(path):
        return result
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            text = handle.read()
    except OSError:
        return result

    result["exists"] = True
    result["modified_at"] = _iso(os.stat(path).st_mtime)
    result["text"] = text[:200000]

    lines = text.splitlines()
    header_index: Optional[int] = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("|") and "序号" in stripped:
            header_index = index
            break
    if header_index is None:
        return result

    columns = _split_markdown_row(lines[header_index])
    rows: list[dict] = []
    index = header_index + 1
    # 跳过分隔行（|---|）
    if index < len(lines) and re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", lines[index]):
        index += 1
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped.startswith("|"):
            break
        cells = _split_markdown_row(stripped)
        row = {}
        for col_index, column in enumerate(columns):
            row[column] = cells[col_index] if col_index < len(cells) else ""
        rows.append(row)
        index += 1
        if len(rows) >= _MAX_CASES:
            break

    result["columns"] = columns
    result["rows"] = rows
    result["count"] = len(rows)
    return result


def _artifact_kind(path: str) -> str:
    if os.path.isdir(path):
        return "html" if os.path.isfile(os.path.join(path, "html", "index.html")) else "directory"
    suffix = os.path.splitext(path)[1].lower()
    return {
        ".log": "log",
        ".xml": "xml",
        ".txt": "text",
        ".info": "coverage",
        ".md": "markdown",
        ".html": "html",
    }.get(suffix, "other")


# 集成测试不需要覆盖率 / 未覆盖报告，列出产物时跳过这些文件
_COVERAGE_ARTIFACT_NAMES = {
    "coverage_summary.txt",
    "coverage_raw.info",
    "coverage_uut.info",
    "coverage.log",
    "genhtml.log",
    "UNCOVERED_REPORT.md",
}


def _list_artifacts(
    doc_dir: str,
    root: str,
    token: str,
    include_coverage: bool = True,
) -> list[dict]:
    artifacts: list[dict] = []
    if not os.path.isdir(doc_dir):
        return artifacts
    try:
        entries = sorted(os.scandir(doc_dir), key=lambda item: item.name)
    except OSError:
        return artifacts

    for entry in entries:
        if entry.is_dir(follow_symlinks=False):
            if not include_coverage and entry.name == "coverage":
                continue
            coverage_index = os.path.join(entry.path, "html", "index.html")
            if entry.name == "coverage" and os.path.isfile(coverage_index):
                artifacts.append({
                    "name": "coverage/html/index.html",
                    "relative_path": _relative_posix(root, coverage_index),
                    "size": os.path.getsize(coverage_index),
                    "modified_at": _iso(os.stat(coverage_index).st_mtime),
                    "kind": "html",
                    "url": _artifact_url(token, root, coverage_index),
                })
            continue
        if not include_coverage and entry.name in _COVERAGE_ARTIFACT_NAMES:
            continue
        try:
            stat = entry.stat()
        except OSError:
            continue
        kind = _artifact_kind(entry.path)
        artifacts.append({
            "name": entry.name,
            "relative_path": _relative_posix(root, entry.path),
            "size": stat.st_size,
            "modified_at": _iso(stat.st_mtime),
            "kind": kind,
            "url": _artifact_url(token, root, entry.path),
        })
    return artifacts


def _doc_summary(doc_dir: str, include_coverage: bool = True) -> dict:
    """用例列表用的产物摘要：测试数量，可选覆盖率百分比与未覆盖条数。"""
    summary = {
        "has_report": False,
        "generated_at": None,
        "tests": 0,
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "lines_pct": None,
        "functions_pct": None,
        "branches_pct": None,
        "uncovered_count": 0,
        "html_report_exists": False,
    }
    if not os.path.isdir(doc_dir):
        return summary

    mtimes: list[float] = []
    results = _parse_gtest_results(os.path.join(doc_dir, "test_results.xml"))
    if results:
        totals = results["totals"]
        summary.update({
            "tests": totals["tests"],
            "passed": totals["passed"],
            "failed": totals["failed"],
            "skipped": totals["skipped"],
        })
        xml_path = os.path.join(doc_dir, "test_results.xml")
        mtimes.append(os.stat(xml_path).st_mtime)

    if include_coverage:
        coverage = _parse_coverage_summary(os.path.join(doc_dir, "coverage_summary.txt"))
        if coverage:
            for key in ("lines", "functions", "branches"):
                summary[f"{key}_pct"] = coverage["summary"][key]["pct"]
            summary_path = os.path.join(doc_dir, "coverage_summary.txt")
            mtimes.append(os.stat(summary_path).st_mtime)

        uncovered = _parse_uncovered_markdown(os.path.join(doc_dir, "UNCOVERED_REPORT.md"))
        if uncovered["exists"]:
            summary["uncovered_count"] = uncovered["count"]
            if uncovered["modified_at"]:
                mtimes.append(os.stat(os.path.join(doc_dir, "UNCOVERED_REPORT.md")).st_mtime)

        summary["html_report_exists"] = os.path.isfile(
            os.path.join(doc_dir, "coverage", "html", "index.html"))
    summary["has_report"] = bool(mtimes or summary["html_report_exists"])
    if mtimes:
        summary["generated_at"] = _iso(max(mtimes))
    return summary


# ---------------------------------------------------------------------------
# 测试目录扫描
# ---------------------------------------------------------------------------
def _build_case_info(
    case_path: str,
    category_name: str,
    category_number: str,
    device_name: str,
    device_number: str,
    root: str,
    token: str,
    include_coverage: bool = True,
) -> dict:
    name = os.path.basename(case_path)
    number, label = _split_numbered_name(name)
    mirror_dir = os.path.join(case_path, "mirror")
    doc_dir = os.path.join(case_path, "doc")
    script = os.path.join(case_path, "run.sh")
    makefile = os.path.join(case_path, "Makefile")

    source_files: list[str] = []
    if os.path.isdir(mirror_dir):
        try:
            source_files = sorted(
                item.name for item in os.scandir(mirror_dir)
                if item.is_file(follow_symlinks=False)
            )
        except OSError:
            source_files = []

    test_files: list[dict] = []
    try:
        for entry in sorted(os.scandir(case_path), key=lambda item: item.name):
            if not entry.is_file(follow_symlinks=False):
                continue
            if not (entry.name.startswith("test_") and entry.name.endswith(".cpp")):
                continue
            try:
                stat = entry.stat()
            except OSError:
                continue
            test_files.append({
                "name": entry.name,
                "size": stat.st_size,
                "lines": _count_lines(entry.path, stat.st_size),
                "is_empty": _file_is_empty(entry.path, stat.st_size),
                "modified_at": _iso(stat.st_mtime),
            })
            if len(test_files) >= _MAX_TEST_FILES:
                break
    except OSError:
        pass

    summary = _doc_summary(doc_dir, include_coverage=include_coverage)
    last_modified = summary["generated_at"]
    if not last_modified:
        try:
            stat = os.stat(case_path)
            last_modified = _iso(stat.st_mtime)
        except OSError:
            last_modified = None

    return {
        "name": name,
        "label": label,
        "number": number,
        "category": category_name,
        "category_number": category_number,
        "device": device_name,
        "device_number": device_number,
        "directory": case_path,
        "relative_directory": _relative_posix(root, case_path),
        "has_script": os.path.isfile(script),
        "script": script if os.path.isfile(script) else None,
        "has_makefile": os.path.isfile(makefile),
        "doc_directory": doc_dir,
        "doc_exists": os.path.isdir(doc_dir),
        "source_files": source_files,
        "test_files": test_files,
        "summary": summary,
        "last_modified": last_modified,
    }


def _collect_cases(
    parent: str,
    category_name: str,
    category_number: str,
    device_name: str,
    device_number: str,
    root: str,
    token: str,
    depth: int = 0,
    include_coverage: bool = True,
) -> list[dict]:
    cases: list[dict] = []
    for entry in _iter_subdirs(parent):
        if _looks_like_case_dir(entry.path):
            cases.append(_build_case_info(
                entry.path, category_name, category_number,
                device_name, device_number, root, token,
                include_coverage=include_coverage))
        elif depth < _MAX_CASE_DEPTH:
            cases.extend(_collect_cases(
                entry.path, category_name, category_number,
                device_name, device_number, root, token, depth + 1,
                include_coverage=include_coverage))
        if len(cases) >= _MAX_CASES:
            break
    return cases


def _scan_test_root(
    root: str,
    kind_label: str = "单元",
    include_coverage: bool = True,
) -> dict:
    """扫描测试目录根，返回三级 Module 分层与每个用例的产物摘要。

    ``kind_label`` 用于错误提示中的「单元测试 / 集成测试」区分。
    """
    token = _register_root(root)
    cases_total = 0

    categories: list[dict] = []
    if _looks_like_case_dir(root):
        # 用户直接传入了单个用例目录：按父级目录推断器件 / 类别
        parent_name = os.path.basename(os.path.dirname(root))
        grand_name = os.path.basename(os.path.dirname(os.path.dirname(root)))
        category_number, category_label = _split_numbered_name(grand_name)
        device_number, device_label = _split_numbered_name(parent_name)
        info = _build_case_info(root, grand_name, category_number,
                                parent_name, device_number, root, token,
                                include_coverage=include_coverage)
        categories = [{
            "name": grand_name,
            "number": category_number,
            "label": category_label,
            "devices": [{
                "name": parent_name,
                "number": device_number,
                "label": device_label,
                "cases": [info],
            }],
        }]
        cases_total = 1
    else:
        for category_entry in _iter_subdirs(root):
            cat_number, cat_label = _split_numbered_name(category_entry.name)
            devices: list[dict] = []
            for device_entry in _iter_subdirs(category_entry.path):
                dev_number, dev_label = _split_numbered_name(device_entry.name)
                cases = _collect_cases(
                    device_entry.path, category_entry.name, cat_number,
                    device_entry.name, dev_number, root, token)
                if cases:
                    devices.append({
                        "name": device_entry.name,
                        "number": dev_number,
                        "label": dev_label,
                        "cases": cases,
                    })
                cases_total += len(cases)
                if cases_total >= _MAX_CASES:
                    break
            if devices:
                categories.append({
                    "name": category_entry.name,
                    "number": cat_number,
                    "label": cat_label,
                    "devices": devices,
                })
            if cases_total >= _MAX_CASES:
                break

    if cases_total == 0:
        raise HTTPException(
            status_code=400,
            detail=(
                f"未在测试目录中识别到{kind_label}测试用例："
                "用例目录应包含 run.sh / Makefile / mirror"
            ),
        )

    totals = {
        "case_count": cases_total,
        "script_count": 0,
        "report_count": 0,
        "tests": 0,
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "uncovered": 0,
    }
    for category in categories:
        for device in category["devices"]:
            for case in device["cases"]:
                totals["script_count"] += 1 if case["has_script"] else 0
                summary = case["summary"]
                totals["report_count"] += 1 if summary["has_report"] else 0
                totals["tests"] += summary["tests"]
                totals["passed"] += summary["passed"]
                totals["failed"] += summary["failed"]
                totals["skipped"] += summary["skipped"]
                totals["uncovered"] += summary["uncovered_count"]

    return {
        "directory": root,
        "root_token": token,
        "categories": categories,
        "totals": totals,
        "scanned_at": _iso(time.time()),
    }


def _parse_case_report(
    case_path: str,
    root: str,
    token: str,
    include_coverage: bool = True,
) -> dict:
    """解析用例目录 doc/ 下的全部报告产物；集成测试可关闭覆盖率 / 未覆盖报告解析。"""
    doc_dir = os.path.join(case_path, "doc")
    uncovered_empty = {
        "exists": False,
        "path": os.path.join(doc_dir, "UNCOVERED_REPORT.md"),
        "columns": [],
        "rows": [],
        "count": 0,
        "text": "",
        "modified_at": None,
    }
    report = {
        "case_directory": case_path,
        "generated_at": None,
        "test_results": None,
        "coverage": None,
        "uncovered_report": (
            _parse_uncovered_markdown(os.path.join(doc_dir, "UNCOVERED_REPORT.md"))
            if include_coverage else uncovered_empty
        ),
        "artifacts": [],
        "html_report": {
            "exists": False,
            "relative_path": _relative_posix(
                root, os.path.join(doc_dir, "coverage", "html", "index.html")),
            "url": None,
        },
    }

    mtimes: list[float] = []
    results_path = os.path.join(doc_dir, "test_results.xml")
    if os.path.isfile(results_path):
        report["test_results"] = _parse_gtest_results(results_path)
        mtimes.append(os.stat(results_path).st_mtime)

    if include_coverage:
        summary_path = os.path.join(doc_dir, "coverage_summary.txt")
        info_path = os.path.join(doc_dir, "coverage_uut.info")
        coverage_summary = None
        if os.path.isfile(summary_path):
            coverage_summary = _parse_coverage_summary(summary_path)
            mtimes.append(os.stat(summary_path).st_mtime)
        if coverage_summary or os.path.isfile(info_path):
            files = _parse_lcov_info(info_path) if os.path.isfile(info_path) else []
            if files:
                mtimes.append(os.stat(info_path).st_mtime)
            report["coverage"] = {
                "summary": (coverage_summary or {}).get("summary"),
                "summary_text": (coverage_summary or {}).get("summary_text", ""),
                "files": files,
            }

        uncovered_path = os.path.join(doc_dir, "UNCOVERED_REPORT.md")
        if os.path.isfile(uncovered_path):
            mtimes.append(os.stat(uncovered_path).st_mtime)

        html_index = os.path.join(doc_dir, "coverage", "html", "index.html")
        if os.path.isfile(html_index):
            report["html_report"] = {
                "exists": True,
                "relative_path": _relative_posix(root, html_index),
                "url": _artifact_url(token, root, html_index),
            }

    report["artifacts"] = _list_artifacts(
        doc_dir, root, token, include_coverage=include_coverage)
    report["generated_at"] = _iso(max(mtimes)) if mtimes else None
    return report


# ---------------------------------------------------------------------------
# 脚本执行
# ---------------------------------------------------------------------------
def _project_test_root(project_id: str, key: str, label: str) -> str:
    """读取统一项目绑定的测试目录（P2）；项目不存在 404，未绑定/目录不存在 400。"""
    from app.core import creator_store, project_schema

    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"项目不存在: {project_id}")
    binding = project_schema.normalize_binding(project.get(key))
    root = binding["test_root"]
    if not binding["enabled"] or not root:
        raise HTTPException(status_code=400, detail=f"项目未绑定{label}测试目录")
    if not os.path.isdir(root):
        raise HTTPException(status_code=400, detail=f"项目绑定的{label}测试目录不存在: {root}")
    return _normalize_scan_root(_resolve_existing_dir(root, f"{label}测试目录"))


def _assert_case_in_project(project_id: str, key: str, label: str, case_directory: str) -> str:
    """校验用例目录位于项目绑定的测试目录内，返回规范化后的用例目录。"""
    root = _project_test_root(project_id, key, label)
    case_path = _resolve_existing_dir(case_directory, "用例目录")
    if not _is_under(root, case_path):
        raise HTTPException(
            status_code=400,
            detail=f"用例目录不在项目绑定的{label}测试目录内",
        )
    return case_path


def _resolve_case_directory(raw: str, kind_label: str = "单元") -> tuple[str, str]:
    """解析用例目录，并校验其位于已扫描登记的测试目录根下。

    ``kind_label`` 只用于错误提示，便于区分单元测试 / 集成测试。
    """
    case_path = _resolve_existing_dir(raw, "用例目录")
    root = _find_registered_root(case_path)
    if root is None:
        raise HTTPException(
            status_code=400,
            detail="请先扫描测试目录，再操作其中的用例",
        )
    if not _looks_like_case_dir(case_path):
        raise HTTPException(
            status_code=400,
            detail=f"该目录不是{kind_label}测试用例目录: {case_path}",
        )
    return root, case_path


def _truncate_log(text: str) -> str:
    if len(text) <= _MAX_LOG_CHARS:
        return text
    return "...（日志过长，仅保留末尾部分）...\n" + text[-_MAX_LOG_CHARS:]


def _run_case_script(case_path: str, extra_includes: str, extra_defines: str) -> dict:
    script = os.path.join(case_path, "run.sh")
    env = os.environ.copy()
    if extra_includes.strip():
        env["EXTRA_INCLUDES"] = extra_includes.strip()
    if extra_defines.strip():
        env["EXTRA_DEFINES"] = extra_defines.strip()

    started = time.time()
    timed_out = False
    try:
        process = subprocess.Popen(
            ["bash", script],
            cwd=case_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )
        try:
            output, _ = process.communicate(timeout=_RUN_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            timed_out = True
            process.kill()
            output, _ = process.communicate()
            output = (output or "") + f"\n执行超时（>{_RUN_TIMEOUT_SECONDS}s），已终止"
        exit_code = process.returncode if process.returncode is not None else -1
    except OSError as exc:
        return {
            "success": False,
            "exit_code": -1,
            "timed_out": False,
            "duration_ms": int((time.time() - started) * 1000),
            "log": f"启动脚本失败: {exc}",
            "script": script,
        }

    return {
        "success": exit_code == 0 and not timed_out,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_ms": int((time.time() - started) * 1000),
        "log": _truncate_log(output or ""),
        "script": script,
    }


def _clear_case_artifacts(case_path: str) -> dict:
    """清除用例产物：调用 Makefile 的 clean / clean-doc，再兜底删除残留目录。"""
    started = time.time()
    existed = {
        name: os.path.isdir(os.path.join(case_path, name))
        for name in ("build", "doc")
    }
    log_parts: list[str] = []
    success = True

    make = shutil.which("make")
    makefile = os.path.join(case_path, "Makefile")
    if make and os.path.isfile(makefile):
        for target in ("clean", "clean-doc"):
            try:
                completed = subprocess.run(
                    [make, target],
                    cwd=case_path,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=_CLEAR_TIMEOUT_SECONDS,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                success = False
                log_parts.append(f"$ make {target}\n执行失败: {exc}")
                continue
            log_parts.append(
                f"$ make {target}\n{(completed.stdout or '').strip()}"
                f"\n(exit {completed.returncode})"
            )
            if completed.returncode != 0:
                success = False
    else:
        success = False
        log_parts.append("未找到 Makefile 或 make 命令，改为直接删除 build/ 与 doc/")

    # 兜底：make clean 会重建 build/obj，clean-doc 只删 doc/，这里确保产物全部清空
    for name, did_exist in existed.items():
        target = os.path.join(case_path, name)
        if not did_exist:
            continue
        try:
            shutil.rmtree(target, ignore_errors=True)
        except OSError as exc:
            success = False
            log_parts.append(f"删除 {name}/ 失败: {exc}")

    removed = [name for name, did_exist in existed.items()
               if did_exist and not os.path.exists(os.path.join(case_path, name))]
    return {
        "success": success,
        "exit_code": 0 if success else 1,
        "timed_out": False,
        "duration_ms": int((time.time() - started) * 1000),
        "log": _truncate_log("\n".join(log_parts)),
        "removed": removed,
    }


# ---------------------------------------------------------------------------
# 测试套件压缩包
# ---------------------------------------------------------------------------
_ARCHIVE_CHUNK_BYTES = 1024 * 1024
_ARCHIVE_SPOOL_BYTES = 64 * 1024 * 1024  # 超过 64MB 自动落临时文件，避免整包占内存


def _archive_root_name(root: str) -> str:
    """压缩包内顶层目录名 / zip 文件名：取目录名，兜底 unit_test。"""
    name = os.path.basename(root.rstrip(os.sep))
    return name if name and name not in {".", ".."} else "unit_test"


def _write_directory_archive(root: str, arc_root: str) -> BinaryIO:
    """把 root 下全部文件（含空目录）打成 zip，写入临时文件并回到开头。

    - zip 内路径带顶层目录名：``<arc_root>/...``，保留相对目录结构
    - 跳过符号链接和非普通文件，避免打包越界或循环
    - 大包落临时文件（SpooledTemporaryFile 超阈值自动转磁盘），返回的句柄由调用方关闭
    """
    archive: BinaryIO = tempfile.SpooledTemporaryFile(max_size=_ARCHIVE_SPOOL_BYTES)
    try:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            for current, dirs, names in os.walk(root, topdown=True):
                dirs[:] = sorted(
                    name for name in dirs
                    if not os.path.islink(os.path.join(current, name))
                )
                rel_dir = os.path.relpath(current, root).replace(os.sep, "/")
                prefix = arc_root if rel_dir == "." else f"{arc_root}/{rel_dir}"
                # 写入目录项，保留空目录（如 stubs/、doc/）
                zf.writestr(prefix + "/", b"")
                for name in sorted(names):
                    full = os.path.join(current, name)
                    if os.path.islink(full) or not os.path.isfile(full):
                        continue
                    zf.write(full, arcname=f"{prefix}/{name}")
        archive.seek(0)
        return archive
    except Exception:
        archive.close()
        raise


# ---------------------------------------------------------------------------
# 请求模型与路由
# ---------------------------------------------------------------------------
class ScanUnitTestTreeRequest(BaseModel):
    directory: str = ""
    project_id: str = ""


class ArchiveUnitTestRequest(BaseModel):
    """把整个测试套件目录打包为 zip 下载。"""
    directory: str = ""


class RunUnitTestCaseRequest(BaseModel):
    case_directory: str
    extra_includes: str = ""
    extra_defines: str = ""
    project_id: str = ""


class ClearUnitTestCaseRequest(BaseModel):
    case_directory: str
    project_id: str = ""


class UnitArtifactTextRequest(BaseModel):
    case_directory: str
    name: str
    project_id: str = ""


@router.post("/scan")
async def scan_unit_test_tree(req: ScanUnitTestTreeRequest):
    """扫描测试目录，识别 Module 分层与用例。带 project_id 时使用项目绑定目录。"""
    if req.project_id:
        root = _project_test_root(req.project_id, "unit", "单元")
    else:
        root = _normalize_scan_root(_resolve_existing_dir(req.directory))
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _scan_test_root, root)


@router.post("/run")
async def run_unit_test_case(req: RunUnitTestCaseRequest):
    """执行用例目录内的 run.sh（build + gtest + coverage），并返回解析后的报告。"""
    if req.project_id:
        _assert_case_in_project(req.project_id, "unit", "单元", req.case_directory)
    root, case_path = _resolve_case_directory(req.case_directory)
    if not os.path.isfile(os.path.join(case_path, "run.sh")):
        raise HTTPException(
            status_code=400,
            detail="该用例目录缺少 run.sh，无法运行",
        )

    with _running_lock:
        if case_path in _running_cases:
            raise HTTPException(status_code=409, detail="该用例正在运行，请等待本次执行结束")
        _running_cases[case_path] = time.time()

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None, _run_case_script, case_path,
            req.extra_includes, req.extra_defines,
        )
    finally:
        with _running_lock:
            _running_cases.pop(case_path, None)

    token = _register_root(root)
    result["report"] = await loop.run_in_executor(
        None, _parse_case_report, case_path, root, token)
    return result


@router.post("/clear")
async def clear_unit_test_case(req: ClearUnitTestCaseRequest):
    """清除用例的构建产物与报告产物（build/ 与 doc/）。"""
    if req.project_id:
        _assert_case_in_project(req.project_id, "unit", "单元", req.case_directory)
    root, case_path = _resolve_case_directory(req.case_directory)
    with _running_lock:
        if case_path in _running_cases:
            raise HTTPException(status_code=409, detail="该用例正在运行，无法清除产物")
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, _clear_case_artifacts, case_path)
    token = _register_root(root)
    result["report"] = await loop.run_in_executor(
        None, _parse_case_report, case_path, root, token)
    return result


@router.get("/report")
async def get_unit_test_case_report(case_directory: str, project_id: str = ""):
    """解析指定用例目录 doc/ 下的 gtest XML、覆盖率与未覆盖报告。"""
    if project_id:
        _assert_case_in_project(project_id, "unit", "单元", case_directory)
    root, case_path = _resolve_case_directory(case_directory)
    token = _register_root(root)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None, _parse_case_report, case_path, root, token)


def _read_artifact_text(case_path: str, name: str) -> str:
    """读取 doc/ 下单个产物文件内容（用于日志 / XML / Markdown 在线预览）。"""
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise HTTPException(status_code=400, detail="产物文件名不合法")
    if os.path.splitext(name)[1].lower() not in _TEXT_SUFFIXES:
        raise HTTPException(status_code=400, detail="该产物类型不支持在线预览")

    target = os.path.join(case_path, "doc", name)
    if not os.path.isfile(target):
        raise HTTPException(status_code=404, detail="产物文件不存在")
    try:
        size = os.path.getsize(target)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"读取产物失败: {exc}") from exc
    if size > _MAX_TEXT_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"产物文件过大（{size / 1024 / 1024:.1f} MB），请直接打开文件查看",
        )
    try:
        with open(target, "r", encoding="utf-8", errors="ignore") as handle:
            return handle.read()
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"读取产物失败: {exc}") from exc


@router.post("/artifact-text")
async def get_unit_test_artifact_text(req: UnitArtifactTextRequest):
    """读取 doc/ 下单个产物文件内容（用于日志 / XML / Markdown 在线预览）。"""
    if req.project_id:
        _assert_case_in_project(req.project_id, "unit", "单元", req.case_directory)
    _root, case_path = _resolve_case_directory(req.case_directory)
    return PlainTextResponse(
        _read_artifact_text(case_path, req.name),
        media_type="text/plain; charset=utf-8",
    )


@router.get("/files/{token}/{file_path:path}")
async def serve_unit_test_file(token: str, file_path: str):
    """按测试目录 token 提供产物文件（lcov HTML 报告及其静态资源）。"""
    with _registry_lock:
        root = _token_root.get(token)
    if not root:
        raise HTTPException(status_code=404, detail="测试目录未登记，请先扫描测试目录")

    root_real = os.path.realpath(root)
    target = os.path.realpath(os.path.join(root_real, file_path))
    try:
        if os.path.commonpath([root_real, target]) != root_real:
            raise HTTPException(status_code=404, detail="文件不在测试目录内")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="文件不在测试目录内") from exc
    if not os.path.isfile(target):
        raise HTTPException(status_code=404, detail="文件不存在")

    media_type = mimetypes.guess_type(target)[0] or "application/octet-stream"
    return FileResponse(target, media_type=media_type)


@router.post("/archive")
async def archive_unit_test_directory(req: ArchiveUnitTestRequest):
    """把传入路径下的整个测试套件目录打成 zip 返回。

    传入测试目录根或用例目录均可（用例内部 doc/ build/ mirror/ stubs/ 会自动回到用例目录）；
    zip 内保留相对目录结构并带顶层目录名，跳过符号链接。
    """
    root = _normalize_scan_root(_resolve_existing_dir(req.directory, "测试套件目录"))
    arc_root = _archive_root_name(root)
    loop = asyncio.get_running_loop()
    archive = await loop.run_in_executor(None, _write_directory_archive, root, arc_root)
    zip_name = f"{arc_root}.zip"
    quoted = urllib.parse.quote(zip_name)
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"unit_test_suite.zip\"; filename*=UTF-8''{quoted}"
        ),
        "Cache-Control": "no-store",
    }

    def _iter_archive():
        try:
            while True:
                chunk = archive.read(_ARCHIVE_CHUNK_BYTES)
                if not chunk:
                    break
                yield chunk
        finally:
            archive.close()

    return StreamingResponse(
        _iter_archive(), media_type="application/zip", headers=headers
    )
