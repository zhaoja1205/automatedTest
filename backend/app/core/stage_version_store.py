"""阶段版本管理存储（每项目每阶段多版本 · 人工保存版本号 · 冲突覆盖确认）。

核心模型：
  - 工作副本：project.json 里当前阶段的字段，所有现有保存接口只写它；
  - 版本快照：人工点「保存版本」时把该阶段工作副本全量拷贝到
    ``versions/<stage>/<canonical>.json``，不可变（覆盖需 force + 旧内容备份）；
  - 索引：project.json 顶层 ``stage_versions``，只存轻量元信息。

阶段内容边界见 docs/stage_version_management_plan.md §3.4：
  swe1/2 → aspice.swe1/swe2；swe3 → aspice.swe3（剔除 push_d.engineering，
           仅在 meta.refs.engineering 记录摘要）；swe4/5 → unit / integration；
  swe6 → 委托 creator_store 的 test_cases/<version>/cases.json，索引只存元信息。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
from datetime import datetime
from typing import Any, Optional

from app.core import creator_store, json_store, project_schema

_SCHEMA_VERSION = 1
_MAX_NAME_LEN = 64
_HISTORY_KEEP = 10
_INVALID_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_REV_RE = re.compile(r"\.rev(\d+)\.json$")


class StageVersionError(ValueError):
    """阶段版本管理的业务错误基类（路由映射为 400）。"""


class ProjectNotFoundError(StageVersionError):
    """项目不存在（路由映射为 404）。"""


class VersionNameError(StageVersionError):
    """版本号非法（路由映射为 400）。"""


class VersionNotFoundError(StageVersionError):
    """版本不存在（路由映射为 404）。"""


class VersionActiveError(StageVersionError):
    """当前生效版本不可删除（路由映射为 400）。"""


class VersionExistsError(StageVersionError):
    """版本已存在且未带 force（路由映射为 409，detail 含版本摘要）。"""

    def __init__(self, detail: dict):
        self.detail = detail
        super().__init__(detail.get("message") or "版本已存在")


class VersionReferencedError(StageVersionError):
    """版本已被执行记录引用且未带 force（路由映射为 409）。"""

    def __init__(self, detail: dict):
        self.detail = detail
        super().__init__(detail.get("message") or "版本已被引用")


# ------------------------------------------------------------
# 路径 / 基础辅助
# ------------------------------------------------------------

def _project_dir(project_id: str) -> str:
    # 动态读 creator_store._project_dir，测试 monkeypatch BASE_DIR 后仍然生效
    return creator_store._project_dir(project_id)


def _versions_root(project_id: str) -> str:
    return os.path.join(_project_dir(project_id), "versions")


def _stage_dir(project_id: str, stage: str) -> str:
    return os.path.join(_versions_root(project_id), stage)


def _snapshot_path(project_id: str, stage: str, canonical: str) -> str:
    return os.path.join(_stage_dir(project_id, stage), f"{canonical}.json")


def _history_dir(project_id: str, stage: str) -> str:
    return os.path.join(_stage_dir(project_id, stage), ".history")


def _audit_path(project_id: str) -> str:
    return os.path.join(_versions_root(project_id), ".audit.jsonl")


def _lock_base(project_id: str) -> str:
    # json_store.file_lock(path) 会打开 <path>.lock
    return os.path.join(_versions_root(project_id), "stage_version")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _check_stage(stage: str) -> None:
    if stage not in project_schema.STAGES:
        raise VersionNameError(f"非法阶段: {stage}")


def validate_version_name(name: Any) -> tuple[str, str]:
    """校验版本号并返回 (展示名, canonical 名)。"""
    if not isinstance(name, str):
        raise VersionNameError("版本号必须是字符串")
    raw = name.strip()
    if not raw:
        raise VersionNameError("版本号不能为空")
    if len(raw) > _MAX_NAME_LEN:
        raise VersionNameError(f"版本号不能超过 {_MAX_NAME_LEN} 个字符")
    if raw in (".", "..") or _INVALID_NAME_RE.search(raw):
        raise VersionNameError('版本号不能包含 / \\ : * ? " < > | 等非法字符')
    return raw, raw.lower()


def _load_project(project_id: str) -> dict:
    project = creator_store.get_project(project_id)
    if not project:
        raise ProjectNotFoundError(f"项目不存在: {project_id}")
    return project


def _index_for(project: dict, stage: str, *, create: bool = False) -> dict:
    sv = project.get("stage_versions")
    if not isinstance(sv, dict):
        if not create:
            return {"active": "", "versions": {}}
        sv = {}
        project["stage_versions"] = sv
    item = sv.get(stage)
    if not isinstance(item, dict):
        if not create:
            return {"active": "", "versions": {}}
        item = {"active": "", "versions": {}}
        sv[stage] = item
    if not isinstance(item.get("versions"), dict):
        item["versions"] = {}
    if not isinstance(item.get("active"), str):
        item["active"] = ""
    return item


def _append_audit(project_id: str, payload: dict) -> None:
    path = _audit_path(project_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": _now(), **payload}, ensure_ascii=False) + "\n")
    except OSError:
        # 审计失败不影响版本保存本身
        pass


# ------------------------------------------------------------
# 阶段内容提取 / 写回
# ------------------------------------------------------------

def _extract_content(project: dict, stage: str) -> dict:
    if stage in ("swe1", "swe2"):
        aspice = project.get("aspice") or {}
        val = aspice.get(stage)
        return copy.deepcopy(val) if isinstance(val, dict) else {}
    if stage == "swe3":
        aspice = project.get("aspice") or {}
        swe3 = copy.deepcopy(aspice.get("swe3") or {})
        if not isinstance(swe3, dict):
            swe3 = {}
        push_d = swe3.get("push_d")
        if isinstance(push_d, dict):
            # 共享工程源码树不进快照，只在 meta.refs 记录摘要
            push_d.pop("engineering", None)
        return swe3
    if stage == "swe4":
        val = project.get("unit")
        return copy.deepcopy(val) if isinstance(val, dict) else {}
    if stage == "swe5":
        val = project.get("integration")
        return copy.deepcopy(val) if isinstance(val, dict) else {}
    return {}


def _extract_refs(project: dict, stage: str) -> dict:
    refs: dict = {}
    if stage == "swe3":
        aspice = project.get("aspice") or {}
        swe3 = aspice.get("swe3") or {}
        push_d = swe3.get("push_d") if isinstance(swe3, dict) else None
        eng = push_d.get("engineering") if isinstance(push_d, dict) else None
        if isinstance(eng, dict):
            refs["engineering"] = {
                k: eng.get(k) for k in ("zip_name", "uploaded_at", "total_files")
                if eng.get(k) is not None
            }
    return refs


def _writeback_content(project: dict, stage: str, content: Any) -> None:
    restored = copy.deepcopy(content) if isinstance(content, dict) else {}
    if stage in ("swe1", "swe2"):
        aspice = project.get("aspice")
        if not isinstance(aspice, dict):
            aspice = creator_store._default_aspice()
            project["aspice"] = aspice
        aspice[stage] = restored
    elif stage == "swe3":
        aspice = project.get("aspice")
        if not isinstance(aspice, dict):
            aspice = creator_store._default_aspice()
            project["aspice"] = aspice
        current_swe3 = aspice.get("swe3") if isinstance(aspice.get("swe3"), dict) else {}
        current_push_d = current_swe3.get("push_d") if isinstance(current_swe3.get("push_d"), dict) else {}
        current_eng = current_push_d.get("engineering")
        restored_push_d = restored.get("push_d") if isinstance(restored.get("push_d"), dict) else None
        if restored_push_d is None:
            # 旧快照没有 push_d：保留当前 push_d（含共享工程引用），避免切版本清掉工程状态
            if current_push_d:
                restored["push_d"] = copy.deepcopy(current_push_d)
        elif current_eng is not None:
            restored_push_d["engineering"] = copy.deepcopy(current_eng)
        aspice["swe3"] = restored
    elif stage == "swe4":
        project["unit"] = restored
    elif stage == "swe5":
        project["integration"] = restored


def _sync_doc_meta(project: dict, stage: str, content: dict, name: str,
                   note: str, created_by: str, now: str, *, is_new: bool) -> None:
    """保存版本时同步 doc_meta.version，并在新版本时追加 history 一行（SWE.2/SWE.3）。"""
    if stage not in ("swe2", "swe3") or not isinstance(content, dict):
        return
    aspice = project.get("aspice")
    working = aspice.get(stage) if isinstance(aspice, dict) else None
    if not isinstance(working, dict):
        working = None

    doc_meta = content.get("doc_meta")
    if isinstance(doc_meta, dict):
        doc_meta["version"] = name
        if working is not None:
            if not isinstance(working.get("doc_meta"), dict):
                working["doc_meta"] = {}
            working["doc_meta"]["version"] = name

    if not is_new:
        return
    history = content.get("history")
    if not isinstance(history, list):
        return
    row = {
        "date": now[:10],
        "version": name,
        "author": created_by or "",
        "change": note or "保存版本",
    }
    duplicate = any(
        isinstance(h, dict) and h.get("version") == name and h.get("date") == row["date"]
        for h in history
    )
    if not duplicate:
        history.append(row)
        if working is not None and isinstance(working.get("history"), list):
            working["history"].append(dict(row))


# ------------------------------------------------------------
# 版本摘要 / 引用统计
# ------------------------------------------------------------

def _referenced_runs(project_id: str, stage: str, version: str) -> int:
    if stage != "swe6" or not version:
        return 0
    try:
        from app.core.history_store import get_history_store
        _, total = get_history_store().list_runs(
            limit=1, offset=0, project_id=project_id, case_version=version)
        return int(total or 0)
    except Exception:
        return 0


def _public_version(entry: dict, canonical: str, active: bool,
                    referenced_runs: int = 0) -> dict:
    out = {
        "name": entry.get("name") or canonical,
        "canonical": canonical,
        "note": entry.get("note") or "",
        "created_at": entry.get("created_at") or "",
        "updated_at": entry.get("updated_at") or "",
        "created_by": entry.get("created_by") or "",
        "based_on": entry.get("based_on") or "",
        "revision": int(entry.get("revision") or 1),
        "size": int(entry.get("size") or 0),
        "sha256": entry.get("sha256") or "",
        "status": entry.get("status") or "released",
        "active": bool(active),
        "referenced_runs": int(referenced_runs),
    }
    if entry.get("source"):
        out["source"] = entry["source"]
    return out


def _backup_snapshot(project_id: str, stage: str, canonical: str,
                     old_revision: int, snapshot_path: str) -> None:
    if not os.path.isfile(snapshot_path):
        return
    hdir = _history_dir(project_id, stage)
    os.makedirs(hdir, exist_ok=True)
    dest = os.path.join(hdir, f"{canonical}.rev{old_revision}.json")
    try:
        shutil.copy2(snapshot_path, dest)
    except OSError:
        return
    try:
        files = [
            f for f in os.listdir(hdir)
            if f.startswith(f"{canonical}.rev") and f.endswith(".json")
        ]
        files.sort(key=lambda f: int(m.group(1)) if (m := _REV_RE.search(f)) else 0)
        while len(files) > _HISTORY_KEEP:
            os.remove(os.path.join(hdir, files.pop(0)))
    except OSError:
        pass


def _remove_history(project_id: str, stage: str, canonical: str) -> None:
    hdir = _history_dir(project_id, stage)
    if not os.path.isdir(hdir):
        return
    for fn in os.listdir(hdir):
        if fn.startswith(f"{canonical}.rev") and fn.endswith(".json"):
            try:
                os.remove(os.path.join(hdir, fn))
            except OSError:
                pass


# ------------------------------------------------------------
# SWE.6 用例版本适配
# ------------------------------------------------------------

def _resolve_case_version(project_id: str, name: str) -> Optional[str]:
    """按 canonical 名（大小写不敏感）找 test_cases 下的实际目录名。"""
    target = (name or "").strip().lower()
    if not target:
        return None
    for v in creator_store.list_case_versions(project_id):
        if v.strip().lower() == target:
            return v
    return None


def _swe6_meta_from_disk(project_id: str, version: str) -> dict:
    path = os.path.join(creator_store.test_cases_dir(project_id), version, "cases.json")
    mtime = ""
    sha256 = ""
    size = 0
    try:
        st = os.stat(path)
        mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "rb") as f:
            raw = f.read()
        size = len(raw)
        sha256 = hashlib.sha256(raw).hexdigest()
    except OSError:
        pass
    return {
        "name": version,
        "note": "",
        "created_at": mtime,
        "updated_at": mtime,
        "created_by": "",
        "based_on": "",
        "revision": 1,
        "size": size,
        "sha256": sha256,
        "status": "released",
        "source": "test_cases",
    }


def _swe6_entries(project_id: str, project: dict) -> tuple[str, list[dict]]:
    """返回 (active_canonical, 公开版本列表)，与磁盘 test_cases 目录对齐。"""
    idx = _index_for(project, "swe6")
    index_versions = idx.get("versions") or {}
    actual_versions = creator_store.list_case_versions(project_id)
    test_block = project.get("test") if isinstance(project.get("test"), dict) else {}
    active_actual = str(test_block.get("active_case_version") or "").strip()
    active_canonical = active_actual.lower() if active_actual else str(idx.get("active") or "")

    entries: list[dict] = []
    for v in actual_versions:
        canonical = v.strip().lower()
        entry = _swe6_meta_from_disk(project_id, v)
        meta = index_versions.get(canonical)
        if isinstance(meta, dict):
            for k in ("name", "note", "created_at", "created_by", "updated_at",
                      "based_on", "revision", "status", "sha256", "size"):
                if k in meta and meta[k] not in (None, ""):
                    entry[k] = meta[k]
        is_active = (
            canonical == active_canonical
            or (active_actual and v == active_actual)
        )
        refs = _referenced_runs(project_id, "swe6", v)
        entries.append(_public_version(entry, canonical, is_active, refs))

    entries.sort(key=lambda e: (e.get("created_at") or "", e.get("name") or ""), reverse=True)
    return active_canonical, entries


# ------------------------------------------------------------
# 公开 API：列表 / 保存 / 详情 / 激活 / 删除
# ------------------------------------------------------------

def list_versions(project_id: str, stage: str) -> dict:
    _check_stage(stage)
    project = _load_project(project_id)
    if stage == "swe6":
        active, entries = _swe6_entries(project_id, project)
        return {"stage": stage, "active": active, "versions": entries}

    idx = _index_for(project, stage)
    active = idx.get("active") or ""
    versions_map = idx.get("versions") or {}
    entries: list[dict] = []
    seen: set[str] = set()

    for canonical, meta in versions_map.items():
        if not isinstance(meta, dict):
            continue
        path = _snapshot_path(project_id, stage, canonical)
        if not os.path.isfile(path):
            continue
        seen.add(canonical)
        entry = dict(meta)
        entries.append(_public_version(entry, canonical, canonical == active))

    # 索引缺失但磁盘有快照时做只读恢复，避免手工拷贝/旧数据看不到版本
    sdir = _stage_dir(project_id, stage)
    if os.path.isdir(sdir):
        for fn in os.listdir(sdir):
            if not fn.endswith(".json"):
                continue
            canonical = fn[:-5]
            if canonical in seen:
                continue
            path = os.path.join(sdir, fn)
            try:
                snap = json_store.read_json(path, {})
            except Exception:
                continue
            if not isinstance(snap, dict):
                continue
            meta = snap.get("meta") if isinstance(snap.get("meta"), dict) else {}
            entry = dict(meta)
            entry.setdefault("name", snap.get("version") or canonical)
            try:
                st = os.stat(path)
                entry.setdefault("size", st.st_size)
                if not entry.get("updated_at"):
                    entry["updated_at"] = datetime.fromtimestamp(st.st_mtime).strftime(
                        "%Y-%m-%d %H:%M:%S")
            except OSError:
                pass
            entries.append(_public_version(entry, canonical, canonical == active))

    entries.sort(key=lambda e: (e.get("created_at") or "", e.get("name") or ""), reverse=True)
    return {"stage": stage, "active": active, "versions": entries}


def get_version(project_id: str, stage: str, name: str) -> dict:
    _check_stage(stage)
    raw, canonical = validate_version_name(name)
    project = _load_project(project_id)

    if stage == "swe6":
        actual = _resolve_case_version(project_id, raw)
        if not actual:
            raise VersionNotFoundError(f"版本不存在: {raw}")
        _, entries = _swe6_entries(project_id, project)
        meta = next((e for e in entries if e.get("canonical") == actual.strip().lower()), None)
        if meta is None:
            meta = _public_version(_swe6_meta_from_disk(project_id, actual),
                                   actual.strip().lower(), False)
        content = creator_store.load_test_cases(project_id, actual)
        return {"meta": meta, "content": content}

    path = _snapshot_path(project_id, stage, canonical)
    if not os.path.isfile(path):
        raise VersionNotFoundError(f"版本不存在: {raw}")
    snap = json_store.read_json(path, {}) or {}
    idx = _index_for(project, stage)
    entry = dict(idx.get("versions", {}).get(canonical) or {})
    snap_meta = snap.get("meta") if isinstance(snap.get("meta"), dict) else {}
    merged = {**snap_meta, **entry}
    meta = _public_version(merged, canonical, idx.get("active") == canonical)
    return {"meta": meta, "content": snap.get("content", {})}


def _result_payload(project_id: str, stage: str, name: str, canonical: str,
                    entry: dict, overwritten: bool) -> dict:
    active = _index_for(_load_project(project_id), stage).get("active") == canonical
    summary = _public_version(entry, canonical, active,
                              _referenced_runs(project_id, stage, name))
    return {"saved": True, "overwritten": bool(overwritten), "version": summary}


def save_version(project_id: str, stage: str, name: str, note: str = "",
                 force: bool = False, created_by: str = "",
                 cases: Optional[list[dict]] = None) -> dict:
    _check_stage(stage)
    raw, canonical = validate_version_name(name)
    note = (note or "").strip() if isinstance(note, str) else ""
    os.makedirs(_versions_root(project_id), exist_ok=True)

    with json_store.file_lock(_lock_base(project_id)):
        project = _load_project(project_id)
        if stage == "swe6":
            return _save_swe6(project_id, project, raw, canonical, note,
                              bool(force), created_by, cases)

        idx = _index_for(project, stage, create=True)
        existing = idx["versions"].get(canonical)
        snap_path = _snapshot_path(project_id, stage, canonical)

        # 索引没有但磁盘有快照：按已存在处理，防止绕过冲突确认静默覆盖
        if not isinstance(existing, dict) and os.path.isfile(snap_path):
            try:
                old_snap = json_store.read_json(snap_path, {}) or {}
            except Exception:
                old_snap = {}
            existing = old_snap.get("meta") if isinstance(old_snap.get("meta"), dict) else {}
            existing = dict(existing)
            existing.setdefault("name", old_snap.get("version") or raw)

        if isinstance(existing, dict) and not force:
            detail = {
                "code": "version_exists",
                "message": f"版本号 {existing.get('name') or raw} 已存在",
                "stage": stage,
                "version": _public_version(
                    existing, canonical, idx.get("active") == canonical,
                    _referenced_runs(project_id, stage, existing.get("name") or raw)),
            }
            raise VersionExistsError(detail)

        now = _now()
        old = existing if isinstance(existing, dict) else None
        old_revision = int(old.get("revision") or 1) if old else 0
        if old and os.path.isfile(snap_path):
            _backup_snapshot(project_id, stage, canonical, old_revision, snap_path)

        content = _extract_content(project, stage)
        _sync_doc_meta(project, stage, content, raw, note, created_by, now,
                       is_new=old is None)
        refs = _extract_refs(project, stage)

        entry = {
            "name": raw,
            "note": note or ((old.get("note") or "") if old else ""),
            "created_at": (old.get("created_at") or now) if old else now,
            "created_by": (old.get("created_by") or created_by) if old else (created_by or ""),
            "updated_at": now,
            "based_on": (old.get("based_on") or "") if old else (idx.get("active") or ""),
            "revision": (old_revision + 1) if old else 1,
            "status": (old.get("status") or "released") if old else "released",
            "content_file": f"versions/{stage}/{canonical}.json",
        }

        snapshot_meta = {k: entry[k] for k in (
            "name", "note", "created_at", "created_by", "updated_at",
            "based_on", "revision", "status")}
        if refs:
            snapshot_meta["refs"] = refs
        snapshot = {
            "schema": _SCHEMA_VERSION,
            "stage": stage,
            "version": raw,
            "meta": snapshot_meta,
            "content": content,
        }
        text = json.dumps(snapshot, ensure_ascii=False, indent=2)
        raw_bytes = text.encode("utf-8")
        entry["sha256"] = hashlib.sha256(raw_bytes).hexdigest()
        entry["size"] = len(raw_bytes)

        json_store.atomic_write_json(snap_path, snapshot)
        idx["versions"][canonical] = entry
        idx["active"] = canonical
        creator_store.save_project(project)

        if old:
            _append_audit(project_id, {
                "action": "overwrite",
                "stage": stage,
                "version": raw,
                "canonical": canonical,
                "old_sha256": old.get("sha256") or "",
                "new_sha256": entry["sha256"],
            })

        return {
            "saved": True,
            "overwritten": bool(old),
            "version": _public_version(entry, canonical, True),
        }


def _save_swe6(project_id: str, project: dict, raw: str, canonical: str,
               note: str, force: bool, created_by: str,
               cases: Optional[list[dict]]) -> dict:
    idx = _index_for(project, "swe6", create=True)
    existing_actual = _resolve_case_version(project_id, raw)
    existing_entry = idx["versions"].get(canonical)
    if not isinstance(existing_entry, dict):
        existing_entry = None

    if existing_actual and not force:
        entry = _swe6_meta_from_disk(project_id, existing_actual)
        if existing_entry:
            entry.update({k: v for k, v in existing_entry.items() if v not in (None, "")})
        detail = {
            "code": "version_exists",
            "message": f"版本号 {entry.get('name') or raw} 已存在",
            "stage": "swe6",
            "version": _public_version(
                entry, canonical, True,
                _referenced_runs(project_id, "swe6", existing_actual)),
        }
        raise VersionExistsError(detail)

    if existing_actual:
        version_name = existing_actual
        payload_cases = cases if cases else creator_store.load_test_cases(
            project_id, existing_actual)
    else:
        if not cases:
            raise StageVersionError("当前会话没有可保存的用例，请先生成或上传用例")
        version_name = raw
        payload_cases = cases

    try:
        creator_store.save_test_cases(project_id, payload_cases, version=version_name)
    except ValueError as exc:
        raise StageVersionError(str(exc)) from exc

    # save_test_cases 自己读过并写过 project.json，重新加载后再写索引
    project = _load_project(project_id)
    idx = _index_for(project, "swe6", create=True)
    now = _now()
    old = existing_entry or {}
    old_revision = int(old.get("revision") or 1) if old else 0
    disk_meta = _swe6_meta_from_disk(project_id, version_name)
    entry = {
        "name": raw,
        "note": note or ((old.get("note") or "") if old else ""),
        "created_at": (old.get("created_at") or disk_meta.get("created_at") or now)
        if old else (disk_meta.get("created_at") or now),
        "created_by": (old.get("created_by") or created_by) if old else (created_by or ""),
        "updated_at": now,
        "based_on": (old.get("based_on") or "") if old else (idx.get("active") or ""),
        "revision": (old_revision + 1) if old else 1,
        "status": (old.get("status") or "released") if old else "released",
        "sha256": disk_meta.get("sha256") or "",
        "size": disk_meta.get("size") or 0,
        "source": "test_cases",
        "content_file": "",
    }
    idx["versions"][canonical] = entry
    idx["active"] = canonical
    creator_store.save_project(project)

    if old:
        _append_audit(project_id, {
            "action": "overwrite",
            "stage": "swe6",
            "version": raw,
            "canonical": canonical,
            "old_sha256": old.get("sha256") or "",
            "new_sha256": entry["sha256"],
        })

    return {
        "saved": True,
        "overwritten": bool(old),
        "version": _public_version(entry, canonical, True,
                                   _referenced_runs(project_id, "swe6", version_name)),
    }


def activate_version(project_id: str, stage: str, name: str) -> dict:
    _check_stage(stage)
    raw, canonical = validate_version_name(name)
    os.makedirs(_versions_root(project_id), exist_ok=True)

    with json_store.file_lock(_lock_base(project_id)):
        project = _load_project(project_id)
        if stage == "swe6":
            actual = _resolve_case_version(project_id, raw)
            if not actual:
                raise VersionNotFoundError(f"版本不存在: {raw}")
            try:
                creator_store.set_active_case_version(project_id, actual)
            except (ValueError, FileNotFoundError) as exc:
                raise StageVersionError(str(exc)) from exc
            project = _load_project(project_id)
            idx = _index_for(project, "swe6", create=True)
            if canonical not in idx["versions"]:
                idx["versions"][canonical] = _swe6_meta_from_disk(project_id, actual)
            idx["active"] = canonical
            creator_store.save_project(project)
            active, entries = _swe6_entries(project_id, _load_project(project_id))
            return {"active": active, "active_name": actual, "versions": entries}

        snap_path = _snapshot_path(project_id, stage, canonical)
        if not os.path.isfile(snap_path):
            raise VersionNotFoundError(f"版本不存在: {raw}")
        snap = json_store.read_json(snap_path, {}) or {}
        _writeback_content(project, stage, snap.get("content", {}))
        idx = _index_for(project, stage, create=True)
        if canonical not in idx["versions"]:
            snap_meta = snap.get("meta") if isinstance(snap.get("meta"), dict) else {}
            entry = dict(snap_meta)
            entry.setdefault("name", snap.get("version") or raw)
            try:
                st = os.stat(snap_path)
                entry.setdefault("size", st.st_size)
            except OSError:
                pass
            idx["versions"][canonical] = entry
        idx["active"] = canonical
        creator_store.save_project(project)

        listing = list_versions(project_id, stage)
        active_entry = next(
            (v for v in listing["versions"] if v.get("canonical") == canonical), None)
        return {
            "active": listing["active"],
            "active_name": (active_entry or {}).get("name") or raw,
            "versions": listing["versions"],
        }


def delete_version(project_id: str, stage: str, name: str,
                   force: bool = False) -> dict:
    _check_stage(stage)
    raw, canonical = validate_version_name(name)
    os.makedirs(_versions_root(project_id), exist_ok=True)

    with json_store.file_lock(_lock_base(project_id)):
        project = _load_project(project_id)
        if stage == "swe6":
            return _delete_swe6(project_id, project, raw, canonical, bool(force))

        idx = _index_for(project, stage)
        entry = idx["versions"].get(canonical)
        snap_path = _snapshot_path(project_id, stage, canonical)
        if not isinstance(entry, dict) and not os.path.isfile(snap_path):
            raise VersionNotFoundError(f"版本不存在: {raw}")
        if idx.get("active") == canonical:
            raise VersionActiveError("当前生效版本不能删除，请先切换到其他版本")
        version_label = (entry or {}).get("name") or raw
        referenced = _referenced_runs(project_id, stage, version_label)
        if referenced > 0 and not force:
            raise VersionReferencedError({
                "code": "version_referenced",
                "message": f"版本 {version_label} 已被 {referenced} 条执行记录引用",
                "stage": stage,
                "referenced_runs": referenced,
            })

        if os.path.isfile(snap_path):
            os.remove(snap_path)
        _remove_history(project_id, stage, canonical)
        idx["versions"].pop(canonical, None)
        creator_store.save_project(project)
        _append_audit(project_id, {
            "action": "delete",
            "stage": stage,
            "version": version_label,
            "canonical": canonical,
        })
        listing = list_versions(project_id, stage)
        return {
            "message": f"已删除版本 {version_label}",
            "stage": stage,
            "active": listing["active"],
            "versions": listing["versions"],
        }


def _delete_swe6(project_id: str, project: dict, raw: str, canonical: str,
                 force: bool) -> dict:
    actual = _resolve_case_version(project_id, raw)
    if not actual:
        raise VersionNotFoundError(f"版本不存在: {raw}")
    test_block = project.get("test") if isinstance(project.get("test"), dict) else {}
    active_actual = str(test_block.get("active_case_version") or "").strip()
    if active_actual and active_actual.strip().lower() == canonical:
        raise VersionActiveError("当前生效版本不能删除，请先切换到其他版本")
    referenced = _referenced_runs(project_id, "swe6", actual)
    if referenced > 0 and not force:
        raise VersionReferencedError({
            "code": "version_referenced",
            "message": f"版本 {actual} 已被 {referenced} 条执行记录引用",
            "stage": "swe6",
            "referenced_runs": referenced,
        })
    try:
        creator_store.delete_case_version(project_id, actual)
    except ValueError as exc:
        raise StageVersionError(str(exc)) from exc
    except FileNotFoundError as exc:
        raise VersionNotFoundError(str(exc)) from exc

    project = _load_project(project_id)
    idx = _index_for(project, "swe6", create=True)
    idx["versions"].pop(canonical, None)
    if idx.get("active") == canonical:
        idx["active"] = ""
    creator_store.save_project(project)
    _append_audit(project_id, {
        "action": "delete",
        "stage": "swe6",
        "version": actual,
        "canonical": canonical,
    })
    active, entries = _swe6_entries(project_id, project)
    return {
        "message": f"已删除版本 {actual}",
        "stage": "swe6",
        "active": active,
        "versions": entries,
    }
