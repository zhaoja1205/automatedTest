"""P3 关联与追溯 API（注册在 /api）：

- GET    /projects/{id}/links
- POST   /projects/{id}/links
- DELETE /projects/{id}/links/{link_id}
- POST   /projects/{id}/links/auto
- GET    /projects/{id}/trace/summary
- GET    /projects/{id}/trace/coverage
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.core import creator_store, link_store, trace_uml

router = APIRouter(prefix="/projects")


def _load(project_id: str) -> dict:
    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"项目不存在: {project_id}")
    return project


def _model(project_id: str, project: dict) -> dict:
    links = link_store.list_links(project_id)
    return trace_uml.build_trace_model(project, links=links)


@router.get("/{project_id}/links")
async def get_project_links(project_id: str, from_type: str | None = None,
                            from_id: str | None = None, to_type: str | None = None,
                            to_id: str | None = None, case_version: str | None = None,
                            relation: str | None = None):
    _load(project_id)
    links = link_store.list_links(
        project_id, from_type=from_type, from_id=from_id, to_type=to_type,
        to_id=to_id, case_version=case_version, relation=relation)
    return {"links": links, "total": len(links)}


@router.post("/{project_id}/links")
async def add_project_links(project_id: str, payload: dict):
    _load(project_id)
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是对象")
    if "links" in payload:
        links = payload.get("links")
        if not isinstance(links, list):
            raise HTTPException(status_code=400, detail="links 必须是数组")
    else:
        links = [payload]
    try:
        return link_store.add_links(project_id, links)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{project_id}/links/{link_id}")
async def delete_project_link(project_id: str, link_id: str):
    _load(project_id)
    if not link_store.delete_link(project_id, link_id):
        raise HTTPException(status_code=404, detail=f"关联不存在: {link_id}")
    return {"deleted": True, "id": link_id}


@router.post("/{project_id}/links/auto")
async def auto_project_links(project_id: str, payload: dict | None = None):
    _load(project_id)
    try:
        return link_store.auto_link(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}/trace/summary")
async def get_trace_summary(project_id: str):
    project = _load(project_id)
    model = _model(project_id, project)
    return {
        "project_id": project_id,
        "ready": model.get("ready", False),
        "missing": model.get("missing", []),
        "messages": model.get("messages", []),
        "warnings": model.get("warnings", []),
        "gate_messages": model.get("gate_messages", []),
        "stages": {
            "swe1": {"requirements": len(model.get("requirements") or []),
                     "or_nodes": len(model.get("or_nodes") or [])},
            "swe2": {"arch": len(model.get("arch") or [])},
            "swe3": {"details": len(model.get("details") or [])},
            "swe4": {"cases": len(model.get("unit_cases") or [])},
            "swe5": {"cases": len(model.get("integration_cases") or [])},
            "swe6": {"cases": len(model.get("sw_cases") or [])},
        },
        "coverage": model.get("coverage", {}),
        "unlinked": model.get("unlinked", {}),
    }


@router.get("/{project_id}/trace/coverage")
async def get_trace_coverage(project_id: str):
    project = _load(project_id)
    model = _model(project_id, project)
    coverage = dict(model.get("coverage") or {})
    coverage["project_id"] = project_id
    return coverage
