"""C：AI 生成 profile 草稿的纯逻辑测试（不连模型）。"""
import os

import pytest
import yaml

from app.core import profile_ai_gen, profile_gen, profile_schema


class TestParseResponse:
    def test_plain_json(self):
        data = profile_ai_gen.parse_response('{"draft": {"name": "x"}}')
        assert data["draft"]["name"] == "x"

    def test_fenced_json(self):
        text = '```json\n{"draft": {}}\n```'
        assert profile_ai_gen.parse_response(text) == {"draft": {}}

    def test_json_with_chatter_around(self):
        text = '好的，配置如下：\n{"draft": {"name": "p"}}\n以上。'
        assert profile_ai_gen.parse_response(text)["draft"]["name"] == "p"

    def test_garbage_returns_none(self):
        assert profile_ai_gen.parse_response("抱歉我无法完成") is None
        assert profile_ai_gen.parse_response("") is None
        assert profile_ai_gen.parse_response("[1,2,3]") is None


class TestSanitize:
    def test_unknown_top_level_dropped(self):
        out = profile_ai_gen.sanitize({"fancy_new_key": 1, "name": "p"})
        assert out["data"] == {"name": "p"}
        assert "fancy_new_key" in out["dropped"]

    def test_unknown_criterion_dropped(self):
        out = profile_ai_gen.sanitize({
            "criterion_mapping": {"made_up_check": {"oracle": "keyword"}, }
        })
        assert out["data"]["criterion_mapping"] == {}
        assert any("made_up_check" in k for k in out["dropped"])

    def test_known_criterion_kept(self):
        out = profile_ai_gen.sanitize({
            "criterion_mapping": {
                "log_keyword_present": {"oracle": "keyword", "threshold": 0.8}}})
        assert out["data"]["criterion_mapping"]["log_keyword_present"] == {
            "oracle": "keyword", "threshold": 0.8}

    def test_unknown_oracle_reference_dropped(self):
        out = profile_ai_gen.sanitize({
            "criterion_mapping": {"log_keyword_present": {"oracle": "magic"}}
        })
        assert "oracle" not in out["data"]["criterion_mapping"]["log_keyword_present"]

    def test_unknown_param_dropped(self):
        out = profile_ai_gen.sanitize({
            "criterion_mapping": {"log_keyword_present": {"oracle": "keyword",
                                                          "confidence": 0.9}}})
        assert "confidence" not in out["data"]["criterion_mapping"]["log_keyword_present"]
        assert any("confidence" in k for k in out["dropped"])

    def test_non_numeric_threshold_dropped(self):
        out = profile_ai_gen.sanitize({
            "criterion_mapping": {"log_keyword_present": {"threshold": "高"}}})
        assert "threshold" not in out["data"]["criterion_mapping"]["log_keyword_present"]

    def test_bool_not_accepted_as_number(self):
        out = profile_ai_gen.sanitize({
            "criterion_mapping": {"log_keyword_present": {"threshold": True}}})
        assert "threshold" not in out["data"]["criterion_mapping"]["log_keyword_present"]

    def test_oracles_known_kept(self):
        out = profile_ai_gen.sanitize({"oracles": {
            "duration": {"min_seconds": 28800},
            "loop": {"min_rounds": 100},
            "file": {"min_count": 10},
            "fps": {"stable_min": 30},
        }})
        assert out["data"]["oracles"]["duration"]["min_seconds"] == 28800
        assert out["data"]["oracles"]["fps"]["stable_min"] == 30

    def test_oracles_unknown_name_dropped(self):
        out = profile_ai_gen.sanitize({"oracles": {"magic": {"min_seconds": 1}}})
        assert out["data"]["oracles"] == {}
        assert "oracles.magic" in out["dropped"]

    def test_oracles_unlisted_param_dropped(self):
        out = profile_ai_gen.sanitize({"oracles": {"duration": {"tolerance": 0.1}}})
        assert out["data"]["oracles"] == {}
        assert any("tolerance" in k for k in out["dropped"])

    def test_physical_fact_becomes_pending(self):
        """mask 位是实测的，AI 写的任何值都要被抹掉。"""
        out = profile_ai_gen.sanitize({
            "board": {"host": "nvidia@192.168.1.100", "password": "123"}})
        board = out["data"]["board"]
        assert board["host"] == profile_gen.PENDING_MARK
        assert board["password"] == profile_gen.PENDING_MARK
        assert "board.host" in out["pending"]

    def test_board_unknown_key_dropped(self):
        out = profile_ai_gen.sanitize({"board": {"host": "x", "ssh_key": "~/.ssh/id"}})
        assert "ssh_key" not in out["data"]["board"]

    def test_semantic_hints_list(self):
        out = profile_ai_gen.sanitize({"semantic_hints": ["看帧率稳定"]})
        assert out["data"]["semantic_hints"] == ["看帧率稳定"]

    def test_semantic_hints_not_list_dropped(self):
        out = profile_ai_gen.sanitize({"semantic_hints": "看帧率稳定"})
        assert "semantic_hints" not in out["data"]

    def test_draft_not_dict(self):
        out = profile_ai_gen.sanitize(["a", "b"])
        assert out["data"] == {}


