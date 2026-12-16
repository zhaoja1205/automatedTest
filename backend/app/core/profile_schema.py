"""Profile 只读校验（Phase 0）。

职责：
- 枚举 runtime/profiles 下三层 YAML
- 对单个 profile 文件做结构化校验，问题分 error / warning
- 按 defaults → boards → projects 深合并，输出每个键的来源，便于前端预览

校验只读，不写文件、不改行为；非法配置仍然由 test_profile.load_profile
静默回落 defaults，这里只是把"为什么回落"显式暴露出来。
"""
from __future__ import annotations

import os
import re
from typing import Any, Optional

import yaml

from app.core.test_profile import PROFILES_DIR, _deep_merge, _read_yaml

# 已知 Oracle 名；与 defaults.yaml 及 ExpectedResultParser 的内置判据保持一致
KNOWN_ORACLES = ("keyword", "absent", "return_code", "file", "duration", "loop", "numeric")

# 已知判据类型；未登记的判据类型只警告，调用方仍走旧逻辑
KNOWN_CRITERION_TYPES = (
    "log_keyword_present",
    "log_keyword_absent",
    "return_code_zero",
    "file_exists_yuv",
    "long_run_no_error",
    "loop_no_error",
    "numeric_fps",
)

# 已知顶层键；未知键只警告（前向兼容）
KNOWN_TOP_LEVEL_KEYS = (
    "inherit",
    "name",
    "board",
    "criterion_mapping",
    "oracles",
    "semantic_hints",
    # 以下只在板卡层有意义，来自软件测试 skill 的 board_profile.yaml 参考格式
    "middle",
    "components",
    "usable_mask_positions",
    "mask_positions",
    "sensors",
    "paths",
)

LAYERS = ("defaults", "projects", "boards")

_REL_PATH_RE = re.compile(r"^(?:defaults\.yaml|(?:projects|boards)/[A-Za-z0-9_.\-]+\.yaml)$")


def _issue(level: str, code: str, message: str, path: str = "") -> dict:
    return {"level": level, "code": code, "message": message, "path": path}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _normalize_rel(rel: str) -> str:
    """接受 "projects/chery.yaml" / "projects/chery" / "defaults.yaml"。

    拒绝绝对路径、反斜杠与任何 `..`，避免越过 PROFILES_DIR。
    """
    rel = (rel or "").strip().replace("\\", "/")
    if not rel or os.path.isabs(rel):
        raise ValueError(f"非法 profile 路径: {rel!r}")
    if os.pardir in rel.split("/"):
        raise ValueError(f"非法 profile 路径: {rel!r}")
    if "/" not in rel:
        if rel == "defaults" or rel == "defaults.yaml":
            return "defaults.yaml"
        raise ValueError(f"未知 profile 层: {rel!r}")
    layer, name = rel.split("/", 1)
    if layer not in LAYERS or layer == "defaults":
        raise ValueError(f"未知 profile 层: {layer!r}")
    if not name.endswith(".yaml"):
        name = name + ".yaml"
    rel = f"{layer}/{name}"
    if not _REL_PATH_RE.match(rel):
        raise ValueError(f"非法 profile 路径: {rel!r}")
    return rel


def _abs_path(rel: str) -> str:
    return os.path.join(PROFILES_DIR, *_normalize_rel(rel).split("/"))


def _layer_of(rel: str) -> str:
    return "defaults" if "/" not in rel else rel.split("/", 1)[0]


def list_profiles() -> dict:
    """枚举三层 profile。以 `_` 或 `.` 开头的文件、非 .yaml 与子目录都忽略。"""
    result = {"defaults": None, "projects": [], "boards": []}
    if not os.path.isdir(PROFILES_DIR):
        return result

    defaults = os.path.join(PROFILES_DIR, "defaults.yaml")
    if os.path.isfile(defaults):
        result["defaults"] = "defaults.yaml"

    for layer in ("projects", "boards"):
        d = os.path.join(PROFILES_DIR, layer)
        if not os.path.isdir(d):
            continue
        for entry in sorted(os.listdir(d)):
            if entry.startswith(("_", ".")) or not entry.endswith(".yaml"):
                continue
            if not os.path.isfile(os.path.join(d, entry)):
                continue
            result[layer].append(f"{layer}/{entry}")
    return result


