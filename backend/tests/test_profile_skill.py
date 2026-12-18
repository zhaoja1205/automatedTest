"""项目 skill 包导入：包目录 → profile 草稿。"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest
import yaml

from app.core import profile_skill


def _write(path: str, data) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True)


@pytest.fixture()
def pkg(tmp_path):
    root = tmp_path / "skill-chery"
    root.mkdir()
    _write(str(root / "skill.yaml"), {
        "name": "chery",
        "description": "奇瑞项目",
        "board": "board.yaml",
        "criteria": "criteria.yaml",
    })
    _write(str(root / "board.yaml"), {
        "board": {"host": "10.0.0.9", "workdir": "~/cbn", "board_type": "linux"},
        "components": {"deserializer": "MAX96724", "serializer": "MAX96717",
                       "sensors_available": ["IMX728"]},
        "usable_mask_positions": [0, 3],
        "mask_positions": {"0": 1},
    })
    _write(str(root / "criteria.yaml"), {
        "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": 0.7}},
        "oracles": {"duration": {"min_seconds": 28800}},
    })
    return str(root)


class TestLoadSkillDir:
    def test_reads_all_parts(self, pkg):
        loaded = profile_skill.load_skill_dir(pkg)
        assert loaded["name"] == "chery"
        assert loaded["board"]["usable_mask_positions"] == [0, 3]
        assert loaded["criteria"]["oracles"]["duration"]["min_seconds"] == 28800
        assert loaded["warnings"] == []

    def test_missing_dir(self, tmp_path):
        with pytest.raises(ValueError):
            profile_skill.load_skill_dir(str(tmp_path / "nope"))

    def test_missing_skill_file(self, tmp_path):
        with pytest.raises(ValueError, match="skill.yaml"):
            profile_skill.load_skill_dir(str(tmp_path))

    def test_bad_yaml(self, tmp_path):
        (tmp_path / "skill.yaml").write_text("name: [unclosed", encoding="utf-8")
        with pytest.raises(ValueError, match="解析失败"):
            profile_skill.load_skill_dir(str(tmp_path))

    def test_empty_yaml(self, tmp_path):
        (tmp_path / "skill.yaml").write_text("", encoding="utf-8")
        with pytest.raises(ValueError):
            profile_skill.load_skill_dir(str(tmp_path))

    def test_missing_referenced_file_is_warning(self, tmp_path):
        _write(str(tmp_path / "skill.yaml"), {"name": "x", "board": "board.yaml"})
        loaded = profile_skill.load_skill_dir(str(tmp_path))
        assert loaded["board"] is None
        assert any("board.yaml" in w for w in loaded["warnings"])

    def test_name_falls_back_to_dirname(self, tmp_path):
        _write(str(tmp_path / "skill.yaml"), {"criteria": ""})
        loaded = profile_skill.load_skill_dir(str(tmp_path))
        assert loaded["name"] == os.path.basename(str(tmp_path))


class TestBuildImport:
    def test_project_inlines_board(self, pkg):
        out = profile_skill.build_import(profile_skill.load_skill_dir(pkg))
        project = out["project"]
        assert project["inherit"] == "defaults"
        assert project["name"] == "chery"
        assert project["board"]["board"]["host"] == "10.0.0.9"
        assert project["criterion_mapping"]["log_keyword_present"]["threshold"] == 0.7
        assert out["pending_fields"] == []

    def test_board_normalized(self, pkg):
        out = profile_skill.build_import(profile_skill.load_skill_dir(pkg))
        board = out["board"]
        assert board["name"] == "chery"
        assert board["components"]["serializer"] == "MAX96717"

    def test_missing_physical_facts_become_pending(self, tmp_path):
        _write(str(tmp_path / "skill.yaml"), {"name": "p", "board": "board.yaml"})
        _write(str(tmp_path / "board.yaml"), {"board": {"host": "1.1.1.1"}})
        out = profile_skill.build_import(profile_skill.load_skill_dir(str(tmp_path)))
        assert set(out["pending_fields"]) == {"usable_mask_positions", "mask_positions"}

    def test_empty_physical_facts_become_pending(self, tmp_path):
        _write(str(tmp_path / "skill.yaml"), {"name": "p", "board": "board.yaml"})
        _write(str(tmp_path / "board.yaml"), {"board": {"host": "1.1.1.1"},
                                              "usable_mask_positions": [],
                                              "mask_positions": {}})
        out = profile_skill.build_import(profile_skill.load_skill_dir(str(tmp_path)))
        assert set(out["pending_fields"]) == {"usable_mask_positions", "mask_positions"}

    def test_declared_pending_fields_honored(self, tmp_path):
        _write(str(tmp_path / "skill.yaml"), {"name": "p", "pending_fields": ["mask_positions"]})
        out = profile_skill.build_import(profile_skill.load_skill_dir(str(tmp_path)))
        assert out["pending_fields"] == ["mask_positions"]

    def test_flat_criteria_file_wrapped(self, tmp_path):
        _write(str(tmp_path / "skill.yaml"), {"name": "p", "criteria": "c.yaml"})
        _write(str(tmp_path / "c.yaml"), {"log_keyword_present": {"oracle": "keyword"}})
        out = profile_skill.build_import(profile_skill.load_skill_dir(str(tmp_path)))
        assert "criterion_mapping" in out["project"]

    def test_defaults_file_overrides(self, tmp_path):
        _write(str(tmp_path / "skill.yaml"), {"name": "p", "defaults": "d.yaml",
                                              "inherit": "defaults"})
        _write(str(tmp_path / "d.yaml"), {"oracles": {"loop": {"min_rounds": 9}}})
        out = profile_skill.build_import(profile_skill.load_skill_dir(str(tmp_path)))
        assert out["project"]["oracles"]["loop"]["min_rounds"] == 9
        assert out["project"]["inherit"] == "defaults"

    def test_extra_meta_keys_carried(self, tmp_path):
        _write(str(tmp_path / "skill.yaml"), {"name": "p", "semantic_hints": ["a", "b"]})
        out = profile_skill.build_import(profile_skill.load_skill_dir(str(tmp_path)))
        assert out["project"]["semantic_hints"] == ["a", "b"]
