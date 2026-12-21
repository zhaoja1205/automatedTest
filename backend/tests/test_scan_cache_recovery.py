"""scan_cache 缺失时从 project.json 的 scan_indices 自愈（旧项目兼容）。

背景：早期项目把完整扫描结果（files）内嵌在 push_d.scan_indices 里，没有独立的
scan_cache/<cid>.json；而 AI 批量补齐（augment / augment-one）等接口只读 scan_cache，
导致旧项目上按钮无效果或 404。
"""
from __future__ import annotations

import json

from app.core import creator_store, engineering_store


def test_read_scan_cache_recovers_from_scan_indices(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path / "runtime" / "creator_projects"))
    pid = "p_recover"
    pdir = tmp_path / "runtime" / "creator_projects" / pid
    pdir.mkdir(parents=True)
    scan = {
        "component_id": "A001",
        "scanned_at": "2026-01-01 00:00:00",
        "scanner_version": "regex-1.2",
        "files": [{"path": "a.cpp", "classes": []}],
        "stats": {"total_files": 1, "total_classes": 0, "total_functions": 0},
    }
    project = {
        "project_id": pid,
        "name": "legacy",
        "aspice": {"swe3": {"push_d": {"scan_indices": [scan]}}},
    }
    (pdir / "project.json").write_text(json.dumps(project), encoding="utf-8")
    cache_file = pdir / "swe3" / "scan_cache" / "A001.json"
    assert not cache_file.is_file()

    got = engineering_store.read_scan_cache(pid, "A001")
    assert got is not None
    assert got["files"][0]["path"] == "a.cpp"
    # 已回写 cache，第二次直接读文件
    assert cache_file.is_file()
    assert creator_store.get_project(pid) is not None


def test_read_scan_cache_returns_none_when_no_data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path / "runtime" / "creator_projects"))
    pid = "p_missing"
    pdir = tmp_path / "runtime" / "creator_projects" / pid
    pdir.mkdir(parents=True)
    (pdir / "project.json").write_text(
        json.dumps({"project_id": pid, "aspice": {"swe3": {"push_d": {"scan_indices": []}}}}),
        encoding="utf-8",
    )
    assert engineering_store.read_scan_cache(pid, "A001") is None