def _layer_file_exists(ref: str) -> bool:
    """判断 inherit 写法的目标是否存在；兼容 "projects/chery"、"chery" 缩写。"""
    try:
        return os.path.isfile(_abs_path(ref))
    except ValueError:
        pass
    if "/" not in ref:
        for layer in ("projects", "boards"):
            try:
                if os.path.isfile(_abs_path(f"{layer}/{ref}")):
                    return True
            except ValueError:
                return False
    return False


def known_oracles() -> list[str]:
    return list(KNOWN_ORACLES)


def _validate_criterion_mapping(mapping: Any, issues: list[dict], layer: str = "projects") -> None:
    if mapping is None:
        return
    if not isinstance(mapping, dict):
        issues.append(_issue("error", "criterion_mapping_not_mapping",
                             "criterion_mapping 必须是映射", "criterion_mapping"))
        return
    for crit, spec in mapping.items():
        base = f"criterion_mapping.{crit}"
        if crit not in KNOWN_CRITERION_TYPES:
            issues.append(_issue("warning", "unknown_criterion_type",
                                 f"未登记的判据类型 {crit!r}，将走内置解析逻辑", base))
        if not isinstance(spec, dict):
            issues.append(_issue("error", "criterion_spec_not_mapping",
                                 "判据配置必须是映射", base))
            continue
        oracle = spec.get("oracle")
        if oracle is not None and oracle not in KNOWN_ORACLES:
            issues.append(_issue("error", "unknown_oracle",
                                 f"未知 oracle {oracle!r}，可选：{', '.join(KNOWN_ORACLES)}",
                                 f"{base}.oracle"))
        elif oracle is None:
            # 覆盖条目只写部分字段是常态（oracle 继承 defaults）
            level = "error" if layer == "defaults" else "warning"
            issues.append(_issue(level, "missing_oracle",
                                 "缺少 oracle 字段" + ("（可从 defaults 继承）" if level == "warning" else ""),
                                 f"{base}.oracle"))
        if "threshold" in spec:
            threshold = spec["threshold"]
            if not _is_number(threshold):
                issues.append(_issue("error", "threshold_not_number",
                                     "threshold 必须是数字", f"{base}.threshold"))
            elif not (0 <= threshold <= 1):
                issues.append(_issue("error", "threshold_out_of_range",
                                     "threshold 必须在 [0, 1] 之间", f"{base}.threshold"))


def _validate_oracles(oracles: Any, issues: list[dict]) -> None:
    if oracles is None:
        return
    if not isinstance(oracles, dict):
        issues.append(_issue("error", "oracles_not_mapping",
                             "oracles 必须是映射", "oracles"))
        return
    for name, spec in oracles.items():
        base = f"oracles.{name}"
        if not isinstance(spec, dict):
            issues.append(_issue("error", "oracle_params_not_mapping",
                                 "oracle 公共参数必须是映射", base))
            continue
        for key in ("tolerance", "stable_min", "min_seconds", "min_rounds"):
            if key in spec and not _is_number(spec[key]):
                issues.append(_issue("error", "oracle_param_not_number",
                                     f"{key} 必须是数字", f"{base}.{key}"))


