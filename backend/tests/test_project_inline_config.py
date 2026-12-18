"""项目内联配置：判据与板卡凭据都存在 project.json 里，不依赖 yaml。

用户要求：平台配置全部在界面填，落一个文件（project.json），密码明文可接受。
要求：
- 内联配置未填时行为与现在完全一致（回落 defaults，这正是"后路"）
- 内联配置是 dict 时，按 defaults → 板卡 → 项目 的顺序深合并，与文件层语义相同
- 内联板卡凭据能被 ___resolve_board_credentials 识别，来源标为 board
- 内联配置非法（类型不对）时回落 defaults，不抛异常
"""
from __future__ import annotations

import shutil
import tempfile

import pytest
from fastapi.testclient import TestClient

from app.core import creator_store, profile_schema, test_profile

SESSION_HEADER = {"X-Session-ID": "c" * 32}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    from app.main import app

    return TestClient(app)


@pytest.fixture()
def test_project(client):
    res = client.post("/api/projects", json={"name": "内联配置", "type": "test"},
                      headers=SESSION_HEADER)
    assert res.status_code == 200, res.text
    return res.json()


class TestLoadProfileInline:
    def test_empty_returns_defaults(self):
        base = test_profile.load_profile("")
        assert test_profile.load_profile({}) == base
        assert test_profile.load_profile(None) == base

    def test_inline_override_merges_over_defaults(self):
        prof = test_profile.load_profile({"oracles": {"fps": {"stable_min": 25.0}}})
        # defaults 的其它键仍在
        assert prof["criterion_mapping"]["log_keyword_present"]["threshold"] == 0.8
        assert prof["oracles"]["fps"]["stable_min"] == 25.0
        # defaults 的 fps.tolerance 未被内联覆盖时保留
        assert prof["oracles"]["fps"]["tolerance"] == 0.2

    def test_inline_scalar_overrides_defaults(self):
        prof = test_profile.load_profile({"oracle_gate": "on"})
        assert test_profile.oracle_gate_enabled(prof) is True

    def test_inline_board_section_is_merged_as_board_layer(self):
        prof = test_profile.load_profile({"board": {"host": "nvidia@10.0.0.9", "password": "pw"}})
        assert prof["board"]["host"] == "nvidia@10.0.0.9"
        assert prof["board"]["password"] == "pw"
        # 不是把 board 段当作引用字符串吞掉
        assert isinstance(prof["board"], dict)

    def test_inline_board_overridden_by_project_layer(self):
        prof = test_profile.load_profile({
            "board": {"host": "nvidia@10.0.0.9"},
            "oracles": {"duration": {"min_seconds": 3600}},
        })
        assert prof["board"]["host"] == "nvidia@10.0.0.9"
        assert prof["oracles"]["duration"]["min_seconds"] == 3600

    @pytest.mark.parametrize("bad", ["not-a-dict", 42, []])
    def test_non_dict_inline_falls_back(self, bad):
        assert test_profile.load_profile(bad) == test_profile.load_profile("")

    def test_missing_file_path_still_falls_back(self):
        assert test_profile.load_profile("projects/__nope__.yaml") == test_profile.load_profile("")


class TestLoadBoardInline:
    def test_dict_passthrough(self):
        board = {"board": {"host": "1.2.3.4"}, "name": "inline"}
        assert test_profile.load_board(board) == board

    def test_empty_dict(self):
        assert test_profile.load_board({}) == {}

    def test_still_accepts_string_ref(self):
        # 既有字符串引用不能被破坏
        assert test_profile.load_board("__nope__") == {}

    @pytest.mark.parametrize("bad", [None, 42, []])
    def test_non_dict_falls_back(self, bad):
        assert test_profile.load_board(bad) == {}


class TestInlineBoardCredentials:
    def test_credentials_prefer_inline_board(self):
        board = {"board": {"host": "nvidia@1.2.3.4", "password": "inline-pw", "port": 2222}}
        cred = profile_schema.resolve_board_credentials(board, None)
        assert cred["host"] == "1.2.3.4"
        assert cred["username"] == "nvidia"
        assert cred["password"] == "inline-pw"
        assert cred["host_source"] == "board"
        assert cred["password_source"] == "board"
        assert cred["port"] == 2222


