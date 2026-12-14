"""硬件匹配校验：用例要求 vs 板卡 profile 的实际能力。

规则对齐参考 skill 的 ``check_hardware_match``（见 board_profile.yaml 末尾的适配规则）：

1. mask 位：用例 ``-m`` 的非 0 位必须落在 ``usable_mask_positions`` 内
2. sensor：用例要测的 sensor 必须在 ``sensors_available`` 内
3. 解串器：用例前置条件提到的型号须与板子一致（高频错配点：96712 vs 96724）
4. 加串器 / 电源：同理

评审结论 #3：**只警告不阻断**。mismatch 照跑，由执行器把结果状态强制为
``HwMismatch``；本模块只负责给结论和理由，不改变执行流程。

"未实测" ≠ "不匹配"：板卡 profile 里没写的维度返回 ``unknown``，不误报。
"""
import re
from typing import Any, Dict, List, Optional

MATCH = "match"
MISMATCH = "mismatch"
UNKNOWN = "unknown"

# 板上常见的组件型号。整体匹配，避免 IMX728 命中 IMX7280 之类的误判。
_SENSOR_RE = re.compile(
    r"\b(IMX\d{3}[A-Z]?|ISX\d{3}|OX0\d[A-Z0-9]*|AR0\d{3}[A-Z0-9]*|OV\d{4})\b", re.IGNORECASE)
# 加串器 / 解串器 / 电源芯片：带 MAX/MPQ/MAX2 前缀的完整型号
_CHIP_RE = re.compile(r"\b((?:MAX|MPQ|TPS|LT)\d{4,5}[A-Z0-9]*)\b", re.IGNORECASE)
# 前置条件里常见缩写：96712 / 96724
_CHIP_SHORT_RE = re.compile(r"\b(9\d{4})\b")

_MASK_RE = re.compile(r'-m\s+"?([^"\n]+)"?')

_DESER_PREFIXES = ("MAX96712", "MAX96724", "MAX96722", "MAX9296", "MAX9286")
_SER_PREFIXES = ("MAX96717", "MAX96714", "MAX9295", "MAX96705")
_POWER_PREFIXES = ("MAX20087", "MPQ5864", "MAX20075")


def _text(case: Dict[str, Any]) -> str:
    """把用例里可能提到硬件的几列拼成一段文本。"""
    parts = []
    for key in ("test_steps", "prerequisites", "description", "expected_result"):
        value = (case or {}).get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
    return "\n".join(parts)


def _find_chip(text: str, prefixes) -> str:
    for name in _CHIP_RE.findall(text):
        upper = name.upper()
        for prefix in prefixes:
            # 型号本身可能带后缀（MAX96724A），按前缀比对而不是 startswith 严格相等
            if upper.startswith(prefix) or prefix.startswith(upper):
                return upper
    return ""


def _find_deserializer(text: str) -> str:
    found = _find_chip(text, _DESER_PREFIXES)
    if found:
        return found
    # 缩写：96712 / 96724 → MAX96712 / MAX96724
    for short in _CHIP_SHORT_RE.findall(text):
        candidate = "MAX" + short
        if any(candidate.startswith(p) for p in _DESER_PREFIXES):
            return candidate
    return ""


def _find_serializer(text: str) -> str:
    found = _find_chip(text, _SER_PREFIXES)
    if found:
        return found
    for short in _CHIP_SHORT_RE.findall(text):
        candidate = "MAX" + short
        if any(candidate.startswith(p) for p in _SER_PREFIXES):
            return candidate
    return ""


def _find_sensor(text: str) -> str:
    matches = _SENSOR_RE.findall(text)
    return matches[0].upper() if matches else ""


def _find_serializer(text: str) -> str:
    return _find_chip(text, _SER_PREFIXES)


def _find_power(text: str) -> str:
    return _find_chip(text, _POWER_PREFIXES)


def parse_mask_positions(command: str) -> List[int]:
    """从 ``-m "0x0001 0 0x0010 0"`` 解析出被点亮的组序号（从 1 开始）。

    与 expected_parser 的 sensor id 推算同源：每 4 位一组，组内有任何位为 1
    即视为该 mask 位被选中。返回空列表表示没有可解析的 mask。
    """
    if not isinstance(command, str):
        return []
    m = _MASK_RE.search(command)
    if not m:
        return []
    parts = m.group(1).strip().split()
    active: List[int] = []
    for group_idx, part in enumerate(parts[:4]):
        try:
            val = int(part, 16) if part.lower().startswith("0x") else int(part)
        except ValueError:
            continue
        if val == 0:
            continue
        active.append(group_idx + 1)
    return active


def _rebuild_mask(positions: List[int]) -> str:
    """把组序号还原成 ``-m`` 参数串，只点亮每组的第一位（够用即可）。"""
    groups = ["0"] * 4
    for pos in positions:
        if 1 <= pos <= 4:
            groups[pos - 1] = "0x0001"
    return " ".join(groups)


