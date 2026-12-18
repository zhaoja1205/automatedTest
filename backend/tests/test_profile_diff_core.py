"""差异表单核心：业务问题 ↔ profile 键路径的双向翻译。

POST /api/profiles/diff-form 的后端逻辑，只做纯函数，方便直接单测。
"""
from __future__ import annotations

import pytest
import yaml

from app.core import profile_diff


class TestDiffFields:
    def test_fields_are_business_questions(self):
        fields = profile_diff.diff_fields()
        assert fields, "至少要有可填的差异项"
        for f in fields:
            # 每个字段必须能回答：问的是什么、写到哪、怎么显示
            assert f["key"] and f["path"] and f["label"] and f["kind"]
            assert f["kind"] in ("number", "duration", "percent", "select", "text")


class TestApplyAnswers:
    def test_empty_answers_returns_empty_dialect(self):
        out = profile_diff.apply_answers({})
        assert out["overrides"] == {}
        assert out["pending_fields"] == []
        assert out["issues"] == []

    def test_percent_answer_written_as_ratio(self):
        out = profile_diff.apply_answers(
            {"criterion_mapping.log_keyword_present.threshold": 70})
        assert out["overrides"]["criterion_mapping"]["log_keyword_present"]["threshold"] == 0.7

    def test_duration_answer_written_as_seconds(self):
        out = profile_diff.apply_answers(
            {"oracles.duration.min_seconds": 3600})
        assert out["overrides"]["oracles"]["duration"]["min_seconds"] == 3600

    def test_tolerance_answer_as_ratio(self):
        out = profile_diff.apply_answers(
            {"oracles.fps.tolerance": 10})
        assert out["overrides"]["oracles"]["fps"]["tolerance"] == pytest.approx(0.1)

    def test_board_reference_kept_string(self):
        out = profile_diff.apply_answers({"board": "boards/imx728.yaml"})
        assert out["overrides"]["board"] == "boards/imx728.yaml"

    def test_unknown_key_rejected(self):
        out = profile_diff.apply_answers({"nope.key": 1})
        assert out["overrides"] == {}
        assert any(i["code"] == "unknown_key" for i in out["issues"])

    def test_threshold_out_of_range(self):
        out = profile_diff.apply_answers(
            {"criterion_mapping.log_keyword_present.threshold": 150})
        assert any(i["code"] == "out_of_range" for i in out["issues"])
        assert "criterion_mapping" not in out["overrides"]

    def test_negative_duration_rejected(self):
        out = profile_diff.apply_answers({"oracles.duration.min_seconds": -1})
        assert any(i["code"] == "out_of_range" for i in out["issues"])

    def test_non_numeric_rejected(self):
        out = profile_diff.apply_answers(
            {"oracles.fps.tolerance": "abc"})
        assert any(i["code"] == "not_a_number" for i in out["issues"])

    def test_blank_answer_skipped(self):
        out = profile_diff.apply_answers({
            "oracles.duration.min_seconds": "",
            "oracles.loop.min_rounds": None,
        })
        assert out["overrides"] == {}
        assert out["issues"] == []

    def test_none_is_skipped_but_zero_is_kept(self):
        out = profile_diff.apply_answers({"oracles.loop.min_rounds": 0})
        assert out["overrides"]["oracles"]["loop"]["min_rounds"] == 0


class TestBuildProjectFile:
    def test_emits_inherit_and_name(self):
        draft = profile_diff.build_project_file({"oracles": {"loop": {"min_rounds": 3}}},
                                                name="chery2")
        assert draft["inherit"] == "defaults"
        assert draft["name"] == "chery2"
        assert draft["oracles"]["loop"]["min_rounds"] == 3

    def test_board_reference_survives(self):
        draft = profile_diff.build_project_file({"board": "boards/imx728.yaml"}, name="p")
        assert draft["board"] == "boards/imx728.yaml"

    def test_pending_fields_collected(self):
        draft = profile_diff.build_project_file(
            {"board": "boards/x.yaml", "usable_mask_positions": "<★需实测>"},
            name="p")
        assert draft["pending_fields"] == ["usable_mask_positions"]
        assert "usable_mask_positions" not in draft


