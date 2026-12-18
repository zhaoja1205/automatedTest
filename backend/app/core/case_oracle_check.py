"""用例生成后的 Oracle 自检（P5）。

用途：用例生成器产出用例后，判断每条用例的「预期结果」能否被自动判定，
把不可判定的（空壳预期、查不到 Oracle 的判据）标成 needs_manual，
让生成阶段就能看到自动化的真实上限，而不用等执行完才发现全是人工。

判定依据：
1. ExpectedResultParser.parse() 是否解析出任何结构化信号
   （keywords / patterns / exit_code_check / file_check / fps / duration …）
2. Profile 的 criterion_mapping 里是否有该判据对应的 oracle

自检只读，不修改用例；不阻断生成。
"""
from __future__ import annotations

from typing import Any, Optional


def _signals(criteria) -> list[str]:
    """列出一条预期结果解析出的结构化信号名。

    注意：`error_keywords` 和 `exit_code_check` 是 parser 对任何输入都会给的
    默认值（错误关键字表 + 默认看返回码），不代表预期结果里真的有判据，
    不能作为"可判定"的依据，否则空壳预期会被误判成自动。
    """
    found: list[str] = []
    if getattr(criteria, "keywords", None):
        found.append("log_keyword_present")
    if getattr(criteria, "patterns", None):
        found.append("pattern")
    if getattr(criteria, "file_check", None) or getattr(criteria, "file_count", None):
        found.append("file_exists_yuv")
    if getattr(criteria, "fps_stability_check", None):
        found.append("numeric_fps")
    if getattr(criteria, "is_fault_test", False):
        found.append("fault_test")
    return found


def _is_empty_shell(text: str) -> bool:
    """空壳预期：没有技术内容，只有"显示/校验成功"这类泛化描述。"""
    t = (text or "").strip()
    if not t:
        return True
    shells = ("显示相关数据并校验成功", "检查功能正常", "功能正常",
              "显示正常", "无异常", "工作正常")
    if t in shells:
        return True
    # 很短且没有任何数字/英文标识符 → 视为空壳
    has_technical = any(ch.isdigit() or ch.isalpha() for ch in t if ch.isascii())
    return len(t) <= 12 and not has_technical


def check_cases(cases: list[dict], profile: Optional[dict] = None) -> dict:
    """对一组生成用例做 Oracle 自检，返回统计 + 逐条结论。"""
    from app.core.expected_parser import ExpectedResultParser
    from app.core import test_profile as tp

    if profile is None:
        profile = tp.load_profile("")
    mapping = (profile or {}).get("criterion_mapping") or {}
    parser = ExpectedResultParser()

    rows: list[dict] = []
    for idx, raw in enumerate(cases or [], 1):
        case = raw or {}
        expected_text = case.get("expected_result") or ""
        case_key = str(case.get("case_key") or case.get("case_id") or f"#{idx}")

        try:
            criteria = parser.parse(expected_text)
            signals = _signals(criteria)
        except Exception as exc:  # 解析失败也算不可自动判定
            signals = []
            rows.append({
                "case_key": case_key,
                "description": case.get("description", ""),
                "expected_result": expected_text,
                "signals": [],
                "needs_manual": True,
                "reason": f"预期结果解析失败：{exc}",
            })
            continue

        if not signals:
            rows.append({
                "case_key": case_key,
                "description": case.get("description", ""),
                "expected_result": expected_text,
                "signals": [],
                "needs_manual": True,
                "reason": "预期结果没有可判定的结构化信号，需要人工判定",
            })
            continue

        # Profile 里查得到的判据才算自动；一个都查不到 → 人工
        supported = [s for s in signals if s in mapping]
        if not supported:
            rows.append({
                "case_key": case_key,
                "description": case.get("description", ""),
                "expected_result": expected_text,
                "signals": signals,
                "needs_manual": True,
                "reason": (
                    f"判据 {', '.join(signals)} 在当前 Profile 中没有对应 Oracle"
                ),
            })
            continue

        rows.append({
            "case_key": case_key,
            "description": case.get("description", ""),
            "expected_result": expected_text,
            "signals": supported,
            "needs_manual": False,
            "reason": "",
        })

    total = len(rows)
    manual = sum(1 for r in rows if r["needs_manual"])
    auto = total - manual
    return {
        "total": total,
        "auto_count": auto,
        "manual_count": manual,
        "auto_ratio": round(auto / total, 4) if total else 0.0,
        "profile": (profile or {}).get("name", "defaults"),
        "cases": rows,
    }
