"""P0 数据契约：统一项目（scope / trace_policy / unit / integration / links / aliases）。

本模块只放常量、默认值构造和纯校验函数，**不读写磁盘**。
P1 的 creator_store / link_store / id_chain 从这里取规则，避免多处各写一套。
"""
from __future__ import annotations

import re

STAGES = ("swe1", "swe2", "swe3", "swe4", "swe5", "swe6")
STAGE_ENTRIES = ("project", "standalone")
TRACE_POLICIES = ("loose", "strict")

LINK_NODE_TYPES = (
    "swe1_req", "swe2_arch", "swe3_detail",
    "swe4_case", "swe5_case", "swe6_case",
)
CASE_NODE_TYPES = ("swe4_case", "swe5_case", "swe6_case")
LINK_RELATIONS = ("tests", "relates")
LINK_SOURCES = ("manual", "auto", "import")

_LINK_ID_RE = re.compile(r"^l_[0-9a-f]{8}$")


# ---- 默认值 ----

def default_scope() -> dict:
    """新项目默认六阶段全部启用。"""
    return {stage: {"enabled": True, "entry": "project"} for stage in STAGES}


def default_unit() -> dict:
    return {"enabled": False, "test_root": ""}


def default_integration() -> dict:
    return {"enabled": False, "test_root": ""}


def default_unified_fields() -> dict:
    """统一项目新增的顶层字段默认值（供 P1 读时迁移/新建复用）。"""
    return {
        "trace_policy": "loose",
        "scope": default_scope(),
        "unit": default_unit(),
        "integration": default_integration(),
        "id_aliases": [],
    }


# ---- scope ----

def normalize_scope(raw, *, legacy_infer: bool = False) -> dict:
    """归一化 scope。

    legacy_infer=True（旧项目）：缺失阶段视为 disabled，避免老项目列表冒出空白阶段；
    legacy_infer=False（新项目/显式 scope）：缺失阶段视为 enabled。
    """
    src = raw if isinstance(raw, dict) else {}
    out: dict = {}
    for stage in STAGES:
        item = src.get(stage)
        item = item if isinstance(item, dict) else {}
        if "enabled" in item:
            enabled = bool(item.get("enabled"))
        else:
            enabled = not legacy_infer
        entry = item.get("entry")
        if entry not in STAGE_ENTRIES:
            entry = "project"
        out[stage] = {"enabled": enabled, "entry": entry}
    return out


def validate_scope(scope) -> list[str]:
    errors: list[str] = []
    if not isinstance(scope, dict):
        return ["scope 必须是对象"]
    for key in scope:
        if key not in STAGES:
            errors.append(f"scope 含未知阶段: {key}")
    for stage in STAGES:
        item = scope.get(stage)
        if not isinstance(item, dict):
            errors.append(f"scope.{stage} 必须是对象")
            continue
        if not isinstance(item.get("enabled"), bool):
            errors.append(f"scope.{stage}.enabled 必须是布尔值")
        entry = item.get("entry", "project")
        if entry not in STAGE_ENTRIES:
            errors.append(f"scope.{stage}.entry 必须是 {'/'.join(STAGE_ENTRIES)}")
    return errors


# ---- trace_policy ----

def normalize_trace_policy(value) -> str:
    return "strict" if value == "strict" else "loose"


def validate_trace_policy(value) -> list[str]:
    if value in TRACE_POLICIES:
        return []
    return [f"trace_policy 必须是 {'/'.join(TRACE_POLICIES)}"]


# ---- unit / integration 绑定 ----

def normalize_binding(raw) -> dict:
    src = raw if isinstance(raw, dict) else {}
    enabled = src.get("enabled")
    test_root = src.get("test_root")
    test_root = test_root.strip() if isinstance(test_root, str) else ""
    enabled = bool(enabled) if isinstance(enabled, bool) else bool(test_root)
    if not test_root:
        enabled = False
    out = {"enabled": enabled, "test_root": test_root}
    # 保留附加字段（如用例清单等扩展信息），避免读时迁移丢失数据
    for k, v in src.items():
        if k not in out:
            out[k] = v
    return out


def validate_binding(binding) -> list[str]:
    errors: list[str] = []
    if not isinstance(binding, dict):
        return ["绑定配置必须是对象"]
    enabled = binding.get("enabled")
    test_root = binding.get("test_root", "")
    if not isinstance(enabled, bool):
        errors.append("enabled 必须是布尔值")
    if not isinstance(test_root, str):
        errors.append("test_root 必须是字符串")
        test_root = ""
    if enabled is True and not test_root.strip():
        errors.append("enabled=true 时 test_root 不能为空")
    return errors


