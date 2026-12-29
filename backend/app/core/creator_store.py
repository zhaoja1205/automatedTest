"""
项目存储 — 基于文件系统的 CRUD（ASPICE / 测试 / 统一项目共用）。

每个项目一个独立目录 runtime/creator_projects/<项目名>/（同名追加序号；
旧项目仍兼容 <project_id>/ 目录）：
- project.json              项目本体数据
- output/                   导出文档与产物
- swe1_sources/             SWE.1 需求源文件
- swe3/                     SWE.3 工程代码 / 扫描缓存
- test_cases/               测试项目用例（test / unified）
- test_runs/                执行历史 history.db + <run_id>/<结果 Excel>（test / unified）
- case_images/              项目用例图片
- case_logs/                项目用例归档日志 / 执行过程日志
- logs/                     项目会话原始用例日志（<session_id>/）
"""
import json
import os
import re
import shutil
from datetime import datetime
from typing import Optional
from uuid import uuid4

from app.core import json_store, project_schema


BASE_DIR = os.path.join("runtime", "creator_projects")

# project_id -> 实际项目目录缓存；key 含 BASE_DIR 绝对路径，测试 monkeypatch BASE_DIR 后互不影响
_PROJECT_DIR_CACHE: dict[tuple[str, str], str] = {}
_INVALID_DIR_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_MAX_DIR_NAME_BYTES = 200


def _valid_project_id(project_id: str) -> bool:
    pid = str(project_id or "").strip()
    if not pid or "/" in pid or "\\" in pid or pid in (".", "..") or os.path.isabs(pid):
        return False
    return True


def _safe_project_folder_name(name: str) -> str:
    """把项目名转换为可用的文件夹名（去掉路径分隔符与非法字符，限制长度）。"""
    text = _INVALID_DIR_CHARS.sub("_", str(name or "").strip())
    text = text.strip().strip(". ")
    while len(text.encode("utf-8")) > _MAX_DIR_NAME_BYTES:
        text = text[:-1]
    text = text.rstrip(". ")
    return text or "未命名项目"


def _is_folder_variant(folder_name: str, base_name: str) -> bool:
    return bool(re.fullmatch(re.escape(base_name) + r" \(\d+\)", folder_name))


def _project_cache_key(project_id: str) -> tuple[str, str]:
    return (os.path.abspath(BASE_DIR), str(project_id or "").strip())


def _remember_project_dir(project_id: str, path: str) -> None:
    pid = str(project_id or "").strip()
    if not pid or not path:
        return
    _PROJECT_DIR_CACHE[_project_cache_key(pid)] = os.path.abspath(path)


def _forget_project_dir(project_id: str) -> None:
    pid = str(project_id or "").strip()
    if not pid:
        return
    key = (os.path.abspath(BASE_DIR), pid)
    _PROJECT_DIR_CACHE.pop(key, None)


def _iter_project_entries() -> list[tuple[str, str]]:
    """扫描 BASE_DIR 下所有含 project.json 的项目目录，返回 (project_id, 目录路径)。"""
    base = BASE_DIR
    if not os.path.isdir(base):
        return []
    out: list[tuple[str, str]] = []
    for folder in sorted(os.listdir(base)):
        path = os.path.join(base, folder)
        if not os.path.isdir(path):
            continue
        pf = os.path.join(path, "project.json")
        if not os.path.isfile(pf):
            continue
        try:
            with open(pf, "r", encoding="utf-8") as f:
                data = json.load(f)
            pid = str(data.get("project_id") or folder).strip() or folder
        except Exception:
            pid = folder
        out.append((pid, path))
    return out


def iter_project_dirs() -> list[tuple[str, str]]:
    """返回全部项目 ``(project_id, 项目目录绝对路径)``（按目录名排序）。"""
    return [(pid, os.path.abspath(path)) for pid, path in _iter_project_entries()]


def _allocate_project_dir(name: str) -> str:
    """按项目名分配唯一目录：优先 <项目名>，重名时追加 `` (2)``、`` (3)`` …。"""
    base_abs = os.path.abspath(BASE_DIR)
    os.makedirs(base_abs, exist_ok=True)
    safe = _safe_project_folder_name(name)
    idx = 1
    while True:
        candidate = safe if idx == 1 else f"{safe} ({idx})"
        path = os.path.join(base_abs, candidate)
        if not os.path.exists(path):
            return path
        idx += 1


def _resolve_project_dir(project_id: str) -> str:
    """按 project_id 定位项目目录（新项目目录名为项目名，旧项目可能是 <project_id>/）。"""
    pid = str(project_id or "").strip()
    if not _valid_project_id(pid):
        return ""
    key = _project_cache_key(pid)
    cached = _PROJECT_DIR_CACHE.get(key)
    if cached:
        if os.path.isdir(cached) and os.path.isfile(os.path.join(cached, "project.json")):
            return cached
        _PROJECT_DIR_CACHE.pop(key, None)
    for entry_pid, path in _iter_project_entries():
        if entry_pid == pid:
            abs_path = os.path.abspath(path)
            _PROJECT_DIR_CACHE[key] = abs_path
            return abs_path
    return ""


