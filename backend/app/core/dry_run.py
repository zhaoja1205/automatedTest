"""Phase 5：dry-run 与契约自检。

板子不在线时也能验证整条链路：profile 加载 → 硬件匹配 → 判据解析 →
模拟输出 → 判定 → 状态映射 → 回写。做法是造一个假 SSH，按用例的
``expected_result`` 生成"应该能过"的板端输出，再走真实的解析与判定路径。

关键约束：**不改执行器**。dry-run 只是把执行器依赖的输入换成假的，
凡是执行器里会走的分支（Unresolved / HwMismatch / Pass / Review）都要照样走到。
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

# 契约检查里的统计口径
STATE_AUTO = "auto"          # 能自动判定
STATE_UNRESOLVED = "unresolved"  # 用例内容未完成，执行器不会下发
STATE_HW_MISMATCH = "hw_mismatch"  # 用例与当前板卡不匹配，结论不算数
STATE_PRECHECK_FAILED = "precheck_failed"  # 有阻断项（命令无法生成/占位符未解析）

# 判定结果 → 这份报告里的归类
_STATUS_BUCKET = {
    "Pass": STATE_AUTO,
    "Fail": STATE_AUTO,
    "Review": STATE_AUTO,
    "NA": STATE_AUTO,
    "Unresolved": STATE_UNRESOLVED,
    "HwMismatch": STATE_HW_MISMATCH,
}

# 关键字抽取：只从预期结果里拿"要出现的东西"。宁可少抽，也不要造出
# 一个执行器认不出的关键字导致假 Fail。
_QUOTED_RE = re.compile(r"[「『\"'`]([^「」『』\"'`\n]{2,60})[」』\"'`]")
_ENGLISH_TOKEN_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_.\-/]{2,60})\b")
_FAIL_SENTENCE_RE = re.compile(r"(失败|错误|异常|不出现|无法|不存在|超时|fail|error|timeout)", re.I)


def extract_expected_keywords(expected_text: str) -> list[str]:
    """从预期结果里抽出模拟输出要包含的关键字。

    优先取引号内的短语，再取英文技术标识符。预期结果是"失败/错误"这类
    反向描述时返回空列表——那种用例本来就该匹配到错误输出，模拟成"过"
    反而没有诊断价值，交给执行器按原逻辑判。
    """
    text = expected_text or ""
    if not text.strip():
        return []
    if _FAIL_SENTENCE_RE.search(text):
        return []

    keywords: list[str] = []
    for match in _QUOTED_RE.findall(text):
        token = match.strip()
        if token and token not in keywords:
            keywords.append(token)
    for match in _ENGLISH_TOKEN_RE.findall(text):
        token = match.strip()
        # 过滤掉纯说明性英文单词
        if token.lower() in {"the", "and", "with", "without", "should", "must", "log"}:
            continue
        if token not in keywords:
            keywords.append(token)
    return keywords[:8]


def synthesize_output(case: dict, keywords: Optional[Iterable[str]] = None) -> str:
    """按预期结果造一段"能过"的模拟输出。

    形式模仿板端日志：一行命令回显 + 每个关键字一行。不追求逼真，
    只要求执行器的解析器能从中取到它关心的东西。
    """
    tokens = list(keywords) if keywords is not None else extract_expected_keywords(
        (case or {}).get("expected_result", ""))
    lines = ["dry-run: synthesized board output"]
    for token in tokens:
        lines.append(f"[INFO] {token}")
    if not tokens:
        lines.append("[INFO] dry-run placeholder — 预期结果里没有可抽取的关键字")
    lines.append("dry-run: exit code 0")
    return "\n".join(lines)


# ---------- 执行前可执行性预检 ----------

# 模板占位符：{name}、${name}、<name>。中文/标识符都算，排除比较符号与重定向。
_PLACEHOLDER_RES = (
    re.compile(r"\$\{([A-Za-z_][\w.\-]*)\}"),
    re.compile(r"(?<!\$)\{\{?([A-Za-z_][\w.\-]*)\}?\}"),
    re.compile(r"<([A-Za-z_][\w.\-]*|[\u4e00-\u9fff][\w\u4e00-\u9fff\-]*)>"),
)

# 板端文件路径候选：绝对路径 + 带常见扩展名的文件名
_PATH_RE = re.compile(r"(?<![\w.\-])(/[A-Za-z0-9_][\w./\-]*)")
_FILE_NAME_RE = re.compile(
    r"(?<![\w./\-])([A-Za-z0-9_][\w./\-]*\.(?:sh|py|bin|yuv|raw|jpg|jpeg|png|bmp|json|yaml|yml|cfg|conf|ini|txt|ko|so|log|xml))",
    re.IGNORECASE,
)
# 这些路径是系统伪文件，不参与存在性检查
_PATH_IGNORE = ("/dev/null", "/dev/zero", "/tmp", "/proc", "/sys")

_FILE_EXT_LIST = ("/", "-", ".")


def _normalize_param_table(profile: Any) -> dict:
    """从 profile / 用例里取占位符参数表（只认映射形式的 params/parameters）。"""
    if not isinstance(profile, dict):
        return {}
    for key in ("params", "parameters", "placeholders"):
        value = profile.get(key)
        if isinstance(value, dict):
            return value
    return {}


def _extract_placeholders(text: str) -> list[str]:
    found: list[str] = []
    for pattern in _PLACEHOLDER_RES:
        for match in pattern.finditer(text or ""):
            token = match.group(0)
            if token not in found:
                found.append(token)
    return found


def check_placeholders(case: dict, profile: Any = None) -> dict:
    """扫描步骤/预期/前置条件里的模板占位符，检查是否都能被参数表解析。"""
    case = case or {}
    params = _normalize_param_table(profile)

    def _resolvable(token: str) -> bool:
        inner = token[2:-1] if token.startswith("${") else token[1:-1]
        inner = inner.lstrip("{").rstrip("}")
        if inner in params:
            return params[inner] not in (None, "")
        return False

    unresolved: list[str] = []
    for field_name in ("test_steps", "expected_result", "prerequisites"):
        for token in _extract_placeholders(str(case.get(field_name) or "")):
            if token not in unresolved and not _resolvable(token):
                unresolved.append(token)

    if unresolved:
        return {
            "level": "blocking",
            "unresolved": unresolved,
            "message": "存在未解析占位符：" + "、".join(unresolved),
        }
    return {"level": "ok", "unresolved": [], "message": ""}


def check_command(case: dict, workspace: Any = None, ai_parsed_steps: Optional[dict] = None) -> dict:
    """检查该用例能否生成非空下发命令（复用执行器同一套命令预览链路）。"""
    from dataclasses import fields
    from app.core.executor_adapter import ExecutorAdapter
    from app.core.test_case import TestCase

    case = case or {}
    valid_fields = {f.name for f in fields(TestCase)}
    try:
        tc = TestCase(**{k: v for k, v in case.items() if k in valid_fields})
        previewer = ExecutorAdapter(None, None, workspace=workspace)
        result = previewer.preview_commands(tc, ai_parsed_steps or {})
    except Exception as exc:
        return {
            "level": "blocking",
            "message": f"命令生成异常：{exc}",
            "command_preview": "",
        }

    if result.get("na"):
        return {"level": "ok", "message": "NA 用例不下发命令", "command_preview": ""}
    if result.get("error"):
        return {"level": "blocking", "message": f"命令生成失败：{result['error']}",
                "command_preview": ""}

    commands = [
        str(step.get("command") or "")
        for step in (result.get("steps") or [])
        if step.get("action") in ("execute", "input") and step.get("command")
    ]
    preview = " && ".join(commands)[:400]
    if not commands:
        return {
            "level": "blocking",
            "message": "测试步骤无法生成任何可执行命令",
            "command_preview": "",
        }
    if result.get("unrecognized_count"):
        return {
            "level": "warning",
            "message": f"有 {result['unrecognized_count']} 个步骤未识别为命令，执行时会被跳过",
            "command_preview": preview,
        }
    return {"level": "ok", "message": "", "command_preview": preview}


def _extract_board_paths(text: str) -> list[str]:
    paths: list[str] = []
    for match in _PATH_RE.findall(text or ""):
        path = match.rstrip(".,;:)")
        if any(path == p or path.startswith(p + "/") for p in _PATH_IGNORE):
            continue
        if len(path) > 2 and path not in paths:
            paths.append(path)
    for match in _FILE_NAME_RE.findall(text or ""):
        name = match.rstrip(".,;:)")
        if name.startswith("/"):
            continue  # 绝对路径已由 _PATH_RE 处理
        if name not in paths:
            paths.append(name)
    return paths


def _collect_known_files(board: Any, project_id: str) -> tuple[set[str], set[str], bool]:
    """收集离线文件清单：返回 (完整路径, 文件名, board 是否显式给出完整清单)。"""
    known_paths: set[str] = set()
    known_names: set[str] = set()
    declared = False

    b = board if isinstance(board, dict) else {}
    board_block = b.get("board") if isinstance(b.get("board"), dict) else {}
    for container in (b, board_block):
        for key in ("files", "board_files", "file_list"):
            value = container.get(key)
            if isinstance(value, (list, tuple)):
                declared = True
                for item in value:
                    name = str(item).strip()
                    if name:
                        known_paths.add(name)
                        known_names.add(name.rsplit("/", 1)[-1])

    if project_id:
        try:
            from app.core import engineering_store
            meta = engineering_store.read_meta(project_id) or {}
            for path in meta.get("file_tree_sample") or []:
                name = str(path).strip()
                if name:
                    known_paths.add(name)
                    known_names.add(name.rsplit("/", 1)[-1])
            caches = engineering_store.list_scan_caches(project_id) or {}
            for scan in caches.values():
                for item in (scan or {}).get("files") or []:
                    name = item if isinstance(item, str) else str(item.get("path") or "")
                    if name:
                        known_paths.add(name)
                        known_names.add(name.rsplit("/", 1)[-1])
        except Exception:
            pass
    return known_paths, known_names, declared


def check_board_files(case: dict, board: Any = None, project_id: str = "") -> dict:
    """从步骤/前置条件提取板端文件路径，按离线数据源判断存在性。"""
    case = case or {}
    text = "\n".join(str(case.get(k) or "") for k in ("test_steps", "prerequisites"))
    paths = _extract_board_paths(text)
    if not paths:
        return {"level": "ok", "missing": [], "unknown": [], "message": ""}

    known_paths, known_names, declared = _collect_known_files(board, project_id)
    missing: list[str] = []
    unknown: list[str] = []
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        if path in known_paths or name in known_names:
            continue
        if declared:
            missing.append(path)
        else:
            unknown.append(path)

    if missing:
        return {
            "level": "warning",
            "missing": missing,
            "unknown": unknown,
            "message": "板端文件未确认：" + "、".join(missing),
        }
    if unknown:
        return {
            "level": "unknown",
            "missing": [],
            "unknown": unknown,
            "message": "缺少离线数据源，无法确认板端文件：" + "、".join(unknown),
        }
    return {"level": "ok", "missing": [], "unknown": [], "message": ""}


def _cache_key(case: dict) -> str:
    return (case or {}).get("case_key") or (case or {}).get("case_id") or ""


def _bucket(status: str) -> str:
    return _STATUS_BUCKET.get(str(status or "").strip(), STATE_AUTO)


def build_contract_report(
    cases: list[dict],
    results: list[dict],
    *,
    profile_layers: Optional[list[str]] = None,
    board_name: str = "",
    skipped: Optional[list[dict]] = None,
) -> dict:
    """把逐条 dry-run 结果汇总成契约检查报告。

    ``results`` 每条形状：``{case_key, case_id, status, match_reason,
    keywords, simulated_output, hardware_match, hardware_reason}``。
    """
    by_key = {_cache_key(r): r for r in results}
    auto = unresolved = hw_mismatch = precheck_failed = 0
    blocking_cases = warning_cases = 0
    summary = {"command_fail": 0, "placeholder_fail": 0, "missing_files": 0}
    rows: list[dict] = []

    for case in cases:
        key = _cache_key(case)
        result = by_key.get(key) or {}
        status = result.get("status") or "NT"
        checks = result.get("checks") or {}
        blocking = bool(result.get("blocking"))
        warnings = list(result.get("warnings") or [])
        bucket = _bucket(status)
        if bucket == STATE_AUTO and blocking:
            bucket = STATE_PRECHECK_FAILED
        if bucket == STATE_UNRESOLVED:
            unresolved += 1
        elif bucket == STATE_HW_MISMATCH:
            hw_mismatch += 1
        elif bucket == STATE_PRECHECK_FAILED:
            precheck_failed += 1
        else:
            auto += 1
        if blocking:
            blocking_cases += 1
        if warnings:
            warning_cases += 1
        if (checks.get("command") or {}).get("level") == "blocking":
            summary["command_fail"] += 1
        if (checks.get("params") or {}).get("level") == "blocking":
            summary["placeholder_fail"] += 1
        if (checks.get("board_files") or {}).get("missing"):
            summary["missing_files"] += 1
        rows.append({
            "case_key": key,
            "case_id": (case or {}).get("case_id", ""),
            "description": ((case or {}).get("description") or "")[:120],
            "bucket": bucket,
            "status": status,
            "hardware_match": result.get("hardware_match", ""),
            "reason": result.get("match_reason") or result.get("hardware_reason") or "",
            "keywords": list(result.get("keywords") or []),
            "simulated_output": result.get("simulated_output", ""),
            # 执行器侧写出的映射结果原样带出，没走到判定的行留空
            "export_status": result.get("export_status", ""),
            "confidence": result.get("confidence", 0.0),
            "checks": checks,
            "blocking": blocking,
            "warnings": warnings,
        })

    total = len(cases)
    problems: list[str] = []
    blocking_problems = False
    if total and not results:
        problems.append("dry-run 没有产出任何结果，判定链路没有跑通")
        blocking_problems = True
    if total and auto == 0 and not precheck_failed and not blocking_cases:
        problems.append("没有任何用例能被自动判定，检查判据解析或预期结果写法")
        blocking_problems = True
    if blocking_cases:
        problems.append(f"{blocking_cases} 条用例存在阻断项（命令无法生成/占位符未解析）")
        blocking_problems = True
    if warning_cases:
        problems.append(f"{warning_cases} 条用例有警告（板端文件未确认）")

    return {
        "total": total,
        "auto": auto,
        "unresolved": unresolved,
        "hw_mismatch": hw_mismatch,
        "precheck_failed": precheck_failed,
        "blocking": blocking_cases,
        "warnings": warning_cases,
        "ok": not blocking_problems,
        "problems": problems,
        "summary": summary,
        "profile_layers": list(profile_layers or []),
        "board": board_name,
        "skipped": list(skipped or []),
        "rows": rows,
    }