class TestDiffAgainstEffective:
    def test_lists_only_overridden_keys(self):
        merged = {"oracles": {"duration": {"min_seconds": 60}, "fps": {"tolerance": 0.2}}}
        origins = {"oracles.duration.min_seconds": "projects/chery.yaml",
                   "oracles.fps.tolerance": "defaults.yaml"}
        rows = profile_diff.diff_rows(merged, origins)
        assert [r["path"] for r in rows] == ["oracles.duration.min_seconds"]
        assert rows[0]["origin"] == "projects/chery.yaml"
        assert rows[0]["value"] == 60

    def test_defaults_only_yields_nothing(self):
        merged = {"oracles": {"duration": {"min_seconds": 60}}}
        origins = {"oracles.duration.min_seconds": "defaults.yaml"}
        assert profile_diff.diff_rows(merged, origins) == []

    def test_unknown_path_still_listed(self):
        merged = {"custom": {"x": 1}}
        origins = {"custom.x": "projects/p.yaml"}
        rows = profile_diff.diff_rows(merged, origins)
        assert rows[0]["path"] == "custom.x"
        assert rows[0]["label"]  # 未知路径也要有可读标签


class TestExportSingleFile:
    def test_drops_inherit_and_board_ref(self):
        merged = {"inherit": "defaults", "name": "chery",
                  "board": "boards/imx728.yaml", "board_name": "imx728",
                  "oracles": {"duration": {"min_seconds": 60}}}
        out = profile_diff.export_single_file(merged)
        assert "inherit" not in out
        assert "board" not in out
        assert "board_name" not in out
        assert out["oracles"]["duration"]["min_seconds"] == 60

    def test_keeps_board_mapping(self):
        # 板卡层的 board 段是连接配置（映射），单文件要保留
        merged = {"board": {"host": "1.2.3.4", "workdir": "~/cbn"}}
        out = profile_diff.export_single_file(merged)
        assert out["board"]["host"] == "1.2.3.4"

    def test_roundtrip_equivalent_to_layered_load(self, tmp_path, monkeypatch):
        """单文件与三层分别加载必须得到同一份判据配置。"""
        from app.core import profile_schema, test_profile

        monkeypatch.setattr(profile_schema, "PROFILES_DIR", str(tmp_path))
        monkeypatch.setattr(test_profile, "PROFILES_DIR", str(tmp_path))
        (tmp_path / "boards").mkdir()
        (tmp_path / "projects").mkdir()
        (tmp_path / "defaults.yaml").write_text(
            "name: defaults\ncriterion_mapping:\n  log_keyword_present:\n"
            "    oracle: keyword\n    threshold: 0.8\noracles:\n  loop:\n    min_rounds: 2\n",
            encoding="utf-8")
        (tmp_path / "boards" / "b.yaml").write_text(
            "name: b\nboard:\n  host: 10.0.0.1\n", encoding="utf-8")
        (tmp_path / "projects" / "p.yaml").write_text(
            "inherit: defaults\nname: p\nboard: boards/b.yaml\n"
            "criterion_mapping:\n  log_keyword_present:\n    threshold: 0.7\n",
            encoding="utf-8")

        layered = test_profile.load_profile("projects/p.yaml")
        preview = profile_schema.resolve_preview("projects/p.yaml")
        single = profile_diff.export_single_file(preview["merged"], name="p")
        (tmp_path / "projects" / "single.yaml").write_text(
            yaml.safe_dump(single, allow_unicode=True), encoding="utf-8")
        flat = test_profile.load_profile("projects/single.yaml")

        for path in ("criterion_mapping.log_keyword_present.threshold",
                     "oracles.loop.min_rounds"):
            assert profile_diff._get_path(flat, path) == profile_diff._get_path(layered, path)
        # board 是层引用，单文件里被去除，板卡内容直接平铺到顶层
        assert profile_diff._get_path(flat, "board") is None