def _project_dir(project_id: str) -> str:
    return _resolve_project_dir(project_id) or os.path.join(BASE_DIR, str(project_id or ""))


def _project_file(project_id: str) -> str:
    return os.path.join(_project_dir(project_id), "project.json")


def project_exists(project_id: str) -> bool:
    """项目目录是否存在（仅检查 project.json，不触发读时迁移）。"""
    return bool(_resolve_project_dir(project_id))


def project_dir(project_id: str) -> str:
    """项目根目录：runtime/creator_projects/<项目名>/（兼容旧 <project_id>/）"""
    return _project_dir(project_id)


def output_dir(project_id: str) -> str:
    """项目导出产物目录：<项目目录>/output/"""
    return os.path.join(_project_dir(project_id), "output")


def swe1_sources_dir(project_id: str) -> str:
    """SWE.1 需求源文件目录：<项目目录>/swe1_sources/"""
    return os.path.join(_project_dir(project_id), "swe1_sources")


def swe3_dir(project_id: str) -> str:
    """SWE.3 工程代码 / 扫描缓存目录：<项目目录>/swe3/"""
    return os.path.join(_project_dir(project_id), "swe3")


def test_cases_dir(project_id: str) -> str:
    """测试项目加载的用例目录：<项目目录>/test_cases/"""
    return os.path.join(_project_dir(project_id), "test_cases")


def test_runs_dir(project_id: str) -> str:
    """测试项目执行记录目录：<项目目录>/test_runs/"""
    return os.path.join(_project_dir(project_id), "test_runs")


def history_db_path(project_id: str) -> str:
    """项目执行历史 / 报告数据库：<项目目录>/test_runs/history.db"""
    return os.path.join(test_runs_dir(project_id), "history.db")


def case_images_dir(project_id: str) -> str:
    """项目用例图片根目录：<项目目录>/case_images/"""
    return os.path.join(_project_dir(project_id), "case_images")


def case_logs_dir(project_id: str) -> str:
    """项目用例日志根目录（含归档日志 / 执行日志）：<项目目录>/case_logs/"""
    return os.path.join(_project_dir(project_id), "case_logs")


def project_logs_dir(project_id: str) -> str:
    """项目会话内执行的原始用例日志目录：<项目目录>/logs/"""
    return os.path.join(_project_dir(project_id), "logs")


def ensure_project_dirs(project_id: str) -> None:
    """确保项目目录及项目内通用子目录存在（不创建 test_cases / test_runs）。"""
    for d in (
        _project_dir(project_id),
        output_dir(project_id),
        swe1_sources_dir(project_id),
        swe3_dir(project_id),
        case_images_dir(project_id),
        case_logs_dir(project_id),
        project_logs_dir(project_id),
    ):
        os.makedirs(d, exist_ok=True)


def _ensure_test_dirs(project_id: str) -> None:
    ensure_project_dirs(project_id)
    os.makedirs(test_cases_dir(project_id), exist_ok=True)
    os.makedirs(test_runs_dir(project_id), exist_ok=True)


# ---- CRUD ----

def list_projects(project_type: Optional[str] = None) -> list[dict]:
    """扫描项目目录，返回摘要列表。

    project_type 可选：creator / aspice。历史项目可能没有 project_type，
    通过已有内容和项目名做兼容推断，避免两个入口互相串项目。
    """
    os.makedirs(BASE_DIR, exist_ok=True)
    result = []
    for name, path in _iter_project_entries():
        pf = os.path.join(path, "project.json")
        try:
            with open(pf, "r", encoding="utf-8") as f:
                data = json.load(f)
            inferred_type = _project_type(data)
            if project_type and inferred_type != project_type:
                continue
            result.append({
                "project_id": data.get("project_id", name),
                "name": data.get("name", ""),
                "created_at": data.get("created_at", ""),
                "updated_at": data.get("updated_at", ""),
                "project_type": inferred_type,
            })
        except Exception:
            continue
    return result


def list_all_projects() -> list[dict]:
    """列出全部项目（不过滤 project_type），带统一字段摘要。

    `scope` 对已有 scope 的项目原样归一化；旧项目按数据块推断建议 scope
    （与 scripts/migrate_unify_projects.py 的 plan_project 规则一致），
    读时不会落盘。
    """
    os.makedirs(BASE_DIR, exist_ok=True)
    result = []
    for name, path in _iter_project_entries():
        pf = os.path.join(path, "project.json")
        try:
            with open(pf, "r", encoding="utf-8") as f:
                data = json.load(f)
            inferred_type = _project_type(data)
            scope = _scope_for(data)
            result.append({
                "project_id": data.get("project_id", name),
                "name": data.get("name", ""),
                "created_at": data.get("created_at", ""),
                "updated_at": data.get("updated_at", ""),
                "project_type": data.get("project_type") or inferred_type,
                "inferred_type": inferred_type,
                "project_code": data.get("project_code")
                or (data.get("aspice") or {}).get("project_code", ""),
                "platform": data.get("platform", ""),
                "trace_policy": project_schema.normalize_trace_policy(data.get("trace_policy")),
                "scope": scope,
                # 旧项目文件里可能没有 scope：能力判定用解析后的 scope（与前端展示一致）
                "capabilities": sorted(project_schema.project_capabilities(
                    {**data, "scope": scope})),
            })
        except Exception:
            continue
    return result