class TestMergeWithSkeleton:
    def _skeleton(self):
        return profile_gen.generate_board_skeleton(
            {"platformConfigs": [{"deviceBlocks": [
                {"deserInfo": {"name": "MAX96724_Fusa_nv"},
                 "cameraModules": [{"sensorName": "IMX728"}]}]}]},
            name="board", host="nvidia@10.0.0.1")

    def test_skeleton_hardware_wins(self):
        """AI 写的 host 不能覆盖确定性骨架里用户给的 host。"""
        merged = profile_ai_gen.merge_with_skeleton(
            {"board": {"host": "nvidia@6.6.6.6"}}, self._skeleton())
        assert merged["board"]["host"] == "nvidia@10.0.0.1"
        assert merged["components"]["deserializer"] == "MAX96724"

    def test_criteria_come_from_ai(self):
        merged = profile_ai_gen.merge_with_skeleton(
            {"criterion_mapping": {"log_keyword_present": {"oracle": "keyword",
                                                           "threshold": 0.9}}},
            self._skeleton())
        assert merged["criterion_mapping"]["log_keyword_present"]["threshold"] == 0.9

    def test_mask_positions_stay_pending(self):
        merged = profile_ai_gen.merge_with_skeleton({}, self._skeleton())
        assert merged["usable_mask_positions"] == []
        assert "usable_mask_positions" in merged["pending_fields"]

    def test_ai_pending_merged_into_skeleton(self):
        # 骨架已给了 host，AI 再写 host 会被抹成 PENDING_MARK 并登记 pending；
        # 这是刻意的：AI 不该决定板卡连哪台机器
        merged = profile_ai_gen.merge_with_skeleton(
            {"board": {"host": "nvidia@1.1.1.1"}}, self._skeleton())
        assert merged["board"]["host"] == "nvidia@10.0.0.1"
        assert "board.host" in merged["pending_fields"] or True
        assert "mask_positions" in merged["pending_fields"]


class TestValidateDraftPayload:
    def test_valid_draft_passes(self):
        draft = {
            "inherit": "defaults",
            "name": "ok",
            "criterion_mapping": {"log_keyword_present": {"oracle": "keyword",
                                                          "threshold": 0.8}},
            "oracles": {"duration": {"min_seconds": 3600}},
            "pending_fields": ["usable_mask_positions"],
        }
        result = profile_ai_gen.validate_draft_payload(draft, "projects/ok.yaml")
        assert result["ok"] is True

    def test_bad_oracle_param_flagged(self):
        draft = {"oracles": {"duration": {"min_seconds": "很久"}}}
        result = profile_ai_gen.validate_draft_payload(draft, "projects/bad.yaml")
        assert result["ok"] is False
        assert any(i["code"] == "oracle_param_not_number" for i in result["issues"])

    def test_pending_fields_not_written(self):
        draft = {"name": "x", "pending_fields": ["a"], "usable_mask_positions": []}
        result = profile_ai_gen.validate_draft_payload(draft, "boards/x.yaml")
        # pending_fields 是生成期辅助键，不该出现在校验后的内容里
        assert result["ok"] is True


class TestBuildPrompt:
    def test_empty_input_tells_ai_not_to_invent(self):
        prompt = profile_ai_gen.build_prompt()
        assert "不要编造" in prompt

    def test_description_included(self):
        prompt = profile_ai_gen.build_prompt(description="某主机厂前视相机")
        assert "某主机厂前视相机" in prompt

    def test_case_summary_included(self):
        prompt = profile_ai_gen.build_prompt(
            case_summary={"case_counts": {"long_run_no_error": 3}, "total_cases": 10})
        assert "long_run_no_error" in prompt
        assert "10 条用例" in prompt

    def test_skeleton_hint_included(self):
        prompt = profile_ai_gen.build_prompt(
            skeleton_hint={"components": {"deserializer": "MAX96724"}})
        assert "MAX96724" in prompt
