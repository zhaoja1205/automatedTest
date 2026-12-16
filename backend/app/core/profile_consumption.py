"""Profile 键的"是否被执行器消费"标注。

背景：profile 里有相当多键只是给未来留的位置，执行器根本不读。用户在配置页
看到「帧率稳定下限」改了却没效果，是因为没人告诉他这一项现在不生效。

这份标注是**声明式的事实来源**：哪些键进执行链路，就列在 _CONSUMED 里。
tests/test_profile_consumption_guard.py 会核对它和执行器源码一致，
避免代码改了而标注没跟上（那样标注就从"诚实"变成"撒谎"）。
"""
from __future__ import annotations

import copy
from typing import Any

# 键路径前缀 → 生效方式说明。按最长前缀匹配。
_CONSUMED: list[tuple[str, str]] = [
    (
        "criterion_mapping.log_keyword_present.threshold",
        "决定日志关键字匹配率 ≥ 多少判 Pass（ExpectedResultParser）",
    ),
    (
        "board",
        "按板卡声明的组件做用例硬件匹配，不匹配时结果标 HwMismatch（照常执行）",
    ),
    (
        "components",
        "板卡层组件清单，参与硬件匹配判定",
    ),
    (
        "usable_mask_positions",
        "板卡层实测 mask 位，参与硬件匹配判定",
    ),
    (
        "oracle_gate",
        "判据前置校验开关（off 默认）。on 时用 oracles 段做确定性否决，只判 Fail 不判 Pass",
    ),
    (
        "fault_keywords",
        "项目级故障关键字：oracle_gate=on 时日志出现任意一个就直接判 Fail",
    ),
    (
        "oracles.duration",
        "寿命/老化测试最少时长（min_seconds），oracle_gate=on 时不足直接判 Fail",
    ),
    (
        "oracles.loop",
        "循环跑测最少轮数（min_rounds），oracle_gate=on 时不足直接判 Fail",
    ),
    (
        "oracles.file",
        "产物文件最少数量（min_count），oracle_gate=on 时不足直接判 Fail",
    ),
    (
        "oracles.fps",
        "帧率稳定下限（stable_min），oracle_gate=on 时低于它直接判 Fail",
    ),
    (
        "criterion_mapping.long_run_no_error",
        "提供 duration 判据的参数来源，与 oracles.duration 合并（oracle_gate=on 时生效）",
    ),
    (
        "criterion_mapping.loop_no_error",
        "提供 loop 判据的参数来源，与 oracles.loop 合并（oracle_gate=on 时生效）",
    ),
    (
        "criterion_mapping.file_exists_yuv",
        "提供 file 判据的参数来源，与 oracles.file 合并（oracle_gate=on 时生效）",
    ),
    (
        "criterion_mapping.numeric_fps",
        "提供 fps 判据的参数来源，与 oracles.fps 合并（oracle_gate=on 时生效）",
    ),
]

# 明确不生效、但容易被误以为生效的键，给出更具体的解释
_NOT_APPLIED_HINT = {
    "oracles": "仅在 oracle_gate=on 时参与前置否决，关闭时整段不读",
    "oracles.fps.tolerance": "前置校验只比较 stable_min（最低帧率），tolerance 暂未接入",
    "criterion_mapping.numeric_fps.tolerance": "前置校验只比较 stable_min，tolerance 暂未接入",
    "criterion_mapping.file_exists_yuv.ext": "前置校验只比较数量，后缀匹配沿用预期结果文本",
    "semantic_hints": "当前没有语义判定链路读取此字段",
    "middle": "跳板机配置由执行链路单独读取，不经过 profile 合并结果",
    "sensors": "板卡层传感器上限目前未参与判据计算",
    "paths": "板卡层目录约定目前未参与判据计算",
    "inherit": "仅用于说明继承关系，合并不依赖它",
    "name": "仅用于追溯与展示",
    "board_name": "由加载过程自动写入，用于追溯",
}

_MERGED_LEVEL = "merged"

# 只在某个前缀下"部分子键"生效：前缀整体算生效，但这些子键仍要标不生效。
# 例：oracles 接入后 oracles.fps.tolerance 依然没人读。
_PARTIAL_EXCEPTIONS: list[tuple[str, str]] = [
    ("oracles", "oracles.fps.tolerance"),
    ("criterion_mapping", "criterion_mapping.numeric_fps.tolerance"),
    ("criterion_mapping", "criterion_mapping.file_exists_yuv.ext"),
]


def _match(path: str) -> str | None:
    """按最长前缀匹配已消费列表，返回生效方式说明。"""
    for prefix, exact in _PARTIAL_EXCEPTIONS:
        if path == exact:
            return None
    best: tuple[int, str] | None = None
    for prefix, note in _CONSUMED:
        if path == prefix or path.startswith(prefix + "."):
            if best is None or len(prefix) > best[0]:
                best = (len(prefix), note)
    return best[1] if best else None


def _hint(path: str) -> str:
    best: tuple[int, str] | None = None
    for prefix, note in _NOT_APPLIED_HINT.items():
        if path == prefix or path.startswith(prefix + "."):
            if best is None or len(prefix) > best[0]:
                best = (len(prefix), note)
    if best:
        return best[1]
    return "执行器未读取此项，改动不会影响判定结果"


def annotate_keys(merged: dict) -> dict[str, dict]:
    """返回 {叶子键路径: {applied, hint}}。

    只处理 merged 里实际存在的叶子键；父节点路径（如 ``oracles``）不单独列出，
    但它的子键会各自带上同一条解释。
    """
    flat: dict = {}

    def walk(prefix: str, value: Any) -> None:
        if not isinstance(value, dict):
            flat[prefix] = value
            return
        if not value:
            # 空映射没有叶子键，也不该产生 "" 这样的路径
            if prefix:
                flat[prefix] = value
            return
        for key, val in value.items():
            walk(f"{prefix}.{key}" if prefix else str(key), val)

    walk("", merged)

    out: dict[str, dict] = {}
    for path in flat:
        note = _match(path)
        out[path] = {"applied": note is not None, "hint": note or _hint(path)}
    return out


def summarize(merged: dict) -> dict:
    """给前端的汇总：总数、生效数、未生效数、以及未生效键的分组列表。"""
    table = annotate_keys(merged)
    not_applied = [k for k, v in table.items() if not v["applied"]]
    groups: dict[str, list[str]] = {}
    for key in not_applied:
        top = key.split(".", 1)[0] if "." in key else key
        groups.setdefault(top, []).append(key)
    return {
        "total": len(table),
        "applied": len(table) - len(not_applied),
        "not_applied": len(not_applied),
        "groups": groups,
    }


def mark_rows(rows: list[dict]) -> list[dict]:
    """给差异表格的每行打上 applied / hint（原地改副本，不改入参）。"""
    out: list[dict] = []
    for row in rows or []:
        item = copy.deepcopy(row)
        path = str(item.get("path") or item.get("key") or "")
        if path == _MERGED_LEVEL or not path:
            item.setdefault("applied", False)
            item.setdefault("hint", _hint(path))
        else:
            note = _match(path)
            item["applied"] = note is not None
            item["hint"] = note or _hint(path)
        out.append(item)
    return out


def consumed_prefixes() -> list[str]:
    """已消费键前缀列表（供一致性守卫测试使用）。"""
    return [prefix for prefix, _ in _CONSUMED]