def get_project(project_id: str) -> Optional[dict]:
    """读取完整项目数据（含读时迁移：补齐 SWE.2 新增字段）。"""
    pf = _project_file(project_id)
    if not os.path.isfile(pf):
        return None
    with open(pf, "r", encoding="utf-8") as f:
        data = json.load(f)
    return _migrate_project_inplace(data)


def create_project(name: str, project_type: str = "aspice",
                   test: dict | None = None, *, scope: dict | None = None,
                   project_code: str = "", platform: str = "",
                   trace_policy: str = "loose") -> dict:
    """创建空白项目，返回完整项目数据。

    ``test`` 可选：创建时就带上 test 配置（如 ``{"profile": "...", "board": "..."}``）。
    以前调用方传进来的 test 块会被静默丢弃，导致 test.profile 看起来设置成功、
    实际没生效；现在显式合并进默认 test 配置。

    ``project_type="unified"``：统一项目（P1）——一份 project.json 同时带
    aspice 默认结构与 test 外壳，并写入 scope / trace_policy / unit /
    integration / id_aliases 统一字段；``project_code`` 同步写入 aspice.project_code。
    """
    project_id = uuid4().hex[:12]
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    project = {
        "project_id": project_id,
        "project_type": project_type,
        "name": name,
        "created_at": now,
        "updated_at": now,
        "aspice": _default_aspice(),
    }
    if project_type in ("test", "unified"):
        project["test"] = _default_test()
        if isinstance(test, dict):
            project["test"].update({k: v for k, v in test.items() if v is not None})
    if project_type == "unified":
        unified = project_schema.default_unified_fields()
        unified["scope"] = project_schema.normalize_scope(scope, legacy_infer=False)
        unified["trace_policy"] = project_schema.normalize_trace_policy(trace_policy)
        project.update(unified)
        project["project_code"] = (project_code or "").strip()
        project["platform"] = (platform or "").strip()
        if project["project_code"]:
            project["aspice"]["project_code"] = project["project_code"]
    root = _allocate_project_dir(name)
    os.makedirs(root, exist_ok=True)
    _save_in_dir(root, project)
    _remember_project_dir(project_id, root)
    if project_type in ("test", "unified"):
        _ensure_test_dirs(project_id)
    else:
        ensure_project_dirs(project_id)
    return project


def _rename_project_dir(project_id: str, current_root: str, name: str) -> str:
    """项目目录名跟随项目名；旧 <project_id>/ 目录在保存时迁移为项目名。"""
    desired = _safe_project_folder_name(name)
    current_name = os.path.basename(os.path.normpath(current_root))
    if current_name == desired or _is_folder_variant(current_name, desired):
        return current_root
    target = _allocate_project_dir(name)
    try:
        os.rename(current_root, target)
    except OSError:
        return current_root
    abs_target = os.path.abspath(target)
    _remember_project_dir(project_id, abs_target)
    return abs_target


