"""Profile 的 AI 生成（C）。

和 profile_gen 的分工：profile_gen 只做**能算出来的**（从平台 JSON 抠型号、
从用例库统计判据类型）；这里负责**说不清但想省事**的那种输入 —— 用户给一段
项目描述、贴一份 skill 包的 README、或者丢来一份用例清单，让 AI 先给一版草稿。

三条硬规则，由 tests/test_profile_ai_gen.py 守着：

1. **AI 只能填已知的键**。不在 profile_schema.KNOWN_TOP_LEVEL_KEYS /
   KNOWN_CRITERION_TYPES / KNOWN_ORACLES 里的东西一律丢弃，不写进草稿 ——
   否则用户会拿到一份"看起来很完整、执行器根本不读"的 YAML。
2. **物理事实不许 AI 编**。mask 位、芯片型号是否有传感器、板卡 IP 这些是
   现场测出来的，AI 给的值一律替换成 PENDING_MARK 并登记进 pending_fields。
3. **落盘前必须过 validate_file**。有 error 级问题就不写文件，返回 issues。

AI 不可用/输出不是 JSON 时，退化为"只给骨架"：调用方会收到 ai_error，
但 profile_gen 的确定性骨架照样能拿到。
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any, Iterable, Optional

from app.core import profile_gen, profile_schema

# 必须由实测或人工确认的路径（可以是完整路径，也可以是前缀）。
# AI 给这些位置的任何值都会被换成 PENDING_MARK。
_PHYSICAL_FACTS: tuple[str, ...] = (
    "usable_mask_positions",
    "mask_positions",
    "sensors",
    "paths",
    "board.host",
    "board.password",
    "board.workdir",
    "middle.user",
    "middle.host",
    "middle.password",
    "middle.dir",
    "middle.txt_dir",
    "components.position",
    "components.i2c_bus",
)

# 只在 dtype/取值明确了才接受这些候选类型
_ALLOWED_ORACLE_KEYS = {
    "keyword": {"threshold"},
    "absent": {"keywords"},
    "return_code": {"expected"},
    "file": {"min_count", "ext"},
    "duration": {"min_seconds"},
    "loop": {"min_rounds"},
    "fps": {"stable_min"},
    "numeric": {"tolerance", "stable_min"},
}

SYSTEM_PROMPT = """你是相机/传感器自动化测试平台的项目配置助手。

任务：根据用户给的项目资料，输出一份平台 profile 草稿，JSON 格式。

严格规则：
1. 只输出 JSON，不要任何解释、不要 markdown 代码块。
2. 只能使用下面列出的顶层键，不要臆造键名：
   inherit, name, board, criterion_mapping, oracles, semantic_hints
3. board 段只允许写这些键：name, board_type, host, password, workdir,
   platform_config, components
4. criterion_mapping 只允许这些判据类型：
   log_keyword_present, log_keyword_absent, return_code_zero,
   file_exists_yuv, long_run_no_error, loop_no_error, numeric_fps
   每项的 oracle 只能取：keyword, absent, return_code, file, duration, loop, numeric
5. oracles 只允许 duration / loop / file / fps 四项，参数分别只能是
   min_seconds / min_rounds / min_count / stable_min，且必须是数字。
6. **不要编造硬件事实**。mask 位、板卡 IP、账号密码、传感器实际通道、
   目录路径这些你无法从资料中确定的，一律填字符串 "<★需实测>"，
   并在 pending_fields 里列出它们的路径。
7. 资料中没有提到的配置项就不要输出，宁可少不可猜。
8. 不确定的判据阈值不要写死，写进 needs_review 列表。

输出格式：
{"draft": {...}, "pending_fields": ["..."], "needs_review": ["..."], "notes": "一句话说明依据"}
"""


def _is_physical(path: str) -> bool:
    for prefix in _PHYSICAL_FACTS:
        if path == prefix or path.startswith(prefix + "."):
            return True
    return False


def _strip_fence(text: str) -> str:
    """AI 常见地把 JSON 包在 ```json ... ``` 里。"""
    raw = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", raw, re.DOTALL)
    if fence:
        raw = fence.group(1).strip()
    return raw


def parse_response(content: str) -> Optional[dict]:
    """把 AI 输出解析成 dict；解不出来返回 None（调用方据此降级）。"""
    raw = _strip_fence(content)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        # 退一步：截取第一对花括号
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            data = json.loads(raw[start:end + 1])
        except (json.JSONDecodeError, ValueError):
            return None
    return data if isinstance(data, dict) else None


def _scrub_number(value: Any) -> Any:
    """数字项只接受数字；字符串 "8小时" 这类不回填（AI 的算术不可信）。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    return None


