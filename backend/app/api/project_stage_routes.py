"""P2 阶段独立与绑定 API：

- GET  /api/projects/{project_id}/stages            六阶段状态
- GET  /api/projects/{project_id}/scope             scope + trace_policy
- PUT  /api/projects/{project_id}/scope             更新 scope / trace_policy
- PUT  /api/projects/{project_id}/unit/bind         绑定/解绑 SWE.4 单元测试目录
- PUT  /api/projects/{project_id}/integration/bind  绑定/解绑 SWE.5 集成测试目录
"""
from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException

from app.core import creator_store, link_store, project_schema as ps, stage_status

router = APIRouter(prefix="/projects")


def _load(project_id: str) -> dict:
    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"项目不存在: {project_id}")
    return project


def _scope_payload(project: dict) -> dict:
    scope = ps.normalize_scope(project.get("scope"), legacy_infer=True)
    return {
        "project_id": project.get("project_id", ""),
        "scope": scope,
        "trace_policy": ps.normalize_trace_policy(project.get("trace_policy")),
    }


@router.get("/{project_id}/stages")
async def get_project_stages(project_id: str):
    """计算并返回六阶段状态（只读，不改写项目文件）。"""
    project = _load(project_id)
    links = link_store.list_links(project_id)
    return stage_status.compute_stage_status(project, links=links)


@router.get("/{project_id}/scope")
async def get_project_scope(project_id: str):
    return _scope_payload(_load(project_id))


@router.put("/{project_id}/scope")
async def update_project_scope(project_id: str, payload: dict):
    """更新 scope / trace_policy；scope 非法或 trace_policy 非法返回 400。"""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是对象")
    project = _load(project_id)
    if "scope" in payload:
        raw_scope = payload.get("scope")
        errors = ps.validate_scope(raw_scope)
        if errors:
            raise HTTPException(status_code=400, detail="；".join(errors))
        project["scope"] = ps.normalize_scope(raw_scope, legacy_infer=False)
    if "trace_policy" in payload:
        policy = payload.get("trace_policy")
        errors = ps.validate_trace_policy(policy)
        if errors:
            raise HTTPException(status_code=400, detail="；".join(errors))
        project["trace_policy"] = policy
    creator_store.save_project(project)
    return _scope_payload(project)


def _bind_stage(project_id: str, key: str, stage: str, payload: dict) -> dict:
    """/unit/bind 与 /integration/bind 的共用逻辑。空 test_root = 解绑。"""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是对象")
    raw_root = payload.get("test_root")
    root = raw_root.strip() if isinstance(raw_root, str) else ""
    if root:
        root = os.path.abspath(root)
        if not os.path.isdir(root):
            raise HTTPException(status_code=400, detail=f"测试目录不存在: {root}")
        binding = {"enabled": True, "test_root": root}
    else:
        binding = {"enabled": False, "test_root": ""}
    errors = ps.validate_binding(binding)
    if errors:
        raise HTTPException(status_code=400, detail="；".join(errors))

    project = _load(project_id)
    project[key] = binding
    scope = ps.normalize_scope(project.get("scope"), legacy_infer=True)
    if binding["enabled"]:
        item = scope.setdefault(stage, {"enabled": True, "entry": "project"})
        item["enabled"] = True
    project["scope"] = scope
    creator_store.save_project(project)
    body = _scope_payload(project)
    body[key] = binding
    return body


@router.put("/{project_id}/unit/bind")
async def bind_unit_test_root(project_id: str, payload: dict):
    """绑定 SWE.4 单元测试目录；绑定后自动启用 swe4 阶段。"""
    return _bind_stage(project_id, "unit", "swe4", payload)


@router.put("/{project_id}/integration/bind")
async def bind_integration_test_root(project_id: str, payload: dict):
    """绑定 SWE.5 集成测试目录；绑定后自动启用 swe5 阶段。"""
    return _bind_stage(project_id, "integration", "swe5", payload)
