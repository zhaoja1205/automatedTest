"""差异表单：业务问题 ↔ profile 键路径的双向翻译（Phase 6）。

设计要点：用户不需要知道 YAML 路径，只回答业务问题（老化多久、偏差多少、
关键字多严），由这里翻译成 `oracles` / `criterion_mapping` 的增量覆盖，
再落 `_drafts/`。反方向用 `diff_rows` 把「实际生效配置」翻译回可读行。

纯函数、不读写磁盘，路由与 CLI 共用。
"""
from __future__ import annotations

import copy
from typing import Any

PENDING_MARK = "<★需实测>"

# 可填的差异项：每条 = 一个业务问题 + 它写到哪个路径 + 输入形态
# kind 决定前端控件与数值换算：
#   percent  界面填 0~100，写盘 /100
#   duration 界面填秒（也可填分钟/小时，由前端换算），原样写盘
#   number   原样写盘
#   select   枚举，原样写盘
#   text     字符串，原样写盘
DIFF_FIELDS: list[dict] = [
    {
        "key": "board",
        "path": "board",
        "label": "用哪块板子",
        "kind": "select",
        "group": "连接",
        "help": "板卡 profile 的文件名，留空则只生效全局默认",
    },
    {
        "key": "criterion_mapping.log_keyword_present.threshold",
        "path": "criterion_mapping.log_keyword_present.threshold",
        "label": "日志关键字匹配率下限",
        "kind": "percent",
        "group": "判据",
        "unit": "%",
        "help": "日志里至少有这个比例的关键字对上，才算通过",
    },
    {
        "key": "criterion_mapping.numeric_fps.tolerance",
        "path": "criterion_mapping.numeric_fps.tolerance",
        "label": "帧率允许偏差",
        "kind": "percent",
        "group": "判据",
        "unit": "%",
        "help": "实测帧率与预期相差不超过这个比例就算通过",
    },
    {
        "key": "criterion_mapping.file_exists_yuv.min_count",
        "path": "criterion_mapping.file_exists_yuv.min_count",
        "label": "最少产出文件数",
        "kind": "number",
        "group": "判据",
        "unit": "个",
        "help": "至少产出这么多个文件才算通过",
    },
    {
        "key": "oracles.duration.min_seconds",
        "path": "oracles.duration.min_seconds",
        "label": "老化最短时长",
        "kind": "duration",
        "group": "运行",
        "unit": "秒",
        "help": "长跑用例最少要跑这么久才算稳定",
    },
    {
        "key": "oracles.loop.min_rounds",
        "path": "oracles.loop.min_rounds",
        "label": "循环最少轮数",
        "kind": "number",
        "group": "运行",
        "unit": "轮",
        "help": "循环用例至少跑这么多轮无报错",
    },
    {
        "key": "oracles.fps.tolerance",
        "path": "oracles.fps.tolerance",
        "label": "帧率稳定允许偏差",
        "kind": "percent",
        "group": "运行",
        "unit": "%",
        "help": "帧率波动在范围内视为稳定",
    },
    {
        "key": "oracles.fps.stable_min",
        "path": "oracles.fps.stable_min",
        "label": "帧率稳定下限",
        "kind": "number",
        "group": "运行",
        "unit": "帧/秒",
        "help": "低于这个帧率视为不稳定",
    },
]

_FIELD_BY_KEY = {f["key"]: f for f in DIFF_FIELDS}

# 未知路径的可读标签（diff_rows 找不到登记项时兜底）
_FALLBACK_LABEL = {
    "semantic_hints": "AI 语义提示",
    "middle": "中间件连接",
    "components": "硬件组件",
    "usable_mask_positions": "可用 mask 位",
    "mask_positions": "失败码对应位",
    "sensors": "传感器列表",
    "paths": "目录配置",
    "board": "板卡连接",
    "name": "配置名",
    "inherit": "继承来源",
}


def diff_fields() -> list[dict]:
    """返回可直接渲染成表单的字段清单（深拷贝，避免调用方改动全局）。"""
    return copy.deepcopy(DIFF_FIELDS)