def validate_file(rel: str) -> dict:
    """校验单个 profile 文件。

    返回 {"ok", "layer", "name", "issues", "data"}；ok 只看有无 error 级问题。
    文件不存在 → FileNotFoundError；路径非法 → ValueError。
    """
    rel = _normalize_rel(rel)
    path = _abs_path(rel)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"profile 不存在: {rel}")

    issues: list[dict] = []
    layer = _layer_of(rel)

    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as exc:
        msg = str(exc) if not isinstance(exc, yaml.YAMLError) else str(exc).splitlines()[0]
        issues.append(_issue("error", "yaml_syntax", f"YAML 解析失败：{msg}"))
        return {"ok": False, "layer": layer, "name": "", "issues": issues, "data": None}

    if data is None:
        data = {}
    if not isinstance(data, dict):
        issues.append(_issue("error", "top_level_not_mapping",
                             "顶层必须是映射（键值对）"))
        return {"ok": False, "layer": layer, "name": "", "issues": issues, "data": None}

    for key in data:
        if key not in KNOWN_TOP_LEVEL_KEYS:
            issues.append(_issue("warning", "unknown_top_level_key",
                                 f"未识别的顶层键 {key!r}（前向兼容，不阻断）", key))

    if "name" in data and not isinstance(data["name"], str):
        issues.append(_issue("error", "name_not_string", "name 必须是字符串", "name"))

    inherit = data.get("inherit")
    if inherit is not None:
        if not isinstance(inherit, str):
            issues.append(_issue("error", "inherit_not_string", "inherit 必须是字符串", "inherit"))
        elif inherit.strip() != "defaults":
            # "defaults" 是内建层名，不是文件；其余写法必须是能定位到的层文件
            if not _layer_file_exists(inherit):
                issues.append(_issue("warning", "inherit_target_missing",
                                     f"inherit 目标不存在：{inherit}，将直接基于 defaults",
                                     "inherit"))

    board = data.get("board")
    if board is not None and layer == "boards":
        # 板卡层的 board 段是连接配置本身（host/password/...），不是层引用
        if not isinstance(board, dict):
            issues.append(_issue("error", "board_not_mapping",
                                 "板卡层的 board 段必须是映射", "board"))
        else:
            host, _ = _split_host(_pick(board.get("host")))
            if host == "":
                issues.append(_issue("warning", "board_host_missing",
                                     "board.host 未填写，连接时将回落到 SSH 配置", "board.host"))
    elif board is not None:
        if not isinstance(board, str):
            issues.append(_issue("error", "board_not_string", "board 必须是字符串", "board"))
        else:
            try:
                board_rel = _normalize_rel(board)
            except ValueError:
                board_rel = ""
            if not board_rel or not os.path.isfile(_abs_path(board_rel)):
                issues.append(_issue("warning", "board_target_missing",
                                     f"引用的板卡 profile 不存在：{board}", "board"))

    _validate_criterion_mapping(data.get("criterion_mapping"), issues, layer)
    _validate_oracles(data.get("oracles"), issues)

    hints = data.get("semantic_hints")
    if hints is not None and not isinstance(hints, list):
        issues.append(_issue("error", "semantic_hints_not_list",
                             "semantic_hints 必须是列表", "semantic_hints"))

    ok = not any(i["level"] == "error" for i in issues)
    return {"ok": ok, "layer": layer, "name": str(data.get("name") or ""), "issues": issues, "data": data}


def _flatten(prefix: str, value: Any, out: dict) -> None:
    if isinstance(value, dict) and value:
        for key, val in value.items():
            _flatten(f"{prefix}.{key}" if prefix else str(key), val, out)
    else:
        out[prefix] = value


def resolve_preview(project_profile: str = "", board: str = "") -> dict:
    """合并预览：defaults → boards/<board> → project。

    board 为空时从项目文件读 board 字段。非法层不阻断整条链，记入 skipped。
    返回 {"layers", "merged", "origins", "skipped"}，origins 以叶子键路径索引。
    """
    layers: list[str] = []
    skipped: list[dict] = []
    merged: dict = {}
    origins: dict = {}

    def _apply(rel: str) -> Optional[dict]:
        try:
            data = _read_yaml(_abs_path(rel))
        except ValueError as exc:
            skipped.append({"path": rel, "reason": str(exc)})
            return None
        if not isinstance(data, dict) or not data:
            skipped.append({"path": rel, "reason": "文件缺失或内容不是映射"})
            return None
        layers.append(rel)
        return data

    base = _apply("defaults.yaml")
    merged = _deep_merge({}, base or {})
    if base:
        _flatten("", merged, origins)
        origins = {k: "defaults.yaml" for k in origins}

    project_rel = ""
    if project_profile:
        try:
            project_rel = _normalize_rel(project_profile)
        except ValueError as exc:
            skipped.append({"path": project_profile, "reason": str(exc)})
            raise

    board_rel = board
    if not board_rel and project_rel:
        proj_data = _read_yaml(_abs_path(project_rel))
        if isinstance(proj_data, dict):
            board_rel = proj_data.get("board") or ""

    for rel in (board_rel, project_rel):
        if not rel:
            continue
        data = _apply(rel)
        if data is None:
            continue
        layer_flat: dict = {}
        _flatten("", data, layer_flat)
        merged = _deep_merge(merged, data)
        for key in layer_flat:
            origins[key] = rel

    # 合并后仍存在的键，其来源以最深一层为准（清理被整体替换的旧路径）
    final_flat: dict = {}
    _flatten("", merged, final_flat)
    origins = {k: origins.get(k, "defaults.yaml") for k in final_flat}
    # 只保留来自本次实际生效层的键
    for key, rel in list(origins.items()):
        if rel not in layers:
            origins[key] = layers[-1] if layers else "defaults.yaml"

    return {"layers": layers, "merged": merged, "origins": origins, "skipped": skipped}


