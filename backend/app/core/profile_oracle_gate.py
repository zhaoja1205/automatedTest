"""判据前置校验（oracle gate）。

定位：**AI 判定之前的一道确定性否决**，不是判定引擎。

线上判定只走 AI（见 executor_adapter._apply_ai_judgment）。本模块只在
profile 显式打开 ``oracle_gate: on`` 时启用，且只做两件事：

1. 该用例没有对应判据 → 返回 None，链路完全不变；
2. 有判据且明确不满足 → 返回 Fail + 原因，跳过 AI（省一次调用）。

**永远不会返回 Pass**。Pass 只能来自 AI 或人工 —— 否则一个 YAML 里的数字
就能把被测物"放过去"，那是配置污染线上下线结论。

支持四类确定性判据（对应 profile 的 criterion_mapping / oracles）：
- duration：实际耗时是否达到 min_seconds
- loop：循环轮数是否达到 min_rounds
- file：产物文件数量是否达到 min_count
- fps：帧率是否在 [stable_min, 期望 ± tolerance]

任何解析异常都返回 None（放行给 AI），不因配置问题阻断执行。
"""
from __future__ import annotations

import re
from typing import Any, Optional

from app.core import test_profile


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _spec(profile: dict, criterion_type: str, oracle_name: str) -> dict:
    """合并 criterion_mapping 的条目与 oracles 段的同名参数。

    criterion_mapping.log_keyword_present 这类条目里可能只写 oracle 名，
    具体参数在 oracles.<name> 下；两边都可能有参数，oracles 优先。
    """
    mapping = test_profile.resolve_oracle(profile, criterion_type)
    oracle = test_profile.get_oracle(profile, oracle_name)
    merged = {k: v for k, v in mapping.items() if k != "oracle"}
    merged.update(oracle)
    return merged


def detect_criteria(expected_text: str) -> list[str]:
    """从预期结果文本里判断这条用例涉及哪几类可确定性判据。

    只认明确写出来的东西：没写"8 小时"就不做时长判定，没写文件后缀就不查文件。
    """
    text = (expected_text or "")
    found: list[str] = []
    if re.search(r"\d+\s*(?:小时|h|hour)", text, re.IGNORECASE) or \
            re.search(r"(?:老化|长时间跑测|持续运行|soak)", text):
        found.append("duration")
    if re.search(r"(?:反复起流|循环|重复)\s*\d*\s*次", text) or \
            re.search(r"(?:loop|循环跑测)", text, re.IGNORECASE):
        found.append("loop")
    if re.search(r"\.(?:yuv|raw|png|jpg|jpeg)\s*(?:文件|后缀|file)", text, re.IGNORECASE) or \
            re.search(r"生成\s*\d+\s*个.*文件", text):
        found.append("file")
    if re.search(r"\d+\s*fps", text, re.IGNORECASE):
        found.append("fps")
    return found


def _fault_keywords(profile: dict) -> list[str]:
    """项目级故障关键字：界面上填的关键词，日志里出现任意一个就判 Fail。

    兼容两种写法：list 与逗号分隔字符串。空串、非字符串项一律忽略。
    """
    raw = (profile or {}).get("fault_keywords")
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        return []
    return [str(k).strip() for k in items if isinstance(k, str) and str(k).strip()]


def check(
    profile: dict,
    expected_text: str,
    *,
    duration_seconds: Optional[float] = None,
    loop_rounds: Optional[int] = None,
    file_count: Optional[int] = None,
    actual_fps: Optional[float] = None,
    output: Optional[str] = None,
) -> Optional[dict]:
    """返回 {"passed": False, "oracle", "reason"} 表示否决；None 表示放行给 AI。

    只返回否决结果。要表达"通过"就返回 None —— 通过不是本模块的结论。
    """
    if not test_profile.oracle_gate_enabled(profile):
        return None

    # 故障关键字先查：它不依赖用例预期结果文本，与具体用例无关
    keywords = _fault_keywords(profile)
    if keywords and output:
        lowered = output.lower()
        for keyword in keywords:
            if keyword.lower() in lowered:
                return {
                    "passed": False,
                    "oracle": "fault_keyword",
                    "reason": f"[判据] 日志出现项目级故障关键字：{keyword}",
                }

    criteria = detect_criteria(expected_text)

    if "duration" in criteria and duration_seconds is not None:
        spec = _spec(profile, "long_run_no_error", "duration")
        min_seconds = _num(spec.get("min_seconds"), 0)
        if min_seconds > 0 and duration_seconds < min_seconds:
            return {
                "passed": False,
                "oracle": "duration",
                "reason": (f"[判据] 老化时长不足：实际 {duration_seconds:.0f}s "
                           f"< 要求 {min_seconds:.0f}s"),
            }

    if "loop" in criteria and loop_rounds is not None:
        spec = _spec(profile, "loop_no_error", "loop")
        min_rounds = _num(spec.get("min_rounds"), 0)
        if min_rounds > 0 and loop_rounds < min_rounds:
            return {
                "passed": False,
                "oracle": "loop",
                "reason": (f"[判据] 循环轮数不足：实际 {loop_rounds} 轮 "
                           f"< 要求 {int(min_rounds)} 轮"),
            }

    if "file" in criteria and file_count is not None:
        spec = _spec(profile, "file_exists_yuv", "file")
        min_count = _num(spec.get("min_count"), 1)
        if min_count > 0 and file_count < min_count:
            return {
                "passed": False,
                "oracle": "file",
                "reason": (f"[判据] 产物数量不足：实际 {file_count} 个 "
                           f"< 要求 {int(min_count)} 个"),
            }

    if "fps" in criteria and actual_fps is not None:
        spec = _spec(profile, "numeric_fps", "fps")
        stable_min = _num(spec.get("stable_min"), 0)
        if stable_min > 0 and actual_fps < stable_min:
            return {
                "passed": False,
                "oracle": "fps",
                "reason": (f"[判据] 帧率低于稳定下限：实际 {actual_fps:.2f}fps "
                           f"< 要求 {stable_min:.1f}fps"),
            }

    return None


def detect_fps(output: str) -> Optional[float]:
    """从 nvsipl 输出里取实际帧率，取所有 sensor 的最小值。

    与 expected_parser._check_fps_stability 用同一组正则，保证"看到的数字"
    和规则引擎当年一致；识别不到帧率就返回 None（不做帧率判定）。
    """
    text = output or ""
    matches = re.findall(
        r"Sensor(\d+)_Out\d+\s+Frame rate \(fps\):\s*(\d+\.?\d*)", text)
    if matches:
        values = [float(v) for _, v in matches]
        return min(values) if values else None
    generic = re.findall(r"Frame rate[:\s]*(\d+\.?\d*)", text, re.IGNORECASE)
    if generic:
        return min(float(v) for v in generic)
    return None


def explain(profile: dict) -> dict:
    """给前端/CLI 解释当前开关状态与各判据的生效值。"""
    enabled = test_profile.oracle_gate_enabled(profile)
    rows = []
    for criterion_type, oracle_name, key in (
        ("long_run_no_error", "duration", "min_seconds"),
        ("loop_no_error", "loop", "min_rounds"),
        ("file_exists_yuv", "file", "min_count"),
        ("numeric_fps", "fps", "stable_min"),
    ):
        spec = _spec(profile, criterion_type, oracle_name)
        rows.append({
            "criterion": criterion_type,
            "oracle": oracle_name,
            "key": key,
            "value": spec.get(key),
            "active": bool(enabled and _num(spec.get(key), 0) > 0),
        })
    return {"mode": test_profile.oracle_gate_mode(profile), "oracles": rows}