def sanitize(draft: Any) -> dict:
    """把 AI 给的草稿裁剪成"执行器真的认识"的那部分。

    返回 {"data", "dropped", "pending"}：data 可直接写盘，
    dropped 是被丢弃的键（告知用户，而不是静默吞掉）。
    """
    dropped: list[str] = []
    pending: list[str] = []

    if not isinstance(draft, dict):
        return {"data": {}, "dropped": ["<顶层不是对象>"], "pending": []}

    out: dict[str, Any] = {}

    for key, value in draft.items():
        if key not in profile_schema.KNOWN_TOP_LEVEL_KEYS:
            dropped.append(str(key))
            continue

        if key == "board":
            board = value if isinstance(value, dict) else {}
            clean: dict[str, Any] = {}
            for bkey in ("name", "board_type", "host", "password", "workdir",
                         "platform_config", "components"):
                if bkey not in board:
                    continue
                if _is_physical(f"board.{bkey}") or _is_physical(bkey):
                    clean[bkey] = profile_gen.PENDING_MARK
                    pending.append(f"board.{bkey}")
                else:
                    clean[bkey] = board[bkey]
            out["board"] = clean
            for bkey in board:
                if bkey not in clean:
                    dropped.append(f"board.{bkey}")

        elif key == "criterion_mapping":
            mapping = value if isinstance(value, dict) else {}
            clean_map: dict[str, dict] = {}
            for crit, spec in mapping.items():
                if crit not in profile_schema.KNOWN_CRITERION_TYPES:
                    dropped.append(f"criterion_mapping.{crit}")
                    continue
                if not isinstance(spec, dict):
                    dropped.append(f"criterion_mapping.{crit}")
                    continue
                oracle = spec.get("oracle")
                clean_spec: dict[str, Any] = {}
                if oracle in profile_schema.KNOWN_ORACLES:
                    clean_spec["oracle"] = oracle
                for pkey, pval in spec.items():
                    if pkey == "oracle":
                        continue
                    if pkey in ("threshold", "tolerance", "min_count",
                                "min_seconds", "min_rounds"):
                        num = _scrub_number(pval)
                        if num is None:
                            dropped.append(f"criterion_mapping.{crit}.{pkey}")
                        else:
                            clean_spec[pkey] = num
                    else:
                        dropped.append(f"criterion_mapping.{crit}.{pkey}")
                # 即使内部参数全被丢弃也保留条目：用户需要看到"这项存在但不合法"，
                # 而不是以为 AI 压根没提这类判据
                clean_map[crit] = clean_spec
            out["criterion_mapping"] = clean_map

        elif key == "oracles":
            oracles = value if isinstance(value, dict) else {}
            clean_oracles: dict[str, Any] = {}
            for name, spec in oracles.items():
                if name not in _ALLOWED_ORACLE_KEYS or not isinstance(spec, dict):
                    dropped.append(f"oracles.{name}")
                    continue
                params: dict[str, Any] = {}
                for pkey, pval in spec.items():
                    if pkey not in _ALLOWED_ORACLE_KEYS[name]:
                        dropped.append(f"oracles.{name}.{pkey}")
                        continue
                    if pkey == "keywords" and isinstance(pval, list):
                        params[pkey] = [str(x) for x in pval]
                    elif pkey == "ext":
                        params[pkey] = str(pval)
                    else:
                        num = _scrub_number(pval)
                        if num is None:
                            dropped.append(f"oracles.{name}.{pkey}")
                        else:
                            params[pkey] = num
                if params:
                    clean_oracles[name] = params
            out["oracles"] = clean_oracles

        elif key == "semantic_hints":
            if isinstance(value, list):
                out["semantic_hints"] = [str(x) for x in value]
            else:
                dropped.append("semantic_hints")

        elif key in ("inherit", "name"):
            out[key] = value

    return {"data": out, "dropped": dropped, "pending": pending}