def _usable_positions(board: Dict[str, Any]) -> List[int]:
    raw = (board or {}).get("usable_mask_positions")
    if not isinstance(raw, list):
        return []
    result = []
    for item in raw:
        try:
            result.append(int(item))
        except (TypeError, ValueError):
            continue
    return result


def check_hardware_match(
    case: Dict[str, Any],
    board_profile: Dict[str, Any],
) -> Dict[str, Any]:
    """校验一条用例与本板卡是否匹配。

    返回::

        {
          "hardware_match": "match" | "mismatch" | "unknown",
          "matched": bool,               # 只有 mismatch 为 False
          "reason": str,                 # 人看的解释，分号分隔
          "suggestions": [str],          # 改写建议
          "active_positions": [int],     # 用例 -m 点亮的组
          "expected_mask": str,          # 建议改写的 -m 参数（无建议时为空）
          "sensor": str, "deserializer": str,
          "serializer": str, "power": str,
        }
    """
    board = (board_profile or {}).get("board") or {}
    components = (board_profile or {}).get("components") or {}
    if not board and not components and not (board_profile or {}).get("usable_mask_positions"):
        return _result(UNKNOWN)

    text = _text(case)
    reasons: List[str] = []
    suggestions: List[str] = []
    details = {
        "sensor": _find_sensor(text),
        "deserializer": _find_deserializer(text),
        "serializer": _find_serializer(text),
        "power": _find_power(text),
    }

    # ---- mask 位 ----
    active = parse_mask_positions((case or {}).get("test_steps") or "")
    usable = _usable_positions(board_profile)
    expected_mask = ""
    measured = True
    if active and usable:
        bad = [p for p in active if p not in usable]
        if bad:
            measured = False
            labels = "、".join(f"第{p}位" for p in bad)
            reason = f"{labels}本板不可用（实测可用位：{usable}）"
            mask_positions = (board_profile or {}).get("mask_positions") or {}
            notes = []
            for p in bad:
                entry = mask_positions.get(p) or mask_positions.get(str(p)) or {}
                if isinstance(entry, dict) and entry.get("note"):
                    notes.append(f"第{p}位：{entry['note']}")
            if notes:
                reason += "；" + "；".join(notes)
            reasons.append(reason)
            target = [p for p in usable]
            suggestions.append(
                f"可改用第{target[0]}位（把 -m 改成 {_rebuild_mask([target[0]])}）"
                if target else "本板没有实测可用的 mask 位，需换板确认"
            )
            if target:
                expected_mask = _rebuild_mask(target)
    elif active and not usable:
        measured = False

    # ---- 组件型号 ----
    sensor_board = components.get("sensors_available") or []
    if details["sensor"] and sensor_board:
        available = [str(s).upper() for s in sensor_board]
        if details["sensor"] not in available:
            reasons.append(f"用例要测 {details['sensor']}，本板实测只有 {'/'.join(available)}")
            suggestions.append(f"改用本板已实测的 sensor：{'/'.join(available)}")

    for key, label in (("deserializer", "解串器"), ("serializer", "加串器"), ("power", "电源芯片")):
        wanted = details[key]
        actual = components.get(key)
        if wanted and actual and wanted.upper() != str(actual).upper():
            reasons.append(f"用例要求{label} {wanted}，本板是 {actual}（高频错配点）")
            suggestions.append(f"本板{label}为 {actual}；确认用例前置条件里的型号，或换用匹配的板卡 profile")

    if reasons:
        return _result(MISMATCH, details=details, active=active, usable=usable,
                       reasons=reasons, suggestions=suggestions, expected_mask=expected_mask)
    # 没拿到任何可校验的硬件线索 → unknown（未判定），不是 match
    has_position_check = bool(active and usable)
    has_component_check = any(
        details[k] and components.get(k) if k in ("deserializer", "serializer", "power")
        else details[k] and (components.get("sensors_available") if k == "sensor" else False)
        for k in ("sensor", "deserializer", "serializer", "power")
    )
    if not has_position_check and not has_component_check:
        return _result(UNKNOWN, details=details, active=active, usable=usable)
    return _result(MATCH, details=details, active=active, usable=usable)


def _result(status: str, *, details: Optional[Dict[str, str]] = None,
            active: Optional[List[int]] = None, usable: Optional[List[int]] = None,
            reasons: Optional[List[str]] = None, suggestions: Optional[List[str]] = None,
            expected_mask: str = "") -> Dict[str, Any]:
    details = details or {}
    return {
        "hardware_match": status,
        "matched": status != MISMATCH,
        "reason": "；".join(reasons or []),
        "suggestions": suggestions or [],
        "active_positions": active or [],
        "usable_positions": usable or [],
        "expected_mask": expected_mask,
        "sensor": details.get("sensor", ""),
        "deserializer": details.get("deserializer", ""),
        "serializer": details.get("serializer", ""),
        "power": details.get("power", ""),
    }