def project_profile_ref(project: dict) -> str:
    """从项目外壳读 test.profile；aspice/creator 项目没有 test 块时返回空串。"""
    test_block = (project or {}).get("test") or {}
    ref = test_block.get("profile") or ""
    return ref if isinstance(ref, str) else ""


def project_criteria_ref(project: dict) -> dict | str:
    """项目实际生效的判据配置引用，供 load_profile 直接消费。

    - 项目 ``test.criteria`` 是非空 dict（界面表单填的那份）时，返回该 dict，
      此时 ``test.profile`` 文件引用被忽略 —— 一份配置只有一个真相来源
    - 否则回落到 ``test.profile`` 字符串（既有的文件层写法），空则 defaults
    """
    test_block = (project or {}).get("test") or {}
    criteria = test_block.get("criteria")
    if isinstance(criteria, dict) and criteria:
        return dict(criteria)
    ref = test_block.get("profile") or ""
    return ref if isinstance(ref, str) else ""


# ---------- 板卡凭据 ----------

def _split_host(host: str) -> tuple[str, str]:
    """'nvidia@1.2.3.4' → ('1.2.3.4', 'nvidia')；无 @ 时用户名为空。"""
    host = (host or "").strip()
    if "@" in host:
        user, _, addr = host.partition("@")
        return addr.strip(), user.strip()
    return host, ""