class TestProjectCriteriaStorage:
    def test_default_test_has_criteria(self):
        block = creator_store._default_test()
        assert block["criteria"] == {}

    def test_create_project_keeps_criteria(self):
        proj = creator_store.create_project(
            "内联配置项目", "test",
            test={"criteria": {"oracle_gate": "on", "oracles": {"fps": {"stable_min": 25}}}},
        )
        try:
            assert proj["test"]["criteria"]["oracle_gate"] == "on"
            assert proj["test"]["criteria"]["oracles"]["fps"]["stable_min"] == 25
        finally:
            creator_store.delete_project(proj["project_id"])

    def test_criteria_is_isolated_per_project(self):
        a = creator_store.create_project("A", "test", test={"criteria": {"oracle_gate": "on"}})
        b = creator_store.create_project("B", "test")
        try:
            assert b["test"]["criteria"] == {}
            # 改 A 的 criteria 不能污染 B
            a["test"]["criteria"]["oracles"] = {"fps": {"stable_min": 1}}
            creator_store.save_project(a)
            assert creator_store.get_project(b["project_id"])["test"]["criteria"] == {}
        finally:
            creator_store.delete_project(a["project_id"])
            creator_store.delete_project(b["project_id"])

    def test_migration_adds_criteria_to_legacy_project(self):
        legacy = {"project_id": "legacy1", "project_type": "test", "test": {"profile": ""}}
        block = creator_store._migrate_test_inplace(legacy)
        assert block["criteria"] == {}


class TestProjectCriteriaResolution:
    def test_project_criteria_beats_profile_file_ref(self):
        """内联配置存在时优先于 test.profile 字符串（多份配置只留一份真相）。"""
        from app.core import test_profile as tp

        proj = {"test": {"profile": "", "criteria": {"oracle_gate": "on"}}}
        resolved = tp.load_profile(profile_schema.project_criteria_ref(proj))
        assert tp.oracle_gate_enabled(resolved) is True

    def test_empty_criteria_keeps_old_behaviour(self):
        proj = {"test": {"profile": "", "criteria": {}}}
        ref = profile_schema.project_criteria_ref(proj)
        assert ref == ""
        assert test_profile.load_profile(ref) == test_profile.load_profile("")


class TestCriteriaAPI:
    def test_get_defaults_when_empty(self, client, test_project):
        pid = test_project["project_id"]
        res = client.get(f"/api/projects/{pid}/criteria", headers=SESSION_HEADER)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["criteria"] == {}
        assert body["gate_mode"] == "off"
        assert body["source"] == "file"

    def test_put_then_get_roundtrip(self, client, test_project):
        pid = test_project["project_id"]
        criteria = {
            "oracle_gate": "on",
            "oracles": {"fps": {"stable_min": 25.0}, "duration": {"min_seconds": 28800}},
            "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": 0.9}},
            "board": {"host": "nvidia@10.1.2.3", "password": "pw", "workdir": "/root/cam"},
        }
        res = client.put(f"/api/projects/{pid}/criteria",
                         json={"criteria": criteria}, headers=SESSION_HEADER)
        assert res.status_code == 200, res.text
        assert res.json()["gate_mode"] == "on"

        got = client.get(f"/api/projects/{pid}/criteria", headers=SESSION_HEADER).json()
        assert got["criteria"] == criteria
        assert got["source"] == "inline"
        assert got["resolved"]["oracles"]["fps"]["stable_min"] == 25.0
        # defaults 里没被覆盖的键仍在
        assert got["resolved"]["criterion_mapping"]["return_code_zero"]["oracle"] == "return_code"

    def test_put_empty_clears_and_restores_defaults(self, client, test_project):
        pid = test_project["project_id"]
        client.put(f"/api/projects/{pid}/criteria",
                   json={"criteria": {"oracle_gate": "on"}}, headers=SESSION_HEADER)
        res = client.put(f"/api/projects/{pid}/criteria", json={"criteria": {}},
                         headers=SESSION_HEADER)
        assert res.status_code == 200
        assert res.json()["gate_mode"] == "off"

    def test_put_rejects_non_object(self, client, test_project):
        pid = test_project["project_id"]
        res = client.put(f"/api/projects/{pid}/criteria",
                         json={"criteria": ["nope"]}, headers=SESSION_HEADER)
        assert res.status_code == 400

    def test_put_unknown_project_404(self, client):
        res = client.put("/api/projects/__missing__/criteria",
                         json={"criteria": {}}, headers=SESSION_HEADER)
        assert res.status_code == 404

    def test_credentials_use_inline_board(self, client, test_project):
        pid = test_project["project_id"]
        client.put(f"/api/projects/{pid}/criteria", json={"criteria": {
            "board": {"host": "nvidia@10.9.9.9", "password": "inline", "workdir": "/root/cam"},
        }}, headers=SESSION_HEADER)
        res = client.get("/api/profiles/credentials",
                         params={"project_id": pid}, headers=SESSION_HEADER)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["host"] == "10.9.9.9"
        assert body["username"] == "nvidia"
        assert body["password"] == "inline"
        assert body["password_source"] == "board"
        assert body["criteria_source"] == "inline"

    def test_inline_criteria_wins_over_profile_ref(self, client, test_project):
        """内联存在时 profile 文件引用被忽略，避免两份配置互相打架。"""
        pid = test_project["project_id"]
        client.put(f"/api/projects/{pid}/profile", json={"profile": "projects/whatever.yaml"},
                   headers=SESSION_HEADER)
        client.put(f"/api/projects/{pid}/criteria", json={"criteria": {"oracle_gate": "on"}},
                   headers=SESSION_HEADER)
        body = client.get(f"/api/projects/{pid}/criteria", headers=SESSION_HEADER).json()
        assert body["source"] == "inline"
        assert body["gate_mode"] == "on"


