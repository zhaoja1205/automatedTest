"""
ASPICE ID 编号规则 — 四级 ID 派生。

依据 Pangu_ASPICE ID编号规则V1.0：
  OR:      {项目代号}_{序号}              如 Pangu_001
  SWE.1:   {OR}-R{序号}                   如 Pangu_001-R001
  SWE.2:   {SWE.1}-A{序号}                如 Pangu_001-R001-A001
  SWE.3:   {SWE.2}-D{序号}                如 Pangu_001-R001-A001-D001
  SWE.4:   {SWE.3模块ID}-F{函数序号}.{用例序号}
  SWE.5:   {分类}_{序号}（表里对应 SWE.2 的 A-ID）
  SWE.6:   {分类}_{序号}（表里对应 SWE.1 的 R-ID）

项目代号大小写不限，原样使用（不转换大小写）。
序号统一 3 位零填充。
"""


def derive_or(project_code: str, seq: int) -> str:
    """OR ID：项目代号 + 序号。"""
    return f"{project_code}_{seq:03d}"


def derive_req(or_id: str, r_seq: int) -> str:
    """SWE.1 需求 ID：OR + -R + 序号。"""
    return f"{or_id}-R{r_seq:03d}"


def derive_arch(req_id: str, a_seq: int) -> str:
    """SWE.2 架构 ID：SWE.1 + -A + 序号。"""
    return f"{req_id}-A{a_seq:03d}"


def derive_detail(arch_id: str, d_seq: int) -> str:
    """SWE.3 详设 ID：SWE.2 + -D + 序号。"""
    return f"{arch_id}-D{d_seq:03d}"


def derive_unit_test(detail_module_id: str, func_seq: int, case_seq: int) -> str:
    """SWE.4 单元测试 ID：SWE.3 模块 ID + -F + 函数序号 + .用例序号。"""
    return f"{detail_module_id}-F{func_seq:02d}.{case_seq:02d}"


def derive_integration_id(arch_id: str, seq: int) -> str:
    """SWE.5 集成测试 ID：SWE.2 架构 ID + -I + 序号。"""
    return f"{arch_id}-I{seq:03d}"


def derive_sw_test_id(req_id: str, seq: int) -> str:
    """SWE.6 软件测试 ID：SWE.1 需求 ID + -T + 序号。"""
    return f"{req_id}-T{seq:03d}"


# ---- 上游缺失时的降级编号（同一项目内序号递增，不依赖上游 ID） ----

def derive_degraded_unit_test_id(project_code: str, func_seq: int, case_seq: int) -> str:
    """SWE.4 降级 ID：{项目代号}-F{函数序号}.{用例序号}。"""
    return f"{project_code}-F{func_seq:02d}.{case_seq:02d}"


def derive_degraded_integration_id(project_code: str, seq: int) -> str:
    """SWE.5 降级 ID：{项目代号}-I{序号}。"""
    return f"{project_code}-I{seq:03d}"


def derive_degraded_sw_test_id(project_code: str, seq: int) -> str:
    """SWE.6 降级 ID：{项目代号}-T{序号}。"""
    return f"{project_code}-T{seq:03d}"


def _max_tail_seq(ids: list[str], marker: str) -> int:
    """从一组 ID 里找形如 `{...}{marker}{序号}` 的最大序号（支持 3 位或 2 位）。"""
    import re
    pat = re.compile(rf"{re.escape(marker)}(\d+)(?:\.(\d+))?$")
    max_seq = 0
    for raw in ids or []:
        if not isinstance(raw, str):
            continue
        m = pat.search(raw)
        if m:
            val = int(m.group(1))
            if val > max_seq:
                max_seq = val
    return max_seq


def next_integration_seq(existing: list[str] | list[dict]) -> int:
    """下一个 SWE.5 I 序号（existing 可为 ID 字符串列表或含 id/swe5_id 的字典列表）。"""
    ids = []
    for item in existing or []:
        if isinstance(item, dict):
            ids.append(item.get("swe5_id") or item.get("id") or item.get("integration_id") or "")
        else:
            ids.append(item)
    return _max_tail_seq(ids, "-I") + 1


def next_sw_test_seq(existing: list[str] | list[dict]) -> int:
    """下一个 SWE.6 T 序号（existing 可为 ID 字符串列表或含 case_id 的字典列表）。"""
    ids = []
    for item in existing or []:
        if isinstance(item, dict):
            ids.append(item.get("sw_test_id") or item.get("case_id") or item.get("id") or "")
        else:
            ids.append(item)
    return _max_tail_seq(ids, "-T") + 1


