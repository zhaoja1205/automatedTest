"""平台 JSON → 板卡 profile 骨架（Phase 3.1）。

生成只做确定性部分：host / workdir / board_type / middle 结构、从
``*_platform.json`` 提取的组件型号。实测字段（哪些 mask 位真能起流、
每位的失败码）是物理事实，生成器一律留 ``★`` 占位，绝不凭空填。
"""
import os
import sys

import yaml

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.profile_gen import (  # noqa: E402
    PENDING_MARK,
    generate_board_skeleton,
)

PLATFORM = {
    "platformConfigs": [
        {
            "name": "MIXGROUP_HIRAINBOWNEO_CPHY",
            "description": "Hirain BowNeo 4-lane CPHY",
            "enableMasks": ["0x1111", "0x1111", "0x1111", "0x1111"],
            "deviceBlocks": [
                {
                    "csiPort": "csi-ab",
                    "phyMode": "cphy",
                    "deserializer": "MAX96724_Fusa_nv",
                    "cameraModules": [
                        {
                            "linkIndex": 0,
                            "name": "PANGU_IMX728_30F",
                            "serializers": [{"name": "MAX96717"}],
                            "sensors": [{"id": 0, "name": "IMX728"}],
                        }
                    ],
                }
            ],
        }
    ]
}


def test_skeleton_extracts_component_models():
    skel = generate_board_skeleton(PLATFORM, name="hirain_draft")
    comp = skel["components"]
    assert comp["deserializer"] == "MAX96724"
    assert comp["serializer"] == "MAX96717"
    assert comp["sensors_available"] == ["IMX728"]


def test_skeleton_strips_vendor_suffix_from_deserializer():
    """MAX96724_Fusa_nv → MAX96724：后缀是驱动变体名，不是型号。"""
    assert generate_board_skeleton(PLATFORM)["components"]["deserializer"] == "MAX96724"


def test_skeleton_leaves_measured_fields_pending():
    skel = generate_board_skeleton(PLATFORM, name="draft")
    assert skel["usable_mask_positions"] == []
    pending = set(skel["pending_fields"])
    assert "usable_mask_positions" in pending
    assert "mask_positions" in pending
    assert "board.host" in pending


def test_skeleton_host_and_workdir_are_pending_or_given():
    skel = generate_board_skeleton(PLATFORM, name="draft")
    assert skel["board"]["host"] == PENDING_MARK
    assert skel["board"]["board_type"] == "linux"
    # 给定 host 时直接写入，不再留占位
    skel2 = generate_board_skeleton(PLATFORM, name="draft", host="nvidia@192.168.1.9")
    assert skel2["board"]["host"] == "nvidia@192.168.1.9"
    assert "board.host" not in skel2["pending_fields"]


def test_skeleton_carries_platform_config_name():
    skel = generate_board_skeleton(PLATFORM, name="draft")
    assert skel["board"]["platform_config"] == "MIXGROUP_HIRAINBOWNEO_CPHY"


def test_skeleton_inherits_defaults_and_sets_name():
    skel = generate_board_skeleton(PLATFORM, name="draft")
    assert skel["inherit"] == "defaults"
    assert skel["name"] == "draft"


def test_skeleton_middle_block_present_and_disabled():
    skel = generate_board_skeleton(PLATFORM, name="draft")
    assert skel["middle"]["use_middle"] is False


def test_skeleton_collects_sensors_from_all_blocks():
    platform = {
        "platformConfigs": [
            {
                "name": "P1",
                "deviceBlocks": [
                    {"deserializer": "MAX96712", "cameraModules": [
                        {"sensors": [{"name": "IMX623"}]}]},
                    {"deserializer": "MAX96712", "cameraModules": [
                        {"sensors": [{"name": "IMX728V3"}, {"name": "IMX623"}]}]},
                ],
            }
        ]
    }
    comp = generate_board_skeleton(platform, name="multi")["components"]
    assert comp["deserializer"] == "MAX96712"
    assert comp["sensors_available"] == ["IMX623", "IMX728V3"]


def test_skeleton_handles_empty_and_invalid_platform():
    for payload in ({}, {"platformConfigs": []}, {"platformConfigs": [{}]}):
        skel = generate_board_skeleton(payload, name="empty")
        assert skel["components"]["deserializer"] == ""
        assert skel["components"]["sensors_available"] == []
        assert "components.deserializer" in skel["pending_fields"]


def test_skeleton_uddf_style_platform():
    uddf = {
        "deserializers": [{"name": "MAX96724"}],
        "imageSensors": [{"name": "OX01G10"}],
        "platformTransportSettings": [
            {"deserInfo": {"name": "MAX96724"}, "phyMode": "dphy"}
        ],
    }
    comp = generate_board_skeleton(uddf, name="uddf")["components"]
    assert comp["deserializer"] == "MAX96724"
    assert "OX01G10" in comp["sensors_available"]


class TestSaveDraft:
    def _skeleton(self):
        return generate_board_skeleton(PLATFORM, name="draft-board", host="10.0.0.1")

    def test_writes_into_drafts_dir(self, tmp_path, monkeypatch):
        import app.core.test_profile as tp
        from app.core.profile_gen import save_draft

        monkeypatch.setattr(tp, "PROFILES_DIR", str(tmp_path))
        out = save_draft(self._skeleton())
        assert out["path"].startswith("_drafts/boards/")
        written = tmp_path / out["path"]
        assert written.is_file()
        data = yaml.safe_load(written.read_text(encoding="utf-8"))
        assert "pending_fields" not in data
        assert data["board"]["host"] == "10.0.0.1"

    def test_never_overwrites(self, tmp_path, monkeypatch):
        import app.core.test_profile as tp
        from app.core.profile_gen import save_draft

        monkeypatch.setattr(tp, "PROFILES_DIR", str(tmp_path))
        first = save_draft(self._skeleton())
        second = save_draft(self._skeleton())
        assert first["path"] != second["path"]
        assert (tmp_path / first["path"]).is_file()
        assert (tmp_path / second["path"]).is_file()

    def test_rejects_unknown_layer(self, tmp_path, monkeypatch):
        import pytest

        import app.core.test_profile as tp
        from app.core.profile_gen import save_draft

        monkeypatch.setattr(tp, "PROFILES_DIR", str(tmp_path))
        with pytest.raises(ValueError):
            save_draft(self._skeleton(), layer="defaults")

    def test_drafts_not_listed_as_profiles(self, tmp_path, monkeypatch):
        from app.core import profile_schema
        from app.core.profile_gen import save_draft

        monkeypatch.setattr(profile_schema, "PROFILES_DIR", str(tmp_path))
        save_draft(self._skeleton())
        listed = profile_schema.list_profiles()
        assert listed["boards"] == []