def _get_path(source: dict, path: str) -> Any:
    cur: Any = source
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _set_path(target: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    cur = target
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def _coerce(field: dict, raw: Any) -> tuple[Any, dict | None]:
    """按 kind 把界面值换算成写盘值；非法返回 (None, issue)。"""
    kind = field["kind"]
    path = field["path"]

    if kind == "select" or kind == "text":
        if not isinstance(raw, str):
            return None, {"code": "not_a_string", "path": path,
                          "message": f"{field['label']} 必须是字符串"}
        return raw.strip(), None

    if isinstance(raw, bool):
        return None, {"code": "not_a_number", "path": path,
                      "message": f"{field['label']} 必须是数字"}
    if isinstance(raw, str):
        raw = raw.strip()
        if raw == "":
            return None, None
    try:
        num = float(raw)
    except (TypeError, ValueError):
        return None, {"code": "not_a_number", "path": path,
                      "message": f"{field['label']} 必须是数字"}

    if kind == "percent":
        if not (0 <= num <= 100):
            return None, {"code": "out_of_range", "path": path,
                          "message": f"{field['label']} 必须在 0~100 之间"}
        return round(num / 100.0, 4), None

    if kind == "duration" or kind == "number":
        if num < 0:
            return None, {"code": "out_of_range", "path": path,
                          "message": f"{field['label']} 不能为负数"}
        return int(num) if float(num).is_integer() else num, None

    return num, None


def apply_answers(answers: dict | None) -> dict:
    """把业务问题的答案翻译成 profile 增量覆盖。

    返回 {"overrides", "pending_fields", "issues"}：
    - overrides 可直接深合并进项目 profile
    - pending_fields 是必须实测、不能靠填的键
    - issues 是逐项拒绝原因（不影响其他项）
    """
    overrides: dict = {}
    pending: list[str] = []
    issues: list[dict] = []

    for key, raw in (answers or {}).items():
        if raw is None or (isinstance(raw, str) and raw.strip() == ""):
            continue
        field = _FIELD_BY_KEY.get(key)
        if field is None:
            issues.append({"code": "unknown_key", "path": key,
                           "message": f"未登记的配置项：{key}"})
            continue

        path = field["path"]
        if path in ("usable_mask_positions", "mask_positions"):
            pending.append(path)
            continue

        value, issue = _coerce(field, raw)
        if issue:
            issues.append(issue)
            continue
        if value is None:
            continue
        if value == PENDING_MARK:
            pending.append(path)
            continue
        _set_path(overrides, path, value)

    return {"overrides": overrides, "pending_fields": pending, "issues": issues}


def build_project_file(overrides: dict, name: str = "", inherit: str = "defaults") -> dict:
    """把增量覆盖包成一份可落盘的项目 profile。

    会剔除 `pending_fields` 里登记的值（占位标记不能进正式文件），
    并把它们记进顶层 `pending_fields`，提示这份草稿还没完成。
    """
    data: dict = {"inherit": inherit, "name": name}
    pending: list[str] = []

    for key, value in (overrides or {}).items():
        if key in ("usable_mask_positions", "mask_positions") and value == PENDING_MARK:
            pending.append(key)
            continue
        data[key] = copy.deepcopy(value)

    if pending:
        data["pending_fields"] = pending
    return data


def _label_for(path: str) -> tuple[str, str]:
    """未知路径 → (分段中文标签, 原路径)。"""
    head = path.split(".", 1)[0]
    return _FALLBACK_LABEL.get(head, head), path


# 单文件导出时要剔除的键：只影响加载链，写进单文件反而会让它再引一遍别的层
_EXPORT_DROP_KEYS = ("inherit", "board_name", "pending_fields")


def export_single_file(merged: dict, name: str = "") -> dict:
    """把合并结果整理成不需要任何其他层文件的自包含 profile。

    - 去掉 `inherit`：单文件不继承任何层，自带全部键
    - 去掉 `board_name`：那是板卡层的追溯字段，不是配置
    - `board` 若是字符串（层引用）就丢掉：单文件已含板卡内容，
      留着会让 `load_profile` 再去加载一次板卡文件
    """
    data = copy.deepcopy(merged or {})
    for key in _EXPORT_DROP_KEYS:
        data.pop(key, None)
    if isinstance(data.get("board"), str):
        data.pop("board", None)
    if name:
        data["name"] = name
    return data


def diff_rows(merged: dict, origins: dict) -> list[dict]:
    """把生效配置里「非 defaults 来源」的叶子键整理成可读行。

    返回 [{path, label, value, origin, applied, hint}]，顺序按 origins 的键序。
    applied / hint 标明该项是否被执行器真正读取，避免改了没效果还查不出原因。
    """
    from app.core import profile_consumption

    rows: list[dict] = []

    def walk(prefix: str, value: Any) -> None:
        if isinstance(value, dict) and value:
            for k, v in value.items():
                walk(f"{prefix}.{k}" if prefix else str(k), v)
        else:
            origin = origins.get(prefix, "")
            if origin.endswith("defaults.yaml") and not origin.startswith(("projects", "boards")):
                return
            if origin.endswith(("/defaults.yaml",)) or origin in ("defaults.yaml",):
                return
            field = _FIELD_BY_KEY.get(prefix)
            if field:
                label = field["label"]
            else:
                label, _ = _label_for(prefix)
            rows.append({"path": prefix, "label": label, "value": value, "origin": origin})

    for k, v in (merged or {}).items():
        walk(str(k), v)
    return profile_consumption.mark_rows(rows)