# ---- 别名校验与解析（上游补齐后旧降级 ID 保留为别名，不重编已有编号） ----

def resolve_id(project: dict, raw_id: str) -> str:
    """按项目 id_aliases 把别名解析成正式 ID；找不到原样返回。"""
    if not isinstance(raw_id, str) or not raw_id:
        return raw_id
    aliases = (project or {}).get("id_aliases")
    if not isinstance(aliases, list):
        return raw_id
    for item in aliases:
        if not isinstance(item, dict):
            continue
        if item.get("alias") == raw_id and item.get("id"):
            return str(item["id"])
    return raw_id


def register_alias(project: dict, alias: str, target_id: str) -> bool:
    """登记别名（幂等）。alias 已存在且指向同一目标时返回 False；冲突抛 ValueError。"""
    alias = str(alias or "").strip()
    target_id = str(target_id or "").strip()
    if not alias or not target_id or alias == target_id:
        return False
    aliases = project.setdefault("id_aliases", [])
    if not isinstance(aliases, list):
        aliases = []
        project["id_aliases"] = aliases
    for item in aliases:
        if isinstance(item, dict) and item.get("alias") == alias:
            if item.get("id") == target_id:
                return False
            raise ValueError(f"别名 {alias} 已指向 {item.get('id')}")
    aliases.append({"alias": alias, "id": target_id})
    return True



def parse_or_id(or_id: str) -> tuple[str, int]:
    """解析 OR ID 为 (项目代号, 序号)。如 Pangu_001 → ('Pangu', 1)。"""
    idx = or_id.rfind("_")
    if idx < 0:
        return or_id, 0
    code = or_id[:idx]
    seq = int(or_id[idx + 1:])
    return code, seq


def parse_req_id(req_id: str) -> tuple[str, int]:
    """解析 SWE.1 需求 ID 为 (OR ID, R 序号)。如 Pangu_001-R001 → ('Pangu_001', 1)。"""
    idx = req_id.rfind("-R")
    if idx < 0:
        return req_id, 0
    or_id = req_id[:idx]
    r_seq = int(req_id[idx + 2:])
    return or_id, r_seq


_NO_ID_PLACEHOLDERS = {"", "NA", "N/A", "NONE", "-"}


def has_req_id(req_id) -> bool:
    """需求是否带正式 SWE.1 ID。

    回灌的客户原始需求大量行 or_id/req_id 都是 NA，这类行要等 SWE.1 阶段
    人工补 ID；SWE.2 只对有 ID 的需求生成映射，避免 `NA-A001` 顺着
    ID 链污染后续章节。
    """
    return str(req_id or "").strip().upper() not in _NO_ID_PLACEHOLDERS


def parse_arch_id(arch_id: str) -> tuple[str, int]:
    """解析 SWE.2 架构 ID 为 (SWE.1 ID, A 序号)。如 Pangu_001-R001-A001 → ('Pangu_001-R001', 1)。"""
    idx = arch_id.rfind("-A")
    if idx < 0:
        return arch_id, 0
    req_id = arch_id[:idx]
    a_seq = int(arch_id[idx + 2:])
    return req_id, a_seq


def next_or_seq(existing: list[dict]) -> int:
    """根据已有需求项列表计算下一个 OR 序号（从 1 起）。"""
    max_seq = 0
    for item in existing:
        or_id = item.get("or_id", "")
        _, seq = parse_or_id(or_id)
        if seq > max_seq:
            max_seq = seq
    return max_seq + 1


def next_req_seq(existing: list[dict]) -> int:
    """根据已有需求项列表计算下一个 R 序号。"""
    max_seq = 0
    for item in existing:
        req_id = item.get("req_id", "")
        _, seq = parse_req_id(req_id)
        if seq > max_seq:
            max_seq = seq
    return max_seq + 1


def next_arch_seq(existing: list[dict], req_id: str) -> int:
    """对同一 req_id，计算下一个 A 序号。"""
    max_seq = 0
    for item in existing:
        if item.get("swe1_id") != req_id:
            continue
        arch_id = item.get("swe2_id", "")
        _, seq = parse_arch_id(arch_id)
        if seq > max_seq:
            max_seq = seq
    return max_seq + 1