def merge_with_skeleton(draft: dict, skeleton: dict) -> dict:
    """把 AI 的判据部分合到确定性骨架上。

    骨架优先于 AI：型号、host、mask 位这些以 profile_gen 的结果为准，
    AI 只能在骨架上补 criterion_mapping / oracles / semantic_hints。
    """
    base = copy.deepcopy(skeleton or {})
    clean = sanitize(draft)
    data = clean["data"]

    base["name"] = base.get("name") or data.get("name") or "draft"
    if "criterion_mapping" in data and data["criterion_mapping"]:
        base["criterion_mapping"] = data["criterion_mapping"]
    if "oracles" in data and data["oracles"]:
        base["oracles"] = data["oracles"]
    if "semantic_hints" in data:
        base["semantic_hints"] = data["semantic_hints"]

    pending = list(base.get("pending_fields") or [])
    for path in clean["pending"]:
        if path not in pending:
            pending.append(path)
    base["pending_fields"] = pending
    return base


def build_prompt(description: str = "", files: Iterable[str] = (),
                 case_summary: Optional[dict] = None,
                 skeleton_hint: Optional[dict] = None) -> str:
    """拼用户消息。资料越具体，AI 越不容易乱编。"""
    parts: list[str] = []
    if description.strip():
        parts.append(f"项目说明：\n{description.strip()}")
    names = [str(f) for f in files or [] if str(f).strip()]
    if names:
        parts.append("参考资料文件名（内容未提供，不要凭空推断里面有什么）：\n"
                     + "\n".join(f"- {n}" for n in names))
    if case_summary:
        counts = case_summary.get("case_counts") or {}
        parts.append(
            "用例库判据统计（这些类型确实出现在用例里）：\n"
            + "\n".join(f"- {k}: {v} 条" for k, v in sorted(counts.items()))
            + f"\n共 {case_summary.get('total_cases', 0)} 条用例"
        )
    if skeleton_hint:
        comp = skeleton_hint.get("components") or {}
        known = {k: v for k, v in comp.items() if v}
        if known:
            parts.append("已从平台 JSON 识别出的硬件（以它为准）：\n"
                         + json.dumps(known, ensure_ascii=False, indent=2))
    if not parts:
        parts.append("没有提供任何资料。请只输出空草稿 {}，不要编造配置。")
    parts.append("请按要求输出 JSON。")
    return "\n\n".join(parts)


def validate_draft_payload(content: dict, rel_name: str) -> dict:
    """写盘前的最后一道：临时渲染成 YAML 再走正式校验器。

    不落盘也能校验：validate_file 读的是磁盘文件，所以这里写到临时路径、
    校验、再删掉。有 error 就不返回 ok。
    """
    import os
    import tempfile

    import yaml

    data = profile_gen.strip_pending_fields(content)
    fd, tmp_path = tempfile.mkstemp(suffix=".yaml")
    os.close(fd)
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
        issues = _validate_path(tmp_path)
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    ok = not any(i.get("level") == "error" for i in issues)
    return {"ok": ok, "issues": issues}


def _validate_path(path: str) -> list[dict]:
    """借用 profile_schema 的校验逻辑，但路径是临时文件。"""
    import yaml

    issues: list[dict] = []
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as exc:
        return [{"level": "error", "code": "yaml_syntax",
                 "message": f"YAML 解析失败：{exc}", "path": ""}]
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return [{"level": "error", "code": "top_level_not_mapping",
                 "message": "顶层必须是映射", "path": ""}]
    for key in data:
        if key not in profile_schema.KNOWN_TOP_LEVEL_KEYS:
            issues.append({"level": "warning", "code": "unknown_top_level_key",
                           "message": f"未识别的顶层键 {key!r}", "path": key})
    profile_schema._validate_criterion_mapping(data.get("criterion_mapping"), issues, "projects")
    profile_schema._validate_oracles(data.get("oracles"), issues)
    if "name" in data and not isinstance(data.get("name"), str):
        issues.append({"level": "error", "code": "name_not_string",
                       "message": "name 必须是字符串", "path": "name"})
    return issues


def summarize_result(draft: dict, clean: dict, ai_meta: Optional[dict] = None) -> dict:
    """给前端的统一结果：草稿 + 待填 + 被丢弃 + AI 来源，便于解释"为什么少了几个键"。"""
    return {
        "draft_data": draft,
        "pending_fields": draft.get("pending_fields") or [],
        "dropped_keys": clean.get("dropped") or [],
        "ai": ai_meta or {},
    }
