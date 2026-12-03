"""用例生成：UDDF 平台配置解析。"""
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_BACKEND_DIR = _HERE.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.api.casegen_routes import (  # noqa: E402
    _is_uddf_config,
    _parse_uddf_platform_configs,
)


def _sample_uddf():
    return {
        "deserializers": [
            {"name": "MAX96712", "i2cAddress": "0x29"},
        ],
        "serializers": [
            {"name": "MAX9295D", "i2cAddress": "0x42"},
        ],
        "imageSensors": [
            {
                "name": "SC533HGS_LEFT",
                "i2cAddress": "0x30",
                "virtualChannels": [{"width": 2592, "height": 1942, "fps": 30.0}],
            },
        ],
        "platformTransportSettings": [
            {
                "name": "jetson-thor",
                "enableMasks": ["0x1111", "0x1111"],
                "transportSettings": [
                    {
                        "name": "AB",
                        "csiPort": "csi-ab",
                        "phyMode": "dphy",
                        "deserInfo": {"name": "Max96712GmslDeserializer", "i2cAddress": "0x29"},
                        "groupInitProg": True,
                    },
                    {
                        "name": "CD",
                        "csiPort": "csi-cd",
                        "phyMode": "dphy",
                        "deserInfo": {"name": "Max96712GmslDeserializer", "i2cAddress": "0x29"},
                    },
                ],
            },
        ],
        "cameraConfigs": [
            {
                "name": "DUAL_CFG",
                "description": "双 sensor 模组测试配置",
                "cameraModules": [
                    {"name": "DUAL_MODULE", "linkIndex": 0, "transportIndex": 0},
                    {"name": "DUAL_MODULE", "linkIndex": 1, "transportIndex": 0},
                    {"name": "DUAL_MODULE", "linkIndex": 0, "transportIndex": 1},
                    {"name": "DUAL_MODULE", "linkIndex": 1, "transportIndex": 1},
                ],
            },
            {
                "name": "DUAL_MODULE",
                "moduleDriverName": "DUAL",
                "serInfo": {"name": "MAX9295D", "i2cAddress": "0x42"},
                "sensorInfo": [
                    {"name": "SC533HGS_LEFT", "i2cAddress": "0x30", "id": 0},
                    {"name": "SC533HGS_LEFT", "i2cAddress": "0x32", "id": 1},
                ],
            },
            {
                "name": "SINGLE_CFG",
                "cameraModules": [
                    {"name": "DUAL_MODULE", "linkIndex": 0, "transportIndex": 0},
                ],
            },
        ],
    }


def test_is_uddf_config_detection():
    assert _is_uddf_config(_sample_uddf()) is True
    assert _is_uddf_config({"platformConfigs": [{}]}) is False
    assert _is_uddf_config({"platformTransportSettings": []}) is False


def test_uddf_only_topology_configs_become_platforms():
    configs = _parse_uddf_platform_configs(_sample_uddf())
    names = [config["name"] for config in configs]
    # 模组定义（DUAL_MODULE）不应成为一个可选平台配置
    assert names == ["DUAL_CFG", "SINGLE_CFG"]


def test_uddf_dual_sensor_expands_per_link():
    config = _parse_uddf_platform_configs(_sample_uddf())[0]
    # 4 个 link + 每个 link 两个 sensor = 8 台相机
    assert config["module_count"] == 8
    assert config["group_count"] == 2
    group_a = config["groups"][0]
    assert group_a["group"] == "A"
    assert group_a["csi_port"] == "csi-ab"
    assert group_a["phy_mode"] == "dphy"
    assert group_a["deserializer"] == "Max96712GmslDeserializer"
    assert group_a["group_init_prog"] is True
    assert group_a["enable_mask"] == "0x1111"
    assert len(group_a["cameras"]) == 4
    link0 = [row for row in group_a["cameras"] if row["link_index"] == 0]
    assert len(link0) == 2
    assert [row["sensor_index"] for row in link0] == [0, 1]
    assert {row["sensor_id"] for row in link0} == {0, 1}
    assert link0[0]["serializer"] == "MAX9295D"
    assert link0[0]["sensor_i2c"] == "0x30"
    assert link0[1]["sensor_i2c"] == "0x32"


def test_uddf_single_transport_uses_one_group():
    config = _parse_uddf_platform_configs(_sample_uddf())[1]
    assert config["group_count"] == 1
    assert config["groups"][0]["group_index"] == 0
    assert config["topology"][0]["group"] == "A"
    assert config["topology"][0]["mask_bit"] == "0x1"


def test_uddf_multiple_platform_settings_are_prefixed():
    raw = _sample_uddf()
    raw["platformTransportSettings"].append({
        "name": "another-board",
        "enableMasks": ["0x1111"],
        "transportSettings": [
            {"csiPort": "csi-ab", "phyMode": "dphy", "deserInfo": {"name": "MAX96712"}},
        ],
    })
    configs = _parse_uddf_platform_configs(raw)
    names = [config["name"] for config in configs]
    assert names == [
        "jetson-thor:DUAL_CFG",
        "jetson-thor:SINGLE_CFG",
        "another-board:DUAL_CFG",
        "another-board:SINGLE_CFG",
    ]
