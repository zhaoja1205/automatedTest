"""§13 自动识别 API：文件列表 + 扫描并入 common_defs。"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from app.core import creator_store
    # 与测试里写死的 runtime/creator_projects/<项目名>/swe3 路径保持一致
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path / "runtime" / "creator_projects"))
    return TestClient(app, headers={"X-Session-ID": uuid.uuid4().hex})


def _seed_engineering(tmp_path, pid):
    from pathlib import Path
    from app.core import creator_store
    root = Path(creator_store.swe3_dir(pid)) / "engineering_src"
    (root / "cam").mkdir(parents=True)
    (root / "cfg").mkdir()
    (root / "cam" / "a.h").write_text(
        "#define CAM_MAX_FPS 60\n"
        "enum class Mode { kDay, kNight };\n"
        "struct Frame { uint32_t w; uint32_t h; };\n",
        encoding="utf-8",
    )
    (root / "cfg" / "app.ini").write_text("fps=30\n", encoding="utf-8")
    return root


def _create_project(client, tmp_path):
    r = client.post("/api/aspice/projects", json={"name": "p13"})
    assert r.status_code == 200, r.text
    pid = r.json()["project_id"] if "project_id" in r.json() else r.json()["id"]
    root = _seed_engineering(tmp_path, pid)
    # 直接改盘上的工程引用：写 push_d.engineering 满足"已上传"判断
    from app.core import creator_store
    p = creator_store.get_project(pid)
    p.setdefault("aspice", {}).setdefault("swe3", {})["push_d"] = {
        "engineering": {"file_count": 2, "roots": [], "tree_root": str(root)},
        "module_code_sources": [], "scan_indices": [], "focus_functions": [],
    }
    creator_store.save_project(p)
    return pid, root


def test_common_defs_files_and_scan(client, tmp_path):
    pid, _ = _create_project(client, tmp_path)

    r = client.get(f"/api/aspice/projects/{pid}/swe3/common-defs/files")
    assert r.status_code == 200, r.text
    paths = {f["path"] for f in r.json()["files"]}
    # 断言"包含"：全量跑时其它用例可能在同一相对目录留下文件
    assert {"cam/a.h", "cfg/app.ini"} <= paths

    r = client.post(f"/api/aspice/projects/{pid}/swe3/common-defs/scan",
                    json={"paths": ["cam/a.h", "cfg/app.ini"], "use_ai": False})
    assert r.status_code == 200, r.text
    cd = r.json()["common_defs"]
    # 项目默认 common_defs 自带示例条目，扫描结果与其合并：断言新内容已并入
    assert any(c["name"] == "CAM_MAX_FPS" for c in cd["constants"])
    assert "Mode" in [e["name"] for e in cd["enums"]]
    assert "Frame" in [s["name"] for s in cd["structures"]]
    assert "cfg/app.ini" in [c["location"] for c in cd["config_files"]]

    # 已并入项目 JSON，导出第 13 章读的就是这份
    from app.core import creator_store
    saved = creator_store.get_project(pid)["aspice"]["swe3"]["common_defs"]
    assert any(c["name"] == "CAM_MAX_FPS" for c in saved["constants"])
    new_cfg = next(c for c in saved["config_files"] if c["location"] == "cfg/app.ini")
    assert new_cfg["function"] == ""  # AI 关掉时说明留空待填


def test_common_defs_scan_requires_paths(client, tmp_path):
    pid, _ = _create_project(client, tmp_path)
    r = client.post(f"/api/aspice/projects/{pid}/swe3/common-defs/scan",
                    json={"paths": [], "use_ai": False})
    assert r.status_code == 400