def _to_int(value: Any, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _pick(v: Any) -> str:
    """去掉首尾空白；空串 / None 视为"未配置"。"""
    return str(v).strip() if v is not None else ""


def resolve_board_credentials(board: dict, ssh_config: Any = None) -> dict:
    """合并板卡 profile 与 SSH 配置，得到实际连接要用的主机与凭据。

    规则（评审结论 #2）：
    - 板端：password 明文优先，为空则回落 SSH 配置里的 password；
            host 优先取板卡 board.host（含 user@），为空则用 SSH 配置的 host/username。
    - 跳板机：middle.password 为空则回落 SSH 配置的 jump_password。
            板卡没写 middle 段时，若 SSH 配置处于 jump 模式则沿用其 jump_* 字段。
    每个字段都带 *_source（board / ssh / default），便于前端显示"用的是谁的配置"。

    只返回结构化结果，不改执行路径（执行器接入见 Phase 2/3）。
    """
    board = board or {}
    b = board.get("board") if isinstance(board.get("board"), dict) else {}
    ssh = ssh_config

    def _ssh_attr(name: str, default: Any = "") -> Any:
        if ssh is None:
            return default
        if isinstance(ssh, dict):
            return ssh.get(name, default)
        return getattr(ssh, name, default)

    host, user = _split_host(_pick(b.get("host")))
    if host:
        host_source = "board"
        username = user or _pick(_ssh_attr("username"))
        port = _to_int(b.get("port"), 22)
        port_source = "board" if b.get("port") is not None else "default"
    else:
        host = _pick(_ssh_attr("host"))
        host_source = "ssh" if host else "default"
        username = _pick(_ssh_attr("username"))
        port = _to_int(_ssh_attr("port", 22), 22)
        port_source = "ssh" if _ssh_attr("port") is not None else "default"

    password = _pick(b.get("password"))
    if password:
        password_source = "board"
    else:
        password = _pick(_ssh_attr("password"))
        password_source = "ssh" if password else "default"

    middle = board.get("middle") if isinstance(board.get("middle"), dict) else {}
    use_middle = bool(middle.get("use_middle"))
    ssh_login_mode = _pick(_ssh_attr("login_mode", "direct")) or "direct"
    if not use_middle and ssh_login_mode == "jump":
        use_middle = True

    middle_cred = None
    if use_middle:
        m_host = _pick(middle.get("host"))
        m_user = _pick(middle.get("user"))
        m_port = middle.get("port")
        m_pw = _pick(middle.get("password"))

        m_host_source = "board" if m_host else ""
        if not m_host:
            m_host = _pick(_ssh_attr("jump_host"))
            m_host_source = "ssh" if m_host else "default"
        if not m_user:
            m_user = _pick(_ssh_attr("jump_username"))
        if m_port is None or _pick(m_port) == "":
            m_port = _ssh_attr("jump_port", 22)
        m_port = _to_int(m_port, 22)

        if m_pw:
            m_pw_source = "board"
        else:
            m_pw = _pick(_ssh_attr("jump_password"))
            m_pw_source = "ssh" if m_pw else "default"

        middle_cred = {
            "host": m_host,
            "host_source": m_host_source,
            "port": m_port,
            "username": m_user,
            "password": m_pw,
            "password_source": m_pw_source,
            "dir": _pick(middle.get("dir")),
            "txt_dir": _pick(middle.get("txt_dir")),
        }

    return {
        "host": host,
        "host_source": host_source,
        "port": port,
        "port_source": port_source,
        "username": username,
        "password": password,
        "password_source": password_source,
        "board_name": _pick(b.get("name")) or _pick(board.get("name")),
        "board_type": _pick(b.get("board_type")) or "linux",
        "workdir": _pick(b.get("workdir")),
        "platform_config": _pick(b.get("platform_config")),
        "board": dict(b),
        "middle_feature_enabled": use_middle,
        "middle": middle_cred,
    }


# ---------- 导入参考格式的板卡 yaml ----------

# 参考 skill 的 board_profile.yaml 用 board: 包裹连接字段，但 components /
# usable_mask_positions / mask_positions 在顶层；拍平的写法则直接是
# host/password/workdir...。两种都接受，统一成我们的 schema。
_BOARD_CONN_KEYS = (
    "name", "host", "port", "password", "workdir", "board_type",
    "platform_config", "user", "username",
)
_TOP_LEVEL_PASSTHROUGH = (
    "middle", "components", "usable_mask_positions", "mask_positions",
    "paths", "sensors", "oracles", "semantic_hints",
)


def normalize_board_profile(data: dict, fallback_name: str = "") -> dict:
    """把参考格式的板卡 yaml 转成我们的 boards/*.yaml 规范格式。"""
    data = dict(data or {})
    inner = data.pop("board", None)
    inner = dict(inner) if isinstance(inner, dict) else {}

    connection: dict = {}
    for key in _BOARD_CONN_KEYS:
        if key in inner:
            connection[key] = inner[key]
        elif key in data:
            connection[key] = data.pop(key)

    # 参考里 middle.port 常写成字符串，统一成 int，免得下游比较出错
    middle = data.get("middle")
    if isinstance(middle, dict):
        middle = dict(middle)
        for key in ("port",):
            if key in middle:
                middle[key] = _to_int(middle[key], 22)
        data["middle"] = middle

    result: dict = {"name": connection.pop("name", "") or fallback_name}
    # 板卡层用 name 标识文件，板卡自身的展示名留在 board.name（与参考格式一致）
    result["board"] = connection
    if result["name"]:
        result["board"]["name"] = result["name"]
    for key in _TOP_LEVEL_PASSTHROUGH:
        if key in data:
            result[key] = data[key]
    # 其它未识别的键原样保留，便于前向兼容
    for key, val in data.items():
        if key not in result:
            result[key] = val
    return result


def import_board_profile(rel: str, content: str, overwrite: bool = False) -> dict:
    """导入参考格式的板卡 profile，落到 boards/<name>.yaml 并校验。

    只允许写 boards 层；路径越界、YAML 语法错、顶层不是映射都抛 ValueError。
    目标已存在且 overwrite=False 时抛 FileExistsError。
    """
    rel = _normalize_rel(rel)
    if _layer_of(rel) != "boards":
        raise ValueError(f"只能导入到 boards 层: {rel}")

    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML 解析失败：{str(exc).splitlines()[0]}")
    if not isinstance(data, dict):
        raise ValueError("板卡 profile 顶层必须是映射")

    stem = os.path.splitext(os.path.basename(rel))[0]
    normalized = normalize_board_profile(data, fallback_name=stem)

    path = _abs_path(rel)
    if os.path.isfile(path) and not overwrite:
        raise FileExistsError(f"已存在同名板卡 profile：{rel}（如需覆盖请确认）")
    existed = os.path.isfile(path)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(normalized, f, allow_unicode=True, sort_keys=False)

    validation = validate_file(rel)
    return {
        "path": rel,
        "overwritten": existed,
        "validation": validation,
        "data": normalized,
    }
