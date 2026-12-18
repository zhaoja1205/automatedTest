"""阈值调优建议（Phase 3.6）。

`criterion_mapping.*.threshold` / `oracles.*.tolerance` 的具体取值决策，
靠历史执行记录的分布，不靠推演。本模块做两件事：

1. **筛样本**：从历史执行结果里挑出「原判 Fail 但像环境问题」的条目——
   超时、连接失败、无有效输出、日志里关键字只是部分命中。
2. **给建议**：把样本按判据类型聚合，本地先算一份确定性统计（关键字命中率、
   fps 偏离幅度），再交给 LLM 解释并给出 diff 建议。

LLM 只是解释器：没有 AI 时仍然输出统计与建议值，``source`` 标为 ``heuristic``；
有 AI 时额外给出理由与置信度，``source`` 标为 ``ai``。任何产物都只进草稿，
人工确认后才改正式 profile。
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

# 环境问题特征：命中任意一条就认为这条 Fail 不应拿来调判据阈值
_ENV_FAIL_PATTERNS = (
    (r"timed?\s*out|超时", "执行超时"),
    (r"connection\s+(?:refused|reset|closed)|连接(?:被)?(?:拒绝|重置|断开)", "连接中断"),
    (r"permission\s+denied|权限不足", "权限问题"),
    (r"no\s+such\s+file|not\s+found|文件不存在|找不到", "文件缺失"),
    (r"segmentation\s+fault|core\s+dumped", "进程崩溃"),
    (r"ssh\s+(?:error|failed)|authentication\s+failed|认证失败", "SSH 认证失败"),
    (r"disk\s+(?:full|quota)|no\s+space\s+left|磁盘(?:已满|空间不足)", "磁盘空间"),
)

# 判据类型 → 建议调整的键
_TUNABLE_KEYS = {
    "log_keyword_present": "threshold",
    "numeric_fps": "tolerance",
}


def classify_failure_noise(status: str, actual_output: str) -> Optional[str]:
    """判断一条 Fail 是否更像环境问题；返回原因，否则 None。"""
    if str(status or "").strip() != "Fail":
        return None
    text = actual_output or ""
    for pattern, reason in _ENV_FAIL_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return reason
    return None


def collect_samples(results: Iterable[dict]) -> list[dict]:
    """从历史结果里挑出疑似环境问题的 Fail，按判据类型候选归类。"""
    samples: list[dict] = []
    for item in results or []:
        case = item or {}
        reason = classify_failure_noise(case.get("status", ""), case.get("actual_result", ""))
        if not reason:
            continue
        samples.append({
            "case_id": case.get("case_id", ""),
            "status": case.get("status", ""),
            "expected_result": case.get("expected_result", ""),
            "actual_result": (case.get("actual_result") or "")[:400],
            "noise_reason": reason,
            "match_reason": case.get("match_reason", ""),
        })
    return samples


def infer_criterion_type(expected_result: str) -> str:
    """粗判用例期望结果对应的判据类型，只为分组统计。"""
    from app.core.profile_gen import _criterion_types_for

    types = sorted(_criterion_types_for(expected_result or ""))
    if not types:
        return "unknown"
    # 判据推断可能给出多种，取最能反映阈值的那个
    for preferred in ("numeric_fps", "log_keyword_present", "long_run_no_error"):
        if preferred in types:
            return preferred
    return types[0]


def heuristic_suggestions(
    samples: list[dict],
    current: dict,
    default_specs: Optional[dict] = None,
) -> list[dict]:
    """不依赖 LLM 的确定性建议：按判据类型给出候选值。

    - ``log_keyword_present``：环境噪音多 → 建议把 threshold 往下调一档，
      因为部分关键字缺失常常是环境问题而非产品缺陷。
    - ``numeric_fps``：样本里有 fps 偏离 → 保持 tolerance 但提示人工复核测量窗口。
    没有样本时不给建议，避免"无数据也调参"。
    """
    if not samples:
        return []

    by_type: dict[str, int] = {}
    for sample in samples:
        crit = infer_criterion_type(sample.get("expected_result", ""))
        by_type[crit] = by_type.get(crit, 0) + 1

    base = current or {}
    defaults = default_specs or {}
    suggestions: list[dict] = []
    for crit, count in sorted(by_type.items()):
        key = _TUNABLE_KEYS.get(crit)
        if not key:
            continue
        spec = base.get(crit) if isinstance(base.get(crit), dict) else {}
        current_value = spec.get(key)
        if current_value is None:
            current_value = (defaults.get(crit) or {}).get(key)
        if not isinstance(current_value, (int, float)):
            continue
        step = 0.05 if key == "threshold" else 0.05
        direction = -1 if key == "threshold" else 1
        proposed = round(float(current_value) + direction * step, 2)
        if key == "threshold":
            proposed = max(0.3, min(1.0, proposed))
        else:
            proposed = max(0.01, min(1.0, proposed))
        suggestions.append({
            "criterion": crit,
            "key": key,
            "current": current_value,
            "proposed": proposed,
            "sample_count": count,
            "reason": (
                f"{count} 条 Fail 命中环境噪音特征，"
                f"{'关键字部分缺失多为环境问题' if key == 'threshold' else 'fps 波动需放宽容差'}"
            ),
            "confidence": "low",
        })
    return suggestions


def build_tuning_report(
    results: Iterable[dict],
    criterion_mapping: dict,
    default_specs: Optional[dict] = None,
    ai_advice: Optional[dict] = None,
) -> dict:
    """汇总成可直接落草稿的调优报告。

    ``ai_advice`` 为 LLM 返回的 ``{"suggestions": [...], "note": str}``；
    为空时只用本地统计，``source`` 标 ``heuristic``。
    """
    samples = collect_samples(results)
    suggestions = heuristic_suggestions(samples, criterion_mapping, default_specs)
    suggestions = [{**s, "source": "heuristic"} for s in suggestions]

    if isinstance(ai_advice, dict) and ai_advice.get("suggestions"):
        merged = _merge_ai_suggestions(suggestions, ai_advice["suggestions"])
        if any(s.get("source") == "ai" for s in merged):
            suggestions = merged
            source = "ai"
            note = str(ai_advice.get("note") or "").strip()
        else:
            # AI 给的建议全部不合法：退回本地统计，不谎报来源
            source = "heuristic"
            note = "AI 返回的建议无法解析，以下为依据环境噪音样本的统计建议"
    else:
        source = "heuristic"
        note = "AI 不可用或未返回建议，以下为依据环境噪音样本的统计建议"

    return {
        "source": source,
        "note": note,
        "sample_count": len(samples),
        "samples": samples[:50],
        "suggestions": suggestions,
        "needs_review": bool(suggestions),
    }


def _merge_ai_suggestions(local: list[dict], ai_items: list) -> list[dict]:
    """AI 建议覆盖同名条目，保留本地算出的 sample_count。"""
    indexed = {(s["criterion"], s["key"]): s for s in local}
    merged: list[dict] = []
    for item in ai_items or []:
        if not isinstance(item, dict):
            continue
        crit = str(item.get("criterion") or "").strip()
        key = str(item.get("key") or _TUNABLE_KEYS.get(crit, "")).strip()
        proposed = item.get("proposed")
        if not crit or not key or not isinstance(proposed, (int, float)):
            continue
        base = indexed.pop((crit, key), {})
        merged.append({
            "criterion": crit,
            "key": key,
            "current": item.get("current", base.get("current")),
            "proposed": float(proposed),
            "sample_count": base.get("sample_count", 0),
            "reason": str(item.get("reason") or base.get("reason") or "").strip(),
            "confidence": str(item.get("confidence") or "medium").strip(),
            "source": "ai",
        })
    # AI 没覆盖的本地建议仍保留，标记 heuristic
    for item in indexed.values():
        merged.append({**item, "source": "heuristic"})
    return merged