def save_project(project: dict) -> None:
    """保存项目（原子写 + 项目级文件锁）；项目改名时同步重命名项目目录。"""
    pid = project["project_id"]
    os.makedirs(BASE_DIR, exist_ok=True)
    root = _resolve_project_dir(pid)
    if root:
        root = _rename_project_dir(pid, root, project.get("name", ""))
    else:
        root = _allocate_project_dir(project.get("name", ""))
    os.makedirs(root, exist_ok=True)
    _remember_project_dir(pid, root)
    project["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with json_store.file_lock(os.path.join(root, "project.json")):
        _save_in_dir(root, project)


def delete_project(project_id: str) -> bool:
    """删除项目目录。"""
    root = _resolve_project_dir(project_id)
    if not root:
        return False
    if os.path.isdir(root):
        shutil.rmtree(root)
        _forget_project_dir(project_id)
        return True
    return False


def get_download_path(project_id: str, filename: str) -> Optional[str]:
    """返回可下载文件的绝对路径。仅允许 output/ 目录下的文件。"""
    safe_name = os.path.basename(filename)
    path = os.path.join(output_dir(project_id), safe_name)
    if os.path.isfile(path):
        return os.path.abspath(path)
    return None


# ---- 测试用例版本管理 ----

def list_case_versions(project_id: str) -> list[str]:
    """列出项目已保存的用例版本（按名称排序）。"""
    d = test_cases_dir(project_id)
    if not os.path.isdir(d):
        return []
    versions = []
    for name in os.listdir(d):
        if os.path.isfile(os.path.join(d, name, "cases.json")):
            versions.append(name)
    return sorted(versions)


def save_test_cases(project_id: str, cases: list[dict], version: str = "v1") -> dict:
    """把一组用例保存为项目的一个版本，更新 test.active_case_version。

    仅 test 类型项目允许；同版本重复保存会覆盖（不重复登记）。返回摘要。
    """
    project = get_project(project_id)
    if not project:
        raise ValueError(f"项目不存在: {project_id}")
    if "test" not in project_schema.project_capabilities(project):
        raise ValueError(f"项目不是测试类型: {project_id}")

    version = (version or "v1").strip() or "v1"
    vdir = os.path.join(test_cases_dir(project_id), version)
    os.makedirs(vdir, exist_ok=True)
    with open(os.path.join(vdir, "cases.json"), "w", encoding="utf-8") as f:
        json.dump(cases, f, ensure_ascii=False, indent=2)

    test_block = project.setdefault("test", _default_test())
    versions = [v for v in (test_block.get("case_versions") or []) if v != version]
    versions.append(version)
    test_block["case_versions"] = sorted(versions)
    test_block["active_case_version"] = version
    save_project(project)
    return {"version": version, "case_count": len(cases)}


def save_generated_cases(project_id: str, cases: list[dict], version: str = "v1") -> dict:
    """保存用例生成器的产物到项目版本目录。

    生成器产出的用例通常没有 case_id（只有 case_key / 描述），
    入库前按顺序补齐 case_id，保证后续执行与结果回写能对齐。
    """
    normalized: list[dict] = []
    for idx, raw in enumerate(cases or [], 1):
        case = dict(raw or {})
        if not case.get("case_id"):
            case_key = str(case.get("case_key") or "").strip()
            case["case_id"] = case_key or f"GEN_{idx:03d}"
        normalized.append(case)
    return save_test_cases(project_id, normalized, version=version)


def next_case_version(project_id: str) -> str:
    """返回下一个自动递增的版本号：v{最大已用 N + 1}。

    用"已用 vN 的最大值 + 1"而非"版本数量 + 1"：删除过中途版本或手工
    上传过非 vN 版本后再上传，也不会撞上仍在的旧版本把它覆盖掉。
    """
    used = set()
    for name in list_case_versions(project_id):
        if re.fullmatch(r"v\d+", name):
            used.add(int(name[1:]))
    return f"v{max(used) + 1}" if used else "v1"


def delete_case_version(project_id: str, version: str) -> dict:
    """删除项目的一个用例版本目录并从登记中移除。

    active 版本不可删，需先把别的版本设为 active（例如重新加载一次，
    上传新版本时也会自动成为 active）。非 test 项目、不存在的版本一并拒绝。
    """
    project = get_project(project_id)
    if not project:
        raise ValueError(f"项目不存在: {project_id}")
    if "test" not in project_schema.project_capabilities(project):
        raise ValueError(f"项目不是测试类型: {project_id}")

    version = (version or "").strip()
    if not version:
        raise ValueError("版本号不能为空")
    if os.sep in version or "/" in version or version in (".", ".."):
        raise ValueError(f"非法版本号: {version}")

    test_block = project.get("test") or {}
    if test_block.get("active_case_version") == version:
        raise ValueError(f"版本 {version} 是当前生效版本，不能删除")

    vdir = os.path.join(test_cases_dir(project_id), version)
    if not os.path.isfile(os.path.join(vdir, "cases.json")):
        raise FileNotFoundError(f"版本不存在: {version}")

    shutil.rmtree(vdir)
    test_block = project.setdefault("test", _default_test())
    test_block["case_versions"] = [
        v for v in (test_block.get("case_versions") or []) if v != version
    ]
    save_project(project)
    return {"version": version, "versions": list_case_versions(project_id)}


def set_active_case_version(project_id: str, version: str) -> dict:
    """把某个已存在的用例版本设为项目的生效版本。

    "点击加载即设为生效版本"走这里：加载某个版本就把它变成 active，
    这样项目页只有一个版本高亮，不会再出现"已加载的是 v1、生效的是 v2"。
    只改登记，不动版本目录。
    """
    project = get_project(project_id)
    if not project:
        raise ValueError(f"项目不存在: {project_id}")
    if "test" not in project_schema.project_capabilities(project):
        raise ValueError(f"项目不是测试类型: {project_id}")

    version = (version or "").strip()
    if not version:
        raise ValueError("版本号不能为空")
    if os.sep in version or "/" in version or version in (".", ".."):
        raise ValueError(f"非法版本号: {version}")
    if version not in list_case_versions(project_id):
        raise FileNotFoundError(f"版本不存在: {version}")

    test_block = project.setdefault("test", _default_test())
    test_block["active_case_version"] = version
    # 版本目录存在但没登记进 case_versions 的情况（旧数据）顺手补上
    registered = list(test_block.get("case_versions") or [])
    if version not in registered:
        registered.append(version)
        test_block["case_versions"] = sorted(registered)
    save_project(project)
    return {"version": version}


def set_project_profile(project_id: str, profile: str = "", board: str = "") -> dict:
    """更新测试项目的 profile / board 引用（不校验文件是否存在，由调用方决定）。"""
    project = get_project(project_id)
    if not project:
        raise ValueError(f"项目不存在: {project_id}")
    if "test" not in project_schema.project_capabilities(project):
        raise ValueError(f"项目不是测试类型: {project_id}")
    test_block = project.setdefault("test", _default_test())
    test_block["profile"] = (profile or "").strip()
    test_block["board"] = (board or "").strip()
    save_project(project)
    return {"profile": test_block["profile"], "board": test_block["board"]}


def load_test_cases(project_id: str, version: str = "") -> list[dict]:
    if not version:
        project = get_project(project_id) or {}
        version = (project.get("test") or {}).get("active_case_version", "")
    if not version:
        return []
    path = os.path.join(test_cases_dir(project_id), version, "cases.json")
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_case_excel(project_id: str, version: str, filename: str, content: bytes) -> str:
    """把上传的 xlsx 原件存到版本目录，返回落盘路径。"""
    version = (version or "v1").strip() or "v1"
    vdir = os.path.join(test_cases_dir(project_id), version)
    os.makedirs(vdir, exist_ok=True)
    safe = os.path.basename(filename or "cases.xlsx") or "cases.xlsx"
    path = os.path.join(vdir, safe)
    with open(path, "wb") as f:
        f.write(content)
    return os.path.abspath(path)


# ---- 内部辅助 ----

def _save_in_dir(root: str, project: dict) -> None:
    json_store.atomic_write_json(os.path.join(root, "project.json"), project)


def _save(project: dict) -> None:
    pf = _project_file(project["project_id"])
    json_store.atomic_write_json(pf, project)


def _default_test() -> dict:
    """测试项目外壳的默认结构。

    - criteria：界面表单填写的判据与板卡配置（内联，一份配置只存这一个文件）。
      非空时优先于 profile，见 profile_schema.project_criteria_ref
    - profile：相对路径，指向 profiles/projects/<name>.yaml（可为空 → 用 defaults）
    - active_case_version：当前生效的用例版本目录名（如 "v1"）
    - case_versions：曾上传过的所有版本
    - board：板卡 profile 引用，形如 "boards/bowneo.yaml#新石器 Hirain BowNeo"
    """
    return {
        "criteria": {},
        "profile": "",
        "active_case_version": "",
        "case_versions": [],
        "board": "",
    }


def _default_aspice() -> dict:
    """ASPICE 文档板块的默认数据结构（SWE.1 需求分析 + SWE.2 架构设计）。

    8 组件 A001~A008 默认属性取自 SWE.2 模板组件属性表，用户可改。
    SWE.1 需求项字段对齐 skill 24 列 Excel 模板（含 ASIL/Test Case ID/架构映射等）。

    SWE.2 新增字段：overview（术语/参考/假设）、integration（集成顺序+6 原则）、
    components[i] 内部结构扩展（function_desc / linked_req_ids / 内外接口 / scenarios 等），
    用于对齐 PreDev 参考文档的 1/4/7 章完整骨架。
    """
    from app.core import arch_sections

    components = [
        {"id": "A001", "name": "Serializer", "model": "MAX96717F", "i2c_addr": "0x40"},
        {"id": "A002", "name": "Deserializer", "model": "MAX96712", "i2c_addr": ""},
        {"id": "A003", "name": "EEPROM", "model": "M24C04", "i2c_addr": "0x54"},
        {"id": "A004", "name": "Camera Module", "model": "", "i2c_addr": ""},
        {"id": "A005", "name": "nvsipl_camera", "model": "", "i2c_addr": ""},
        {"id": "A006", "name": "nvsipl_multicast", "model": "", "i2c_addr": ""},
        {"id": "A007", "name": "PMIC", "model": "MAX20087", "i2c_addr": ""},
        {"id": "A008", "name": "Camera Security", "model": "", "i2c_addr": ""},
        # 第 9 个组件：Campwr（电源扩展）—— 与 SWE.3 的 9 模块骨架对齐，
        # 默认 enabled=false 语义由用户按项目覆盖面在 UI 上切换。
        {"id": "A009", "name": "Campwr", "model": "", "i2c_addr": ""},
    ]
    # 为每个组件补上新增字段的默认空容器
    for comp in components:
        comp.update(arch_sections.default_component_fields(comp["id"], comp["name"]))

    from app.core import arch_sections_swe3

    return {
        "project_code": "",          # 项目代号，大小写不限，原样用于 ID 派生
        "swe1": {
            "requirements": [],       # 需求项列表（字段见 _default_requirement）
            "topology": [],            # 硬件拓扑（Group/sensor 位置）
            "kpi": [],                 # 非功能需求 KPI 列表
            "risks": [],               # 风险表（SWE.1 风险 sheet）
            "current_step": 0,
        },
        "swe2": {
            "mappings": [],            # SWE.1→SWE.2 映射表
            "components": components,
            "overview": arch_sections.default_overview(),       # 概述 (1.1 ~ 1.5)
            "integration": arch_sections.default_integration(), # 系统集成 (7.x)
            # 预设值直接落进数据，前端输入框可回显（导出与规则层默认保持一致）
            "software_design": _default_swe2_software_design(),
            "resources": arch_sections.default_resources(),
            "alternative_arch": arch_sections.DEFAULT_ALTERNATIVE_ARCH,
            "doc_meta": {
                "version": "V1.0",
                "company": "中科创达软件股份有限公司",
                "modifier": "",
            },
            "current_step": 0,
        },
        # SWE.3 软件详细设计（14 章骨架 + 9 模块默认结构）
        "swe3": arch_sections_swe3.default_swe3(components),
    }


def _default_swe2_software_design() -> dict:
    """SWE.2 §3 软件设计的预设值（模块图源码留空：空值表示沿用模板自带原图）。"""
    from app.core import arch_sections
    sd = arch_sections.default_software_design()
    sd["module_diagram_plantuml"] = ""
    return sd


def _is_blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (
        isinstance(v, (list, dict)) and len(v) == 0
    )


def _fill_swe2_presets(swe2: dict, project: Optional[dict] = None) -> None:
    """把有预设值的 SWE.2 字段补成规则层默认值，供前端输入框回显。

    只填空缺 / 空串 / 空列表的字段，已有数据不覆盖。导出时
    arch_generator._build_swe2_context 对空值也是回落到同一份默认值，
    因此回显不改变导出结果（§3.2 模块图源码除外：保持空以沿用模板原图）。
    """
    from app.core import arch_sections

    project = project or {}
    aspice = project.get("aspice") or {}
    project_code = aspice.get("project_code") or project.get("name") or ""
    meta = project.get("meta") or {}

    ov = swe2.get("overview")
    if not isinstance(ov, dict):
        ov = arch_sections.default_overview()
        swe2["overview"] = ov
    default_ov = arch_sections.default_overview()
    if _is_blank(ov.get("purpose")):
        ov["purpose"] = arch_sections.default_overview_purpose(project_code)
    if _is_blank(ov.get("scope")):
        ov["scope"] = arch_sections.DEFAULT_OVERVIEW_SCOPE
    if _is_blank(ov.get("ref_docs")):
        ov["ref_docs"] = arch_sections.build_ref_docs_from_project(project)
    for k in ("terms", "assumptions", "project_assumptions"):
        if _is_blank(ov.get(k)):
            ov[k] = default_ov[k]

    ig = swe2.get("integration")
    if not isinstance(ig, dict):
        ig = arch_sections.default_integration()
        swe2["integration"] = ig
    default_ig = arch_sections.default_integration()
    if _is_blank(ig.get("order")):
        ig["order"] = default_ig["order"]
    if _is_blank(ig.get("principles")):
        ig["principles"] = [dict(p) for p in default_ig["principles"]]
    else:
        default_desc = {p["key"]: p["description"] for p in default_ig["principles"]}
        for p in ig["principles"]:
            if isinstance(p, dict) and _is_blank(p.get("description")):
                p["description"] = default_desc.get(p.get("key") or "", "")

    sd_defaults = arch_sections.default_software_design()
    sd = swe2.get("software_design")
    if not isinstance(sd, dict):
        sd = _default_swe2_software_design()
        swe2["software_design"] = sd
    else:
        for k, v in sd_defaults.items():
            if k == "config_files":
                cf = sd.get("config_files")
                default_cf = sd_defaults["config_files"]
                if not isinstance(cf, dict):
                    cf = dict(default_cf)
                    sd["config_files"] = cf
                else:
                    for ck, cv in default_cf.items():
                        if ck not in cf or (isinstance(cv, str) and _is_blank(cf.get(ck))):
                            cf[ck] = cv
                continue
            if k == "module_diagram_plantuml":
                # 保持空值：空表示沿用模板自带架构图，不能被默认源码覆盖
                sd.setdefault(k, "")
                continue
            if isinstance(v, str):
                if _is_blank(sd.get(k)):
                    sd[k] = v
            elif k not in sd or sd.get(k) is None:
                sd[k] = v
        sd.setdefault("module_diagram_plantuml", "")

    res_defaults = arch_sections.default_resources()
    res = swe2.get("resources")
    if not isinstance(res, dict):
        res = dict(res_defaults)
        swe2["resources"] = res
    else:
        for k, v in res_defaults.items():
            if _is_blank(res.get(k)) and not _is_blank(v):
                res[k] = v

    if _is_blank(swe2.get("alternative_arch")):
        swe2["alternative_arch"] = arch_sections.DEFAULT_ALTERNATIVE_ARCH

    dm = swe2.get("doc_meta")
    if not isinstance(dm, dict):
        dm = {}
        swe2["doc_meta"] = dm
    if _is_blank(dm.get("version")):
        dm["version"] = (meta.get("doc_version") or "").strip() or "V1.0"
    if _is_blank(dm.get("company")):
        dm["company"] = (meta.get("company") or "").strip() or "中科创达软件股份有限公司"
    if "modifier" not in dm or dm.get("modifier") is None:
        dm["modifier"] = (meta.get("modifier") or "").strip()


def _migrate_swe2(swe2: dict, project: Optional[dict] = None) -> dict:
    """老项目兼容：读时补齐缺失字段，不改写盘上文件。

    下次用户主动保存 SWE.2 时才落盘，避免打开列表就全量重写项目。
    有预设值的字段补成规则层默认值（见 _fill_swe2_presets），
    使前端输入框能直接回显导出时会用的文案。
    """
    from app.core import arch_sections

    if not isinstance(swe2, dict):
        return swe2

    # overview / integration 整段补齐
    if "overview" not in swe2 or not isinstance(swe2.get("overview"), dict):
        swe2["overview"] = arch_sections.default_overview()
    else:
        ov = swe2["overview"]
        default_ov = arch_sections.default_overview()
        for k, v in default_ov.items():
            if k not in ov:
                ov[k] = v

    if "integration" not in swe2 or not isinstance(swe2.get("integration"), dict):
        swe2["integration"] = arch_sections.default_integration()
    else:
        ig = swe2["integration"]
        default_ig = arch_sections.default_integration()
        for k, v in default_ig.items():
            if k not in ig:
                ig[k] = v

    # 组件骨架补齐：缺失的 A00X 按骨架追加（老项目 components 只有 A001~A008，
    # 而 SWE.3 已有 A009 Campwr，导出时 _build_swe2_context 也会自动补 A009，
    # 只在 UI 缺章）。已有组件数据、用户自定义组件（A010+）一律不动。
    from app.core.arch_generator import _COMPONENTS as SWE2_SKELETON

    comps = swe2.get("components")
    if not isinstance(comps, list):
        comps = []
    existing_ids = {c.get("id") for c in comps if isinstance(c, dict) and c.get("id")}
    appended = []
    for cid, cname in SWE2_SKELETON.items():
        if cid in existing_ids:
            continue
        appended.append({"id": cid, "name": cname,
                         **arch_sections.default_component_fields(cid, cname)})
    swe2["components"] = comps + appended

    # 组件新增字段补齐
    for comp in swe2["components"]:
        if not isinstance(comp, dict):
            continue
        comp_id = comp.get("id", "")
        comp_name = comp.get("name", "")
        defaults = arch_sections.default_component_fields(comp_id, comp_name)
        for k, v in defaults.items():
            if k not in comp:
                comp[k] = v

    _fill_swe2_presets(swe2, project)
    return swe2


def _migrate_swe3(swe3: dict, swe2: dict) -> dict:
    """SWE.3 读时迁移：补齐缺失的章节字段 / 模块默认结构。

    swe2 作为参考用于派生第 3 章 modular composition（当 swe3 中没有时）。
    """
    from app.core import arch_sections_swe3

    if not isinstance(swe3, dict):
        return swe3

    components = (swe2 or {}).get("components") or []
    defaults = arch_sections_swe3.default_swe3(components)

    for k, v in defaults.items():
        if k not in swe3:
            swe3[k] = v

    # modules 字段若存在但模块数不足，按组件 ID 补齐缺失模块
    try:
        existing_ids = {m.get("component_id") for m in (swe3.get("modules") or []) if isinstance(m, dict)}
        for m in defaults.get("modules", []):
            if m.get("component_id") not in existing_ids:
                swe3.setdefault("modules", []).append(m)
    except Exception:
        pass

    # overview / composition / common_defs / integration / performance / function_evaluation 子字段补齐
    for section_key in ("overview", "composition", "common_defs", "integration",
                        "performance", "function_evaluation"):
        if not isinstance(swe3.get(section_key), dict):
            swe3[section_key] = defaults.get(section_key, {}) or {}
        else:
            sub_default = defaults.get(section_key, {}) or {}
            for k, v in sub_default.items():
                if k not in swe3[section_key]:
                    swe3[section_key][k] = v

    # push_d 补齐（推送 D 新增字段，老项目直接读默认结构）
    pd_defaults = arch_sections_swe3.default_push_d()
    if not isinstance(swe3.get("push_d"), dict):
        swe3["push_d"] = pd_defaults
    else:
        for k, v in pd_defaults.items():
            if k not in swe3["push_d"]:
                swe3["push_d"][k] = v

    return swe3


def _migrate_project_inplace(project: dict) -> dict:
    """对完整项目字典做读时迁移：ASPICE 字段补齐 + 测试外壳补齐 + 统一字段补齐。"""
    if not isinstance(project, dict):
        return project
    if project.get("project_type") == "test" or isinstance(project.get("test"), dict):
        _migrate_test_inplace(project)
    _migrate_unified_inplace(project)
    aspice = project.get("aspice")
    if isinstance(aspice, dict):
        swe2 = aspice.get("swe2")
        if isinstance(swe2, dict):
            _migrate_swe2(swe2, project)
        # SWE.3：缺失时整段默认，存在时逐字段补齐
        if "swe3" not in aspice or not isinstance(aspice.get("swe3"), dict):
            from app.core import arch_sections_swe3
            comps = (aspice.get("swe2") or {}).get("components") or []
            aspice["swe3"] = arch_sections_swe3.default_swe3(comps)
        else:
            _migrate_swe3(aspice["swe3"], aspice.get("swe2") or {})
    return project


def _default_requirement() -> dict:
    """SWE.1 需求项默认字段（对齐 skill 24 列 Excel 模板）。

    字段 → Excel 列映射：
      input_source→A, chapter→B, no→C, content→D, software_mark→E(flag),
      or_id→F, or_desc→G, req_id→H, sw_req_desc→I, test_case_id→J,
      module→K, category→L, asil→M, correctness→N, feasibility→O,
      exception→P, priority→Q, milestone→R(release_time), ra_deadline→S,
      actual_time→T, release_version→U, owner→V, memo→W, arch_doc→X(自动)
    SRS 四小节：operation→.2, analysis→.4（.1=content, .3=asil 自动生成）
    """
    return {
        "or_id": "",                    # F 列 OR ID
        "req_id": "",                   # H 列 ReqID
        "software_mark": "原始",        # E 列 flag（原始/新增/删除/变更 → Original/Add/Deleted/Modified）
        "content": "",                  # D 列 需求描述（双语用 ' / ' 分隔）
        # 新增字段（对齐 skill 24 列）：
        "input_source": "",             # A 列 输入文档名
        "chapter": "",                   # B 列 章节号
        "no": "",                        # C 列 原始序号
        "or_desc": "",                   # G 列 OR 描述
        "sw_req_desc": "",               # I 列 软件需求功能描述
        "test_case_id": "",              # J 列 测试用例 ID
        "category": "",                  # L 列 分类（全角逗号枚举）
        "asil": "QM",                    # M 列 安全等级
        "correctness": "Correct",        # N 列 需求正确性
        "feasibility": "Feasible",       # O 列 需求可行性
        "exception": "N/A",             # P 列 异常处理
        "priority": 2,                   # Q 列 优先级 1-3
        "milestone": "",                 # R 列 项目发布时间
        "ra_deadline": "",               # S 列 RA 截止时间
        "actual_time": "NA",             # T 列 实际完成时间
        "release_version": "V1.0",       # U 列 功能发布版本
        "owner": "",                     # V 列 负责人
        "memo": "",                      # W 列 备注
        "operation": "",                 # SRS .2 操作描述（双语）
        "analysis": "",                  # SRS .4 分析（双语）
    }


def _has_aspice_data(project: dict) -> bool:
    """旧项目是否已有 ASPICE 内容（与迁移脚本 plan_project 规则一致）。"""
    aspice = project.get("aspice")
    if not isinstance(aspice, dict):
        return False
    if project.get("project_type") in ("aspice", "unified"):
        return True
    if aspice.get("project_code"):
        return True
    swe1 = aspice.get("swe1") or {}
    swe2 = aspice.get("swe2") or {}
    return bool(swe1.get("requirements") or swe1.get("topology")
                or swe1.get("kpi") or swe1.get("risks")
                or swe2.get("mappings"))


def _infer_scope(project: dict) -> dict:
    """旧项目没有 scope 时默认六阶段全部启用（与新建项目一致）。

    此前按已有数据块推断（缺失阶段默认 disabled），会导致老项目工作台里
    SWE.4 单元 / SWE.5 集成 / SWE.6 软测 一直显示「未启用」且无法进入；
    改为默认全开，需要收起的项目可在项目设置里自行取消勾选。
    """
    return project_schema.default_scope()


def _scope_for(project: dict) -> dict:
    """已有 scope → 归一化（缺失按 disabled）；没有 scope → 按数据推断。"""
    raw = project.get("scope")
    if isinstance(raw, dict) and raw:
        return project_schema.normalize_scope(raw, legacy_infer=True)
    return _infer_scope(project)


def _migrate_unified_inplace(project: dict) -> dict:
    """读时补齐统一项目字段（scope / trace_policy / unit / integration / id_aliases）。

    不落盘；下次显式 save_project 才写入文件。
    """
    if not isinstance(project, dict):
        return project
    project["trace_policy"] = project_schema.normalize_trace_policy(project.get("trace_policy"))
    if "project_code" not in project:
        project["project_code"] = ((project.get("aspice") or {}).get("project_code") or "")
    project.setdefault("platform", "")
    project["scope"] = _scope_for(project)
    project["unit"] = project_schema.normalize_binding(project.get("unit"))
    project["integration"] = project_schema.normalize_binding(project.get("integration"))
    project["id_aliases"] = project_schema.normalize_id_aliases(project.get("id_aliases"))
    return project


def _migrate_test_inplace(project: dict) -> dict:
    """测试外壳读时迁移：补齐 test 块字段 + test_cases/test_runs 目录。"""
    pid = project.get("project_id", "")
    defaults = _default_test()
    block = project.get("test")
    if not isinstance(block, dict):
        block = {}
        project["test"] = block
    for k, v in defaults.items():
        if k not in block:
            # list 类型给新对象，避免共享默认值
            block[k] = v.copy() if isinstance(v, (list, dict)) else v
    if pid:
        _ensure_test_dirs(pid)
    return block


def _project_type(project: dict) -> str:
    """返回项目类型：creator / aspice / test。

    新项目直接读 project_type；历史项目没有该字段时做兼容推断：
    显式 test 或有 test 块的归 test；已有测试用例的归 creator；
    已有 ASPICE 内容或名称包含 ASPICE 的归 aspice；其余归 creator。
    """
    explicit = project.get("project_type")
    if explicit in ("creator", "aspice", "test"):
        return explicit

    # 有 test 块 → 测试项目（显式写 block 但漏写 project_type）
    if isinstance(project.get("test"), dict):
        return "test"

    if project.get("functional_cases") or project.get("fault_cases"):
        return "creator"

    aspice = project.get("aspice") or {}
    swe1 = aspice.get("swe1") or {}
    swe2 = aspice.get("swe2") or {}
    has_aspice_content = bool(
        aspice.get("project_code")
        or swe1.get("requirements")
        or swe1.get("topology")
        or swe1.get("kpi")
        or swe1.get("risks")
        or swe2.get("mappings")
    )
    if has_aspice_content or "aspice" in str(project.get("name", "")).lower():
        return "aspice"

    return "creator"