class TestExecutorInline:
    """执行器直接吃内联 dict，不需要经过任何 yaml 文件。"""

    def test_executor_accepts_inline_criteria_dict(self):
        from app.core.executor_adapter import ExecutorAdapter

        ex = ExecutorAdapter(
            None, None,
            profile={"oracle_gate": "on", "oracles": {"fps": {"stable_min": 25}}},
            board={"host": "nvidia@1.2.3.4", "password": "pw"},
        )
        assert ex.profile["oracle_gate"] == "on"
        # defaults 的 tolerance 没有被内联覆盖时保留
        assert ex.profile["oracles"]["fps"]["tolerance"] == 0.2
        assert ex.profile["oracles"]["fps"]["stable_min"] == 25
        # 扁平板卡字段被归一化成板卡层形状
        assert ex.board_profile["board"]["host"] == "nvidia@1.2.3.4"


class TestResolvePreview:
    """合并预览必须反映真正生效的那份配置，否则页面上显示一套、执行用另一套。"""

    def test_resolve_uses_inline_criteria(self, client, test_project):
        pid = test_project["project_id"]
        client.put(f"/api/projects/{pid}/criteria", json={"criteria": {
            "oracle_gate": "on",
            "oracles": {"fps": {"stable_min": 25.0}},
        }}, headers=SESSION_HEADER)
        body = client.get("/api/profiles/resolve",
                          params={"project_id": pid}, headers=SESSION_HEADER).json()
        assert body["source"] == "inline"
        assert body["merged"]["oracle_gate"] == "on"
        assert body["merged"]["oracles"]["fps"]["stable_min"] == 25.0
        # 内联配置里的键也要能被标成"生效/不生效"
        assert body["keys"]["oracles.fps.stable_min"]["applied"] is True

    def test_resolve_without_inline_stays_file_based(self, client, test_project):
        pid = test_project["project_id"]
        body = client.get("/api/profiles/resolve",
                          params={"project_id": pid}, headers=SESSION_HEADER).json()
        assert body["source"] == "file"
        assert body["merged"]["name"] == "defaults"


class TestFaultKeywords:
    """项目级故障关键字：界面上填几个词，日志里出现就判 Fail。"""

    def test_no_keywords_is_noop(self):
        from app.core import profile_oracle_gate as gate
        assert gate.check({"oracle_gate": "on"}, "任意用例", output="ERROR x") is None

    def test_keyword_hit_blocks(self):
        from app.core import profile_oracle_gate as gate
        verdict = gate.check(
            {"oracle_gate": "on", "fault_keywords": ["CAM_ERR", "FUSA error"]},
            "任意用例", output="boot ok\nCAM_ERR timeout\n")
        assert verdict is not None
        assert verdict["passed"] is False
        assert verdict["oracle"] == "fault_keyword"
        assert "CAM_ERR" in verdict["reason"]

    def test_case_insensitive_match(self):
        from app.core import profile_oracle_gate as gate
        verdict = gate.check({"oracle_gate": "on", "fault_keywords": ["overflow"]},
                             "x", output="BUFFER OVERFLOW happened")
        assert verdict is not None

    def test_gate_off_ignores_keywords(self):
        from app.core import profile_oracle_gate as gate
        assert gate.check({"fault_keywords": ["CAM_ERR"]}, "x", output="CAM_ERR") is None

    def test_blank_and_non_string_entries_ignored(self):
        from app.core import profile_oracle_gate as gate
        assert gate.check({"oracle_gate": "on", "fault_keywords": ["", "  ", 42, None]},
                          "x", output="nothing bad") is None

    def test_keywords_accept_comma_string(self):
        """界面可能提交逗号分隔字符串，也要能用。"""
        from app.core import profile_oracle_gate as gate
        verdict = gate.check({"oracle_gate": "on", "fault_keywords": "CAM_ERR, ,SENSOR_LOST"},
                             "x", output="sensor_lost")
        assert verdict is not None
        assert "SENSOR_LOST" in verdict["reason"]