# ---- id_aliases ----

def normalize_id_aliases(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        alias = str(item.get("alias") or "").strip()
        target = str(item.get("id") or "").strip()
        if alias and target:
            out.append({"alias": alias, "id": target})
    return out


def validate_id_aliases(raw) -> list[str]:
    errors: list[str] = []
    if not isinstance(raw, list):
        return ["id_aliases 必须是数组"]
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            errors.append(f"id_aliases[{idx}] 必须是对象")
            continue
        alias = str(item.get("alias") or "").strip()
        target = str(item.get("id") or "").strip()
        if not alias or not target:
            errors.append(f"id_aliases[{idx}] 缺少 alias 或 id")
            continue
        if alias in seen:
            errors.append(f"id_aliases 重复 alias: {alias}")
        seen.add(alias)
    return errors


# ---- links ----

_LINK_REQUIRED = ("id", "from_type", "from_id", "to_type", "to_id",
                  "relation", "source")


def validate_link(link) -> list[str]:
    errors: list[str] = []
    if not isinstance(link, dict):
        return ["link 必须是对象"]
    for key in _LINK_REQUIRED:
        if key not in link:
            errors.append(f"link 缺少字段: {key}")
    lid = link.get("id")
    if lid is not None and not (isinstance(lid, str) and _LINK_ID_RE.match(lid)):
        errors.append("link.id 必须是 l_ + 8 位十六进制")
    from_type = link.get("from_type")
    to_type = link.get("to_type")
    if from_type is not None and from_type not in LINK_NODE_TYPES:
        errors.append(f"非法 from_type: {from_type}")
    if to_type is not None and to_type not in LINK_NODE_TYPES:
        errors.append(f"非法 to_type: {to_type}")
    if link.get("relation") is not None and link.get("relation") not in LINK_RELATIONS:
        errors.append(f"非法 relation: {link.get('relation')}")
    if link.get("source") is not None and link.get("source") not in LINK_SOURCES:
        errors.append(f"非法 source: {link.get('source')}")
    from_id = link.get("from_id")
    to_id = link.get("to_id")
    if from_id is not None and not str(from_id).strip():
        errors.append("from_id 不能为空")
    if to_id is not None and not str(to_id).strip():
        errors.append("to_id 不能为空")
    if from_type in CASE_NODE_TYPES:
        cv = link.get("case_version")
        if not isinstance(cv, str) or not cv.strip():
            errors.append("用例类节点必须带 case_version")
    if (from_type, from_id) == (to_type, to_id) and from_id:
        errors.append("from 与 to 不能是同一个节点")
    return errors


# ---- 项目能力判定（取代 project_type 做能力判断） ----

def _has_aspice_content(aspice: dict) -> bool:
    if aspice.get("project_code"):
        return True
    swe1 = aspice.get("swe1") or {}
    swe2 = aspice.get("swe2") or {}
    return bool(
        swe1.get("requirements") or swe1.get("topology")
        or swe1.get("kpi") or swe1.get("risks")
        or swe2.get("mappings")
    )


def _scope_enables(project: dict, stage: str) -> bool:
    """显式 scope 中该阶段是否启用；没有 scope 或该阶段缺失按未启用处理。"""
    raw = project.get("scope")
    if not isinstance(raw, dict) or not raw:
        return False
    scope = normalize_scope(raw, legacy_infer=True)
    return bool((scope.get(stage) or {}).get("enabled"))


def project_capabilities(project: dict) -> set[str]:
    """按数据块与阶段启用范围判断项目具备哪些模块能力（不依赖 project_type 过滤）。"""
    caps: set[str] = set()
    if not isinstance(project, dict):
        return caps
    ptype = project.get("project_type")
    aspice = project.get("aspice")
    if isinstance(aspice, dict):
        if ptype in ("aspice", "unified") or _has_aspice_content(aspice):
            caps.add("aspice")
    # 旧项目可能没有 test 块：只要 scope 启用了 SWE.6 阶段，就具备 test 能力
    # （工作台按 scope 展示 SWE.6 入口，能力判定需与之一致）
    if (isinstance(project.get("test"), dict) or ptype == "test"
            or _scope_enables(project, "swe6")):
        caps.add("test")
    if isinstance(project.get("unit"), dict):
        caps.add("unit")
    if isinstance(project.get("integration"), dict):
        caps.add("integration")
    return caps
