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

# 契约检查里的三类统计口径
STATE_AUTO = "auto"          # 能自动判定
STATE_UNRESOLVED = "unresolved"  # 用例内容未完成，执行器不会下发
STATE_HW_MISMATCH = "hw_mismatch"  # 用例与当前板卡不匹配，结论不算数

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
    auto = unresolved = hw_mismatch = 0
    rows: list[dict] = []

    for case in cases:
        key = _cache_key(case)
        result = by_key.get(key) or {}
        status = result.get("status") or "NT"
        bucket = _bucket(status)
        if bucket == STATE_UNRESOLVED:
            unresolved += 1
        elif bucket == STATE_HW_MISMATCH:
            hw_mismatch += 1
        else:
            auto += 1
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
        })

    total = len(cases)
    problems: list[str] = []
    if total and not results:
        problems.append("dry-run 没有产出任何结果，判定链路没有跑通")
    if total and auto == 0:
        problems.append("没有任何用例能被自动判定，检查判据解析或预期结果写法")

    return {
        "total": total,
        "auto": auto,
        "unresolved": unresolved,
        "hw_mismatch": hw_mismatch,
        "ok": not problems,
        "problems": problems,
        "profile_layers": list(profile_layers or []),
        "board": board_name,
        "skipped": list(skipped or []),
        "rows": rows,
    }
