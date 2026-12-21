"""P5 平台模板 API：

- GET    /api/platforms                 平台模板列表
- GET    /api/platforms/{name}          读取完整平台模板
- POST   /api/platforms/{name}          创建/覆盖保存
- DELETE /api/platforms/{name}          删除
- POST   /api/projects/from-platform    选平台模板一键建项目
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.core import creator_store, platform_store, project_schema as ps

router = APIRouter()


@router.get("/platforms")
async def list_platforms():
    return {"platforms": platform_store.list_platforms()}


@router.get("/platforms/{name}")
async def get_platform(name: str):
    platform = platform_store.get_platform(name)
    if not platform:
        raise HTTPException(status_code=404, detail=f"平台模板不存在: {name}")
    return platform


@router.post("/platforms/{name}")
async def save_platform(name: str, payload: dict):
    try:
        return platform_store.save_platform(name, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/platforms/{name}")
async def delete_platform(name: str):
    if not platform_store.delete_platform(name):
        raise HTTPException(status_code=404, detail=f"平台模板不存在: {name}")
    return {"deleted": True, "name": name}


@router.post("/projects/from-platform")
async def create_project_from_platform(payload: dict):
    """选平台模板一键建项目：复制 board/criteria 到项目 test，默认六阶段全开。"""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是对象")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="项目名称不能为空")
    platform_name = str(payload.get("platform") or "").strip()
    if not platform_name:
        raise HTTPException(status_code=400, detail="必须选择平台模板")
    platform = platform_store.get_platform(platform_name)
    if not platform:
        raise HTTPException(status_code=404, detail=f"平台模板不存在: {platform_name}")

    raw_scope = payload.get("scope")
    if raw_scope is not None:
        if not isinstance(raw_scope, dict):
            raise HTTPException(status_code=400, detail="scope 必须是对象")
        scope = ps.normalize_scope(raw_scope, legacy_infer=False)
        errors = ps.validate_scope(scope)
        if errors:
            raise HTTPException(status_code=400, detail="；".join(errors))
    else:
        scope = ps.default_scope()
    trace_policy = payload.get("trace_policy") or "loose"
    errors = ps.validate_trace_policy(trace_policy)
    if errors:
        raise HTTPException(status_code=400, detail="；".join(errors))

    test_block = {
        "criteria": platform_store.project_criteria_from_platform(platform),
        "platform": platform_name,
    }
    project = creator_store.create_project(
        name,
        project_type="unified",
        test=test_block,
        scope=scope,
        project_code=str(payload.get("project_code") or "").strip(),
        platform=platform_name,
        trace_policy=trace_policy,
    )
    test = project.setdefault("test", {})
    test["platform"] = platform_name
    if isinstance(platform.get("case_templates_map"), dict) and platform["case_templates_map"]:
        test["platform_case_templates"] = platform["case_templates_map"]
    creator_store.save_project(project)
    return project
