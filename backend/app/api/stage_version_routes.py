"""阶段版本管理路由。

挂载在 ``/api/projects/{project_id}/stages/{stage}/versions`` 下，
统一覆盖 swe1~swe6；trace 阶段没有版本。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core import project_schema, stage_version_store
from app.core.stage_version_store import (
    ProjectNotFoundError,
    StageVersionError,
    VersionActiveError,
    VersionExistsError,
    VersionNameError,
    VersionNotFoundError,
    VersionReferencedError,
)

router = APIRouter(prefix="/projects")


class StageVersionSaveRequest(BaseModel):
    name: str
    note: str = ""
    force: bool = False


def _check_stage(stage: str) -> None:
    if stage not in project_schema.STAGES:
        raise HTTPException(status_code=400, detail=f"非法阶段: {stage}")


def _to_http(exc: Exception) -> HTTPException:
    if isinstance(exc, ProjectNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, VersionNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, VersionExistsError):
        return HTTPException(status_code=409, detail=exc.detail)
    if isinstance(exc, VersionReferencedError):
        return HTTPException(status_code=409, detail=exc.detail)
    if isinstance(exc, (VersionActiveError, VersionNameError, StageVersionError)):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/{project_id}/stages/{stage}/versions")
async def list_stage_versions(project_id: str, stage: str):
    _check_stage(stage)
    try:
        return stage_version_store.list_versions(project_id, stage)
    except Exception as exc:
        raise _to_http(exc) from exc


@router.post("/{project_id}/stages/{stage}/versions")
async def save_stage_version(project_id: str, stage: str,
                             body: StageVersionSaveRequest, request: Request):
    _check_stage(stage)
    cases = None
    if stage == "swe6":
        session = getattr(request.state, "session", None)
        raw_cases = getattr(session, "test_cases", None) if session is not None else None
        cases = list(raw_cases) if raw_cases else []
    created_by = ""
    session = getattr(request.state, "session", None)
    if session is not None:
        created_by = str(getattr(session, "user_name", "") or
                         getattr(session, "username", "") or "")
    try:
        result = stage_version_store.save_version(
            project_id, stage, body.name, note=body.note, force=body.force,
            created_by=created_by, cases=cases)
    except Exception as exc:
        raise _to_http(exc) from exc
    status_code = 200 if result.get("overwritten") else 201
    return JSONResponse(status_code=status_code, content=result)


@router.get("/{project_id}/stages/{stage}/versions/{name}")
async def get_stage_version(project_id: str, stage: str, name: str):
    _check_stage(stage)
    try:
        return stage_version_store.get_version(project_id, stage, name)
    except Exception as exc:
        raise _to_http(exc) from exc


@router.post("/{project_id}/stages/{stage}/versions/{name}/activate")
async def activate_stage_version(project_id: str, stage: str, name: str):
    _check_stage(stage)
    try:
        return stage_version_store.activate_version(project_id, stage, name)
    except Exception as exc:
        raise _to_http(exc) from exc


@router.delete("/{project_id}/stages/{stage}/versions/{name}")
async def delete_stage_version(project_id: str, stage: str, name: str,
                               force: bool = Query(False)):
    _check_stage(stage)
    try:
        return stage_version_store.delete_version(
            project_id, stage, name, force=force)
    except Exception as exc:
        raise _to_http(exc) from exc
