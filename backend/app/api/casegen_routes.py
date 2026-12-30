"""
生成测试用例模块 API 路由。

提供平台配置文件的读取与解析，用于第二步选择平台配置并推导硬件拓扑。
支持两种格式：
- platformConfigs 格式（如 predev_mixgroup_platform.json）
- UDDF 格式（cameraConfigs / platformTransportSettings，如 ZJ_mixgroup_platform.json）
"""
import asyncio
import json
import os
import re
import shutil
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.config_store import ConfigStore
from app.core.test_case import AIConfig
from app.core.unit_modules import (
    UNIT_MODULE_CATEGORIES,
    canonical_category,
    strip_device_numbering,
)

router = APIRouter()

# 配置文件路径为相对路径时，相对于 backend/ 目录解析
_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MAX_CONFIG_BYTES = 5 * 1024 * 1024

_global_config_store = ConfigStore(base_dir="runtime")


def _get_ai_service():
    """按全局 AI 配置创建 AIService（与 ASPICE 模块共用同一份配置）。"""
    from app.ai.service import AIService
    ai_config = _global_config_store.load("ai_config", AIConfig, AIConfig())
    return AIService(ai_config.model_dump())


class ParsePlatformConfigRequest(BaseModel):
    path: str


def _index_letter(index: int) -> str:
    return chr(ord("A") + index) if 0 <= index < 26 else str(index)


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def _parse_camera(camera: dict, fallback_index: int) -> dict:
    link_index = camera.get("linkIndex", fallback_index)
    try:
        link_index = int(link_index)
    except (TypeError, ValueError):
        link_index = fallback_index

    serializers = _as_list(camera.get("serializers"))
    serializer = camera.get("serializer") or (serializers[0] if serializers else {})
    sensors = _as_list(camera.get("sensors"))
    sensor = sensors[0] if sensors else {}

    mask_bit = f"0x{1 << (link_index * 4):x}" if 0 <= link_index < 4 else ""

    return {
        "link_index": link_index,
        "module": camera.get("name", "") or "",
        "serializer": serializer.get("name", "") or "",
        "serializer_i2c": serializer.get("i2cAddress", "") or "",
        "serializer_virtual_i2c": serializer.get("virtualI2CAddress", "") or "",
        "sensor": sensor.get("name", "") or "",
        "sensor_i2c": sensor.get("virtualI2CAddress", "") or "",
        "sensor_id": sensor.get("id"),
        "mask_bit": mask_bit,
    }


def _parse_platform_config(config: dict, index: int) -> dict:
    """把单个 platformConfig 归一化为前端易用的结构。"""
    enable_masks = _as_list(config.get("enableMasks") or config.get("enable_masks"))
    blocks = _as_list(config.get("deviceBlocks") or config.get("device_blocks"))

    groups = []
    topology = []
    for block_index, block in enumerate(blocks):
        group = _index_letter(block_index)
        mask = enable_masks[block_index] if block_index < len(enable_masks) else ""
        cameras = [
            _parse_camera(camera, ci)
            for ci, camera in enumerate(
                _as_list(block.get("cameraModules") or block.get("camera_modules"))
            )
            if isinstance(camera, dict)
        ]
        group_info = {
            "group_index": block_index,
            "group": group,
            "enable_mask": mask,
            "csi_port": block.get("csiPort", "") or "",
            "phy_mode": block.get("phyMode", "") or "",
            "deserializer": block.get("deserializer", "") or "",
            "simulator_mode": bool(block.get("simulatorMode", False)),
            "passive_mode": bool(block.get("passiveMode", False)),
            "homogenous_modules": bool(block.get("homogenousModules", False)),
            "group_init_prog": bool(block.get("groupInitProg", False)),
            "cameras": cameras,
        }
        groups.append(group_info)
        for camera in cameras:
            topology.append({
                "group": group,
                "group_index": block_index,
                "group_mask": mask,
                "csi_port": group_info["csi_port"],
                "phy_mode": group_info["phy_mode"],
                "deserializer": group_info["deserializer"],
                **camera,
            })

    return {
        "name": config.get("name", "") or f"platform_{index}",
        "description": config.get("description", "") or "",
        "enable_masks": enable_masks,
        "group_count": len(groups),
        "module_count": len(topology),
        "groups": groups,
        "topology": topology,
    }


# ============================================================================
# UDDF 格式平台配置（如 ZJ_mixgroup_platform.json）
#
# UDDF 用一组平铺的顶层数组描述硬件：
#   deserializers / serializers / imageSensors
#   platformTransportSettings（平台 + transportSettings，相当于 Group）
#   cameraConfigs（两种条目：
#       - 含 cameraModules：整机拓扑，引用下面的模组定义；
#       - 含 serInfo / sensorInfo：模组定义）
#
# 这里把它们归一化成与 platformConfigs 相同的结构（groups / topology），
# 供前端沿用现有的选择与用例生成流程。
# ============================================================================

def _is_uddf_config(raw: dict) -> bool:
    """判断是否为 UDDF 顶层结构（存在 cameraConfigs / platformTransportSettings）。"""
    if not isinstance(raw, dict):
        return False
    if raw.get("cameraConfigs") or raw.get("camera_configs"):
        return True
    return bool(raw.get("platformTransportSettings") or raw.get("platform_transport_settings"))


def _uddf_module_definition_lookup(camera_configs: list) -> dict:
    """收集 cameraConfigs 中的模组定义（含 serInfo / sensorInfo 的条目）。

    含非空 cameraModules 的条目是整机拓扑，不作为模组定义。
    """
    lookup: dict[str, dict] = {}
    for entry in camera_configs:
        if not isinstance(entry, dict):
            continue
        if _as_list(entry.get("cameraModules") or entry.get("camera_modules")):
            continue
        name = str(entry.get("name") or "").strip()
        if name and (entry.get("serInfo") or entry.get("sensorInfo")
                     or entry.get("ser_info") or entry.get("sensor_info")):
            lookup[name] = entry
    return lookup


def _uddf_camera_rows(
    camera_modules: list,
    module_lookup: dict,
) -> dict[int, list[dict]]:
    """按 transportIndex 分组，把 cameraModules 展开成相机拓扑行。

    一个模组可能挂多个 sensor（如 OFILM_SC533HGS_DUAL），这里为每个 sensor
    生成一行；sensor_index 用于前端区分同一 link 上的多台相机。
    """
    grouped: dict[int, list[dict]] = {}
    for position, camera in enumerate(camera_modules):
        if not isinstance(camera, dict):
            continue
        transport_index = _to_int(camera.get("transportIndex"), 0)
        if transport_index is None or transport_index < 0:
            transport_index = 0
        grouped.setdefault(transport_index, []).append((position, camera))

    result: dict[int, list[dict]] = {}
    for transport_index, items in grouped.items():
        rows: list[dict] = []
        for local_index, (_position, camera) in enumerate(items):
            link_index = _to_int(camera.get("linkIndex"), local_index)
            if link_index is None or link_index < 0:
                link_index = local_index

            module_name = str(camera.get("name") or "").strip()
            definition = module_lookup.get(module_name) or {}
            serializer = (
                definition.get("serInfo")
                or definition.get("ser_info")
                or camera.get("serInfo")
                or {}
            )
            if not isinstance(serializer, dict):
                serializer = {}
            sensors = _as_list(
                definition.get("sensorInfo")
                or definition.get("sensor_info")
                or camera.get("sensors")
            )
            if not sensors:
                sensors = [{}]

            mask_bit = f"0x{1 << (link_index * 4):x}" if 0 <= link_index < 4 else ""

            for sensor_index, sensor in enumerate(sensors):
                if not isinstance(sensor, dict):
                    sensor = {}
                rows.append({
                    "link_index": link_index,
                    "module": module_name,
                    "serializer": str(serializer.get("name") or "") or "",
                    "serializer_i2c": str(
                        serializer.get("i2cAddress")
                        or serializer.get("i2c_address") or ""
                    ) or "",
                    "serializer_virtual_i2c": str(
                        serializer.get("virtualI2CAddress")
                        or serializer.get("virtual_i2c_address") or ""
                    ) or "",
                    "sensor": str(sensor.get("name") or "") or "",
                    "sensor_i2c": str(
                        sensor.get("virtualI2CAddress")
                        or sensor.get("i2cAddress")
                        or sensor.get("i2c_address") or ""
                    ) or "",
                    "sensor_id": sensor.get("id"),
                    "sensor_index": sensor_index,
                    "mask_bit": mask_bit,
                })
        result[transport_index] = rows
    return result


def _build_uddf_platform_config(
    topology_config: dict,
    module_lookup: dict,
    transport_settings: list,
    enable_masks: list,
    platform_name: str,
    name_prefix: str,
) -> dict:
    """把 UDDF 中一个整机拓扑条目归一化成平台配置。"""
    camera_modules = _as_list(
        topology_config.get("cameraModules")
        or topology_config.get("camera_modules")
    )
    rows_by_transport = _uddf_camera_rows(camera_modules, module_lookup)

    groups = []
    topology = []
    for transport_index in sorted(rows_by_transport):
        transport = (
            transport_settings[transport_index]
            if 0 <= transport_index < len(transport_settings)
            and isinstance(transport_settings[transport_index], dict)
            else {}
        )
        deser_info = transport.get("deserInfo") or transport.get("deser_info") or {}
        deserializer = (
            str(deser_info.get("name") or "") if isinstance(deser_info, dict)
            else str(deser_info or "")
        )
        mask = (
            str(enable_masks[transport_index] or "")
            if transport_index < len(enable_masks) else ""
        )
        group = _index_letter(transport_index)
        cameras = rows_by_transport[transport_index]

        group_info = {
            "group_index": transport_index,
            "group": group,
            "enable_mask": mask,
            "csi_port": str(transport.get("csiPort") or "") or "",
            "phy_mode": str(transport.get("phyMode") or "") or "",
            "deserializer": deserializer,
            "simulator_mode": bool(transport.get("simulatorMode", False)),
            "passive_mode": bool(transport.get("passiveMode", False)),
            "homogenous_modules": bool(transport.get("homogenousModules", False)),
            "group_init_prog": bool(transport.get("groupInitProg", False)),
            "cameras": cameras,
        }
        groups.append(group_info)
        for camera in cameras:
            topology.append({
                "group": group,
                "group_index": transport_index,
                "group_mask": mask,
                "csi_port": group_info["csi_port"],
                "phy_mode": group_info["phy_mode"],
                "deserializer": deserializer,
                **camera,
            })

    base_name = str(topology_config.get("name") or "").strip() or "platform"
    name = f"{name_prefix}:{base_name}" if name_prefix else base_name
    description = str(topology_config.get("description") or "") or ""
    if platform_name and name_prefix:
        description = f"[{platform_name}] {description}".strip()

    return {
        "name": name,
        "description": description,
        "enable_masks": [str(mask or "") for mask in enable_masks],
        "group_count": len(groups),
        "module_count": len(topology),
        "groups": groups,
        "topology": topology,
    }


def _parse_uddf_platform_configs(raw: dict) -> list[dict]:
    """解析 UDDF 文件，返回归一化后的 platform_configs 列表。

    若存在多个 platformTransportSettings，则为每个平台 × 每个整机拓扑
    各生成一个平台配置，并在名称前加平台名区分。
    """
    camera_configs = _as_list(raw.get("cameraConfigs") or raw.get("camera_configs"))
    module_lookup = _uddf_module_definition_lookup(camera_configs)
    topology_configs = [
        entry for entry in camera_configs
        if isinstance(entry, dict)
        and _as_list(entry.get("cameraModules") or entry.get("camera_modules"))
    ]

    platform_settings = _as_list(
        raw.get("platformTransportSettings")
        or raw.get("platform_transport_settings")
    )
    if not platform_settings:
        platform_settings = [{}]

    multiple_platforms = len(platform_settings) > 1
    parsed: list[dict] = []
    for platform in platform_settings:
        if not isinstance(platform, dict):
            platform = {}
        transport_settings = _as_list(
            platform.get("transportSettings")
            or platform.get("transport_settings")
        )
        enable_masks = _as_list(
            platform.get("enableMasks") or platform.get("enable_masks")
        )
        platform_name = str(platform.get("name") or "").strip()
        for topology_config in topology_configs:
            parsed.append(_build_uddf_platform_config(
                topology_config,
                module_lookup,
                transport_settings,
                enable_masks,
                platform_name,
                platform_name if multiple_platforms else "",
            ))
    return parsed


def _resolve_path(path: str) -> str:
    path = (path or "").strip()
    if not path:
        raise HTTPException(status_code=400, detail="请提供配置文件路径")
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        path = os.path.join(_BACKEND_ROOT, path)
    path = os.path.abspath(path)

    if not path.lower().endswith(".json"):
        raise HTTPException(status_code=400, detail="仅支持读取 .json 配置文件")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail=f"配置文件不存在: {path}")
    if os.path.getsize(path) > _MAX_CONFIG_BYTES:
        raise HTTPException(status_code=400, detail="配置文件超过 5MB，已拒绝读取")
    return path


@router.post("/platform-config/parse")
async def parse_platform_config(req: ParsePlatformConfigRequest):
    """读取并解析平台配置文件（platformConfigs 或 UDDF），返回硬件拓扑。"""
    path = _resolve_path(req.path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"配置文件不是合法 JSON: {exc}")
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"读取配置文件失败: {exc}")

    configs = raw.get("platformConfigs") or raw.get("platform_configs")
    if isinstance(configs, list) and configs:
        config_format = "platform_configs"
        parsed = [
            _parse_platform_config(config, index)
            for index, config in enumerate(configs)
            if isinstance(config, dict)
        ]
        if not parsed:
            raise HTTPException(
                status_code=400, detail="platformConfigs 中没有有效配置项"
            )
    elif isinstance(raw, dict) and _is_uddf_config(raw):
        # UDDF 格式：cameraConfigs + platformTransportSettings
        config_format = "uddf"
        parsed = _parse_uddf_platform_configs(raw)
        if not parsed:
            raise HTTPException(
                status_code=400,
                detail="UDDF 配置文件中的 cameraConfigs 没有可用的整机拓扑（缺少 cameraModules）",
            )
    else:
        raise HTTPException(
            status_code=400,
            detail="配置文件中未找到 platformConfigs 数组或 UDDF 的 cameraConfigs 数组",
        )

    return {
        "path": path,
        "file_name": os.path.basename(path),
        "config_format": config_format,
        "platform_configs": parsed,
    }


# ============================================================================
# Sensor 配置：读取 imageSensors 数据库（如 predev_mixgroup/imx623.json）
# ============================================================================

class ParseSensorConfigRequest(BaseModel):
    """Sensor 配置读取请求，paths 可一次传入多个文件。"""
    paths: list[str] = []


def _to_int(value, default=None) -> Optional[int]:
    try:
        if isinstance(value, bool):
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value, default=None) -> Optional[float]:
    try:
        if isinstance(value, bool):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_virtual_channel(channel: dict, index: int) -> dict:
    """把单个 virtualChannel 归一化为前端易用的结构。"""
    return {
        "index": index,
        "cfa": channel.get("cfa", "") or "",
        "embedded_top_lines": _to_int(channel.get("embeddedTopLines")),
        "embedded_bottom_lines": _to_int(channel.get("embeddedBottomLines")),
        "input_format": channel.get("inputFormat", "") or "",
        "width": _to_int(channel.get("width")),
        "height": _to_int(channel.get("height")),
        "fps": _to_float(channel.get("fps")),
        "embedded_data_type_enabled": bool(channel.get("isEmbeddedDataTypeEnabled", False)),
    }


def _parse_image_sensor(sensor: dict, index: int, path: str, file_name: str) -> dict:
    """把 imageSensors 中的一项归一化。"""
    channels = [
        _parse_virtual_channel(channel, channel_index)
        for channel_index, channel in enumerate(
            _as_list(sensor.get("virtualChannels") or sensor.get("virtual_channels"))
        )
        if isinstance(channel, dict)
    ]
    return {
        "name": sensor.get("name", "") or "",
        "description": sensor.get("description", "") or "",
        "i2c_address": sensor.get("i2cAddress", "") or sensor.get("i2c_address", "") or "",
        "virtual_channels": channels,
        "trigger_mode_enabled": bool(sensor.get("isTriggerModeEnabled", False)),
        "tpg_enabled": bool(sensor.get("isTPGEnabled", False)),
        "use_cdi_v2_api": bool(sensor.get("useCDIv2API", False)),
        "sensor_index": index,
        "source_path": path,
        "source_file": file_name,
    }


def _read_sensor_file(path: str) -> dict:
    """读取一个 sensor 配置文件，返回文件信息与其包含的全部 imageSensor。"""
    resolved = _resolve_path(path)
    try:
        with open(resolved, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"配置文件不是合法 JSON: {exc}")
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"读取配置文件失败: {exc}")

    file_name = os.path.basename(resolved)
    if isinstance(raw, list):
        sensors_raw = raw
    elif isinstance(raw, dict):
        sensors_raw = raw.get("imageSensors") or raw.get("image_sensors")
    else:
        sensors_raw = None

    if not isinstance(sensors_raw, list) or not sensors_raw:
        raise HTTPException(
            status_code=400,
            detail=f"{file_name} 中未找到 imageSensors 数组",
        )

    sensors = [
        _parse_image_sensor(sensor, index, resolved, file_name)
        for index, sensor in enumerate(sensors_raw)
        if isinstance(sensor, dict)
    ]
    if not sensors:
        raise HTTPException(status_code=400, detail=f"{file_name} 的 imageSensors 中没有有效配置项")

    return {
        "path": resolved,
        "file_name": file_name,
        "sensors": sensors,
    }


@router.post("/sensor-config/parse")
async def parse_sensor_config(req: ParseSensorConfigRequest):
    """读取并解析一个或多个 sensor 配置文件，返回文件列表与扁平的 sensor 列表。

    Sensor 配置为可选内容（允许 0 个），读取结果供后续功能测试步骤生成用例时使用。
    """
    paths = [p.strip() for p in req.paths if isinstance(p, str) and p.strip()]
    if not paths:
        raise HTTPException(status_code=400, detail="请提供至少一个 sensor 配置文件路径")

    # 去重但保持传入顺序
    unique_paths = list(dict.fromkeys(os.path.expanduser(p) for p in paths))
    files = [_read_sensor_file(p) for p in unique_paths]
    sensors = [sensor for file in files for sensor in file["sensors"]]

    return {
        "files": files,
        "sensors": sensors,
    }


# ============================================================================
# 导出阶段：将生成的用例写入 Excel 并返回下载
# ============================================================================

def _template_last_formatted_row(ws, first_row: int, last_col: int) -> int:
    """返回模板中最后一个画有边框的表格数据行。

    模板 case.xlsx 的「功能测试」Sheet 只预先绘制了固定行数的表格线，
    需要识别该区域，用例超出行数时才能按同样的样式向下扩展。
    """
    last = first_row - 1
    for row in range(first_row, ws.max_row + 1):
        for col in range(1, last_col + 1):
            border = ws.cell(row=row, column=col).border
            if any(side.style for side in (border.left, border.right, border.top, border.bottom)):
                last = row
                break
    return last


def _copy_row_style(ws, source_row: int, target_row: int, first_col: int, last_col: int, height=None):
    """把模板数据行的单元格样式（字体/边框/对齐/换行等）复制到新行。"""
    from copy import copy

    for col in range(first_col, last_col + 1):
        src = ws.cell(row=source_row, column=col)
        dst = ws.cell(row=target_row, column=col)
        if src.has_style:
            dst._style = copy(src._style)
    if height is not None:
        ws.row_dimensions[target_row].height = height


def _camera_identity(case: dict) -> str:
    """按 Group / linkIndex / 模组 / sensor 组合标识用例所属相机。"""
    return "|".join(
        str(case.get(field, "")) for field in ("group", "link_index", "module", "sensor_id")
    )


def _camera_key(case: dict) -> str:
    """提取用例所属相机的唯一标识。

    前端 ``GeneratedCase.key`` 形如 ``<测试类型>-<group_index>-<link_index>-<拓扑行号>``，
    去掉测试类型前缀后的部分即可区分同一台相机；没有 key 时退回按
    Group / linkIndex / 模组 / sensor 组合判断。
    """
    key = str(case.get("key") or "")
    if "-" in key:
        return key.split("-", 1)[1]
    return _camera_identity(case)


def _build_case_ids(
    cases: list[dict],
    prefix: str = "FT",
    group_by_key: bool = True,
) -> list[str]:
    """按相机（或压力测试相机组合）分组生成测试用例编号。

    同一相机/组合的多条用例共用第一段编号，第二段依次递增：
    FT_001_01、FT_001_02 …；下一台相机为 FT_002_01、FT_002_02 …
    压力测试使用 ST 前缀。

    ``group_by_key=False`` 时不使用 ``GeneratedCase.key``（故障测试每条故障的
    key 各不相同，但都属于同一台相机），改按 Group / linkIndex / 模组 / sensor
    组合归组，使同一相机的多条故障用例编号形如 FT_001_01 … FT_001_27。
    """
    camera_numbers: dict[str, int] = {}
    camera_sequences: dict[str, int] = {}
    case_ids: list[str] = []

    for case in cases:
        camera_key = _camera_key(case) if group_by_key else _camera_identity(case)
        if camera_key not in camera_numbers:
            camera_numbers[camera_key] = len(camera_numbers) + 1
            camera_sequences[camera_key] = 0
        camera_sequences[camera_key] += 1
        case_ids.append(
            f"{prefix}_{camera_numbers[camera_key]:03d}_{camera_sequences[camera_key]:02d}"
        )

    return case_ids


# 导出目标 Sheet 与用例表头列名映射
FUNCTIONAL_SHEET_NAME = "功能测试"
FAULT_SHEET_NAME = "故障测试"
STRESS_SHEET_NAME = "压力测试"
STABILITY_SHEET_NAME = "稳定性测试"

_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "case_id": ("测试用例id",),
    "test_type": ("测试类型",),
    "requirement_id": ("需求id",),
    "description": ("测试用例描述",),
    "prerequisites": ("前置条件",),
    "steps": ("测试步骤",),
    "expected": ("预期结果",),
    "priority": ("优先级",),
    "status": ("实际结果",),
    "judgment": ("bug", "判断依据"),
    "remarks": ("备注",),
    "test_version": ("测试版本",),
    "tester": ("实施者", "测试人员"),
    "test_date": ("测试日期",),
}

_FALLBACK_HEADERS = (
    "测试用例ID", "测试类型", "测试用例描述", "前置条件", "测试步骤",
    "预期结果", "优先级", "实际结果", "BUG", "备注", "测试版本",
    "实施者", "测试日期",
)


def _is_fault_case(case: dict) -> bool:
    """判断用例应写入「故障测试」Sheet。

    除测试类型包含「故障」外，前端故障测试生成的用例 key 统一以 ``fault-``
    开头；未来新增其它故障测试类型（测试类型名称不再含「故障」）时仍能正确
    归入「故障测试」Sheet。
    """
    if str(case.get("sheet_name") or "").strip() == FAULT_SHEET_NAME:
        return True
    if str(case.get("key") or "").startswith("fault-"):
        return True
    test_type = str(case.get("test_type") or "")
    return "故障" in test_type or "fault" in test_type.lower()


def _is_stress_case(case: dict) -> bool:
    """判断用例应写入「压力测试」Sheet。"""
    if str(case.get("sheet_name") or "").strip() == STRESS_SHEET_NAME:
        return True
    test_type = str(case.get("test_type") or "")
    return "压力" in test_type or "stress" in test_type.lower()


def _is_stability_case(case: dict) -> bool:
    """判断用例应写入「稳定性测试」Sheet。"""
    if str(case.get("sheet_name") or "").strip() == STABILITY_SHEET_NAME:
        return True
    test_type = str(case.get("test_type") or "")
    return "稳定" in test_type or "stability" in test_type.lower()


def _ensure_case_sheet(wb, sheet_name: str):
    """获取用例 Sheet；模板缺少该 Sheet 时创建一个最小可用表头。"""
    if sheet_name in wb.sheetnames:
        return wb[sheet_name]
    ws = wb.create_sheet(sheet_name)
    for column, title in enumerate(_FALLBACK_HEADERS, start=1):
        ws.cell(row=1, column=column, value=title)
    return ws


def _find_data_location(ws) -> tuple[int, int]:
    """返回 (数据起始行, 表头行)。

    模板表头为两行（合并单元格），数据从「测试用例ID」所在行的下两行开始。
    """
    for row in range(1, min(ws.max_row, 60) + 1):
        for column in range(1, ws.max_column + 1):
            value = ws.cell(row=row, column=column).value
            if value and "测试用例ID" in str(value):
                return row + 2, row
    return 15, 13


def _normalize_header(value) -> str:
    return str(value or "").strip().lower().replace(" ", "")


def _detect_column_map(ws, header_row: int) -> dict[str, int]:
    """根据表头文本识别各字段所在列，兼容「功能测试」与「压力测试」不同列布局。"""
    mapping: dict[str, int] = {}
    for row in (header_row, header_row + 1):
        for column in range(1, ws.max_column + 1):
            header = _normalize_header(ws.cell(row=row, column=column).value)
            if not header:
                continue
            for field, aliases in _COLUMN_ALIASES.items():
                if field in mapping:
                    continue
                if any(header.startswith(alias.replace(" ", "")) for alias in aliases):
                    mapping[field] = column
    return mapping


def _update_stat_formulas(ws, data_start: int, data_end: int, mapping: dict[str, int]):
    """把顶部 Total / Pass / Fail … 统计公式覆盖到本次写入的数据区。"""
    from openpyxl.utils import get_column_letter

    case_id_col = mapping.get("case_id")
    status_col = mapping.get("status")
    if not case_id_col or not status_col:
        return

    total_label = None
    for row in range(1, data_start):
        for column in range(1, ws.max_column + 1):
            value = ws.cell(row=row, column=column).value
            if str(value or "").strip() == "Total":
                total_label = ws.cell(row=row, column=column)
                break
        if total_label is not None:
            break
    if total_label is None:
        return

    id_letter = get_column_letter(case_id_col)
    status_letter = get_column_letter(status_col)
    ws.cell(
        row=total_label.row,
        column=total_label.column + 1,
        value=f"=COUNTA({id_letter}{data_start}:{id_letter}{data_end})",
    )

    label_col = total_label.column
    for row in range(1, data_start):
        label = str(ws.cell(row=row, column=label_col).value or "").strip()
        if label in {"Pass", "Fail", "NT", "BLOCK", "NA"}:
            ws.cell(
                row=row,
                column=label_col + 1,
                value=(
                    f"=COUNTIF({status_letter}{data_start}:{status_letter}{data_end},"
                    f"{ws.cell(row=row, column=label_col).coordinate})"
                ),
            )


def _update_auto_filter(ws, header_row: int, data_end: int, last_col: int, first_col: int):
    """自动筛选区域随数据行向下延伸（不缩小原有范围）。"""
    from openpyxl.utils import get_column_letter, range_boundaries

    if ws.auto_filter.ref:
        min_col, min_row, max_col, max_row = range_boundaries(ws.auto_filter.ref)
        max_row = max(max_row, data_end)
        ws.auto_filter.ref = (
            f"{get_column_letter(min_col)}{min_row}:{get_column_letter(max_col)}{max_row}"
        )
    else:
        ws.auto_filter.ref = (
            f"{get_column_letter(first_col)}{header_row}:"
            f"{get_column_letter(last_col)}{data_end}"
        )


def _write_cases_to_sheet(
    ws,
    cases: list[dict],
    case_ids: list[str],
    basic_info: dict,
) -> None:
    """按目标 Sheet 的实际列布局写入用例数据，并扩展样式 / 统计公式。"""
    from datetime import datetime

    data_start, header_row = _find_data_location(ws)
    mapping = _detect_column_map(ws, header_row)
    if not mapping:
        raise HTTPException(status_code=500, detail=f"{ws.title} 表头无法识别，导出失败")

    today_str = datetime.now().strftime("%Y-%m-%d")
    tester = basic_info.get("owner", "")
    test_version = basic_info.get("test_version", "")
    software_version = basic_info.get("software_version", "")

    for idx, case in enumerate(cases):
        row = data_start + idx
        static_values = {
            "case_id": case_ids[idx],
            "test_type": case.get("test_type", ""),
            "requirement_id": case.get("requirement_id", ""),
            "description": case.get("description", ""),
            "prerequisites": case.get("prerequisites", ""),
            "steps": case.get("steps", ""),
            "expected": case.get("expected", ""),
            "priority": case.get("priority", "P1"),
            "status": "NT",
            "judgment": "",
            "remarks": "",
            "test_version": test_version or software_version,
            "tester": tester,
            "test_date": today_str,
        }
        for field, column in mapping.items():
            value = static_values.get(field, "")
            ws.cell(row=row, column=column, value=value)

    data_end = data_start + len(cases) - 1
    first_col = min(mapping.values())
    last_col = max(mapping.values())

    # 用例数超过模板预先画好的数据行时，沿用模板样式向下扩展
    template_last_row = _template_last_formatted_row(ws, data_start, last_col=last_col)
    if data_end > template_last_row:
        row_height = ws.row_dimensions[data_start].height
        for row in range(template_last_row + 1, data_end + 1):
            _copy_row_style(ws, data_start, row, first_col, last_col, row_height)

    _update_stat_formulas(ws, data_start, data_end, mapping)
    _update_auto_filter(ws, header_row, data_end, last_col, first_col)


class ExportCasesRequest(BaseModel):
    """导出用例请求体"""
    platform_name: str = ""
    basic_info: dict = {}
    cases: list[dict] = []
    # 项目外壳（可选）：给定后生成结果会同时存入项目 test_cases/<version>/
    project_id: str = ""
    version: str = ""


def _partition_cases(cases: list[dict]) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """按测试类型把用例分到 功能 / 压力 / 稳定性 / 故障 四类。

    压力、稳定性、故障三类各自只归入自己的 Sheet，其余都写入「功能测试」。
    返回顺序：功能测试、压力测试、稳定性测试、故障测试。
    """
    stress_cases = [case for case in cases if _is_stress_case(case)]
    stability_cases = [
        case for case in cases
        if not _is_stress_case(case) and _is_stability_case(case)
    ]
    fault_cases = [
        case for case in cases
        if not _is_stress_case(case)
        and not _is_stability_case(case)
        and _is_fault_case(case)
    ]
    functional_cases = [
        case for case in cases
        if not _is_stress_case(case)
        and not _is_stability_case(case)
        and not _is_fault_case(case)
    ]
    return functional_cases, stress_cases, stability_cases, fault_cases


@router.post("/export-cases")
async def export_generated_cases(req: ExportCasesRequest):
    """将生成的测试用例导出为 Excel 文件，返回下载链接。

    策略：复制空白模板 case.xlsx，按用例类型分别写入对应 Sheet：
    - 普通功能测试 → 「功能测试」
    - 压力测试 → 「压力测试」
    - 稳定性测试 → 「稳定性测试」
    - 故障测试 → 「故障测试」（注入故障并观察 CDI 故障码的用例）

    模板的数据表格只预先画好了固定行数，用例数量超出模板行数时，
    会复制表格样式向下扩展数据行、延长自动筛选范围，并同步更新统计公式，
    保证导出的表格不会在超出行数后失去边框或统计不准确。
    """
    from openpyxl import load_workbook
    from datetime import datetime
    import shutil

    if not req.cases:
        raise HTTPException(status_code=400, detail="没有可导出的用例")

    PROJECT_ROOT = os.path.dirname(_BACKEND_ROOT)
    template_path = os.path.join(PROJECT_ROOT, "docs", "case.xlsx")
    if not os.path.isfile(template_path):
        raise HTTPException(status_code=500, detail=f"模板文件不存在: {template_path}")

    # 创建临时副本
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    export_dir = os.path.join(_BACKEND_ROOT, "exports")
    os.makedirs(export_dir, exist_ok=True)
    base_name = (req.platform_name or "cases").replace("/", "_")
    dest_path = os.path.join(export_dir, f"{base_name}_{timestamp}.xlsx")
    shutil.copy2(template_path, dest_path)

    wb = load_workbook(dest_path)

    functional_cases, stress_cases, stability_cases, fault_cases = _partition_cases(req.cases)

    if functional_cases:
        ws = _ensure_case_sheet(wb, FUNCTIONAL_SHEET_NAME)
        case_ids = _build_case_ids(functional_cases, prefix="FT")
        _write_cases_to_sheet(ws, functional_cases, case_ids, req.basic_info)

    if stress_cases:
        ws = _ensure_case_sheet(wb, STRESS_SHEET_NAME)
        case_ids = _build_case_ids(stress_cases, prefix="ST")
        _write_cases_to_sheet(ws, stress_cases, case_ids, req.basic_info)

    if stability_cases:
        ws = _ensure_case_sheet(wb, STABILITY_SHEET_NAME)
        case_ids = _build_case_ids(stability_cases, prefix="SL")
        _write_cases_to_sheet(ws, stability_cases, case_ids, req.basic_info)

    if fault_cases:
        ws = _ensure_case_sheet(wb, FAULT_SHEET_NAME)
        # 故障测试与功能测试同属用例类 Sheet，沿用 FT 前缀；
        # 同一相机的多条故障共用第一段编号（FT_001_01 … FT_001_27）。
        case_ids = _build_case_ids(fault_cases, prefix="FT", group_by_key=False)
        _write_cases_to_sheet(ws, fault_cases, case_ids, req.basic_info)

    # 模板若被人工增删/重建 Sheet，数据统计页的跨表引用可能已变成 #REF!，
    # 导出前按实际存在的 Sheet 重写汇总公式，保证测试结果汇总可正常统计。
    try:
        from app.core.excel_handler import ExcelHandler
        ExcelHandler.refresh_statistics_summary(wb)
    except Exception as exc:
        print(f"[WARN] 数据统计页汇总公式修复失败: {exc}")

    wb.save(dest_path)
    wb.close()

    # 返回下载 URL
    filename = os.path.basename(dest_path)
    download_url = f"/api/casegen/download/{filename}"

    parts = []
    if functional_cases:
        parts.append(f"功能测试 {len(functional_cases)} 条")
    if stress_cases:
        parts.append(f"压力测试 {len(stress_cases)} 条")
    if stability_cases:
        parts.append(f"稳定性测试 {len(stability_cases)} 条")
    if fault_cases:
        parts.append(f"故障测试 {len(fault_cases)} 条")

    # 按 Profile 自检预期结果的可判定性（不阻断导出，仅作为附加信息返回）
    self_check = None
    try:
        from app.core.case_oracle_check import check_cases
        from app.core import test_profile
        prof = test_profile.load_profile("")
        if req.project_id:
            from app.core import creator_store
            proj = creator_store.get_project(req.project_id) or {}
            prof = test_profile.load_profile((proj.get("test") or {}).get("profile", "") or "")
        self_check = check_cases(req.cases, profile=prof)
    except Exception as exc:
        print(f"[WARN] 用例 Oracle 自检失败: {exc}")

    # 带项目外壳时，把生成结果存为项目的一个用例版本
    saved = None
    if req.project_id:
        from app.core import creator_store
        try:
            version = req.version or (
                f"v{len(creator_store.list_case_versions(req.project_id)) + 1}")
            saved = creator_store.save_generated_cases(
                req.project_id, req.cases, version=version)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    result = {
        "message": (
            f"已生成 {len(req.cases)} 条用例（{' / '.join(parts)}）"
            if parts
            else f"已生成 {len(req.cases)} 条用例"
        ),
        "download_url": download_url,
        "filename": filename,
        "case_count": len(req.cases),
        "functional_count": len(functional_cases),
        "stress_count": len(stress_cases),
        "stability_count": len(stability_cases),
        "fault_count": len(fault_cases),
    }
    if saved:
        result.update({
            "project_id": req.project_id,
            "version": saved["version"],
        })
        result["message"] += f"，已存入项目版本 {saved['version']}"
    if self_check:
        result["self_check"] = self_check
        if self_check["manual_count"]:
            result["message"] += (
                f"；{self_check['manual_count']} 条预期结果需人工判定")
    return result


# ============================================================================
# 单元测试用例：扫描被测源码目录
# ============================================================================

class ScanSourceDirectoryRequest(BaseModel):
    """被测源码目录扫描请求，path 为后端所在机器上的本地路径。"""
    path: str


# 参与识别的代码文件扩展名 → 语言（用于前端分组统计与展示）
_SOURCE_LANGUAGE_BY_EXT = {
    ".c": "C",
    ".h": "C/C++",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".c++": "C++",
    ".hpp": "C++",
    ".hh": "C++",
    ".hxx": "C++",
    ".cu": "CUDA",
    ".cuh": "CUDA",
    ".py": "Python",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".cs": "C#",
    ".go": "Go",
    ".rs": "Rust",
    ".swift": "Swift",
    ".m": "Objective-C",
    ".mm": "Objective-C++",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".rb": "Ruby",
    ".php": "PHP",
    ".scala": "Scala",
    ".sh": "Shell",
    ".bash": "Shell",
}

# 扫描时跳过的目录：依赖、构建产物、版本库等不属于被测代码
_SKIP_DIR_NAMES = frozenset({
    ".git", ".hg", ".svn",
    ".idea", ".vscode", ".cache",
    "node_modules", "bower_components",
    "third_party", "third-party",
    "build", "out", "dist",
    "cmake-build-debug", "cmake-build-release",
    "venv", ".venv", "__pycache__",
})

_MAX_SCAN_FILES = 5000                      # 单次最多返回的代码文件数
_MAX_SCAN_DIR_DEPTH = 20                    # 最大递归目录层级，防止误选根目录
_MAX_LINE_COUNT_BYTES = 20 * 1024 * 1024    # 超过 20MB 的文件不统计行数
_MAX_TOTAL_LINE_COUNT_BYTES = 200 * 1024 * 1024  # 单次扫描用于统计行数的读取总量上限
_LINE_COUNT_CHUNK_BYTES = 1024 * 1024

_MAX_DIVIDE_FILES = 300                     # 单次 AI 划分的最大文件数（控制 token 消耗）


def _resolve_source_dir(path: str) -> str:
    """把用户输入的源码目录解析为绝对路径；相对路径相对于 backend/ 目录。"""
    path = (path or "").strip()
    if not path:
        raise HTTPException(status_code=400, detail="请提供被测源码目录路径")

    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        path = os.path.join(_BACKEND_ROOT, path)
    path = os.path.abspath(path)

    if not os.path.isdir(path):
        raise HTTPException(status_code=404, detail=f"源码目录不存在: {path}")
    if not os.access(path, os.R_OK):
        raise HTTPException(status_code=403, detail=f"没有权限读取源码目录: {path}")
    return path


def _count_file_lines(abs_path: str, size: int) -> Optional[int]:
    """按二进制分块统计行数，大文件（>20MB）返回 None 表示未统计。"""
    if size > _MAX_LINE_COUNT_BYTES:
        return None
    try:
        line_count = 0
        ends_with_newline = False
        with open(abs_path, "rb") as f:
            while True:
                chunk = f.read(_LINE_COUNT_CHUNK_BYTES)
                if not chunk:
                    break
                line_count += chunk.count(b"\n")
                ends_with_newline = chunk.endswith(b"\n")
    except OSError:
        return None

    if size == 0:
        return 0
    # 最后一行没有换行符时也要计入
    return line_count if ends_with_newline else line_count + 1


def _scan_source_directory(root: str) -> dict:
    """递归扫描 root，返回识别到的代码文件、语言分布与汇总统计。"""
    files: list[dict] = []
    truncated = False
    # 行数统计需要逐个读取文件内容；预算耗尽后只返回文件清单，不再统计行数，
    # 避免误选到超大目录时扫描接口长时间无响应。
    line_count_budget = _MAX_TOTAL_LINE_COUNT_BYTES

    for current, dirs, names in os.walk(root):
        rel_dir = os.path.relpath(current, root)
        depth = 0 if rel_dir == "." else len(rel_dir.split(os.sep))

        # 就地裁剪待遍历目录：跳过依赖 / 构建产物 / 隐藏目录，并限制递归深度
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in _SKIP_DIR_NAMES
            and not name.startswith(".")
            and not os.path.islink(os.path.join(current, name))
        )
        if depth >= _MAX_SCAN_DIR_DEPTH:
            dirs[:] = []

        for name in names:
            extension = os.path.splitext(name)[1].lower()
            language = _SOURCE_LANGUAGE_BY_EXT.get(extension)
            if not language:
                continue

            abs_path = os.path.join(current, name)
            try:
                size = os.path.getsize(abs_path)
            except OSError:
                continue

            if line_count_budget > 0:
                line_count = _count_file_lines(abs_path, size)
                line_count_budget -= size
            else:
                line_count = None

            relative_path = os.path.relpath(abs_path, root).replace(os.sep, "/")
            files.append({
                "relative_path": relative_path,
                "name": name,
                "extension": extension,
                "language": language,
                "size": size,
                "line_count": line_count,
            })

            if len(files) >= _MAX_SCAN_FILES:
                truncated = True
                break

        if truncated:
            break

    files.sort(key=lambda item: item["relative_path"].lower())

    language_stats: dict[str, dict] = {}
    total_size = 0
    total_lines = 0
    for file in files:
        total_size += file["size"]
        if file["line_count"] is not None:
            total_lines += file["line_count"]
        stat = language_stats.setdefault(file["language"], {
            "language": file["language"],
            "file_count": 0,
            "line_count": 0,
        })
        stat["file_count"] += 1
        if file["line_count"] is not None:
            stat["line_count"] += file["line_count"]

    return {
        "path": root,
        "root_name": os.path.basename(root.rstrip(os.sep)) or root,
        "file_count": len(files),
        "total_size": total_size,
        "total_lines": total_lines,
        "truncated": truncated,
        "files": files,
        "languages": sorted(
            language_stats.values(),
            key=lambda item: (-item["file_count"], item["language"]),
        ),
    }


@router.post("/unit-test/source-scan")
async def scan_unit_test_source_directory(req: ScanSourceDirectoryRequest):
    """扫描被测源码目录，识别其中的代码文件（后端直接读取本地目录）。"""
    root = _resolve_source_dir(req.path)
    # 目录遍历与行数统计是同步 I/O，放到线程池避免阻塞事件循环
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _scan_source_directory, root)


# ============================================================================
# 单元测试用例：AI 划分三级 Module（类别 → 器件 → 文件）
# ============================================================================

class DivideUnitModulesRequest(BaseModel):
    """把选中的被测文件交给 AI 划分 Module。"""
    directory: str
    files: list[str] = []
    # 兼容旧前端字段；AI 划分本就不缓存，每次都会重新请求模型
    force_refresh: bool = False


def _collect_divide_files(root: str, files: list[str]) -> tuple[list[dict], list[str]]:
    """校验前端传来的相对路径，返回可参与划分的文件与已失效的文件。

    - 绝对路径或包含 ``..`` 的路径直接拒绝，避免越界读取
    - 扫描后被删除 / 改名的文件不参与划分，作为 invalid 返回给前端提示
    """
    valid: list[dict] = []
    invalid: list[str] = []
    seen: set[str] = set()

    for raw in files:
        relative = str(raw or "").strip().replace("\\", "/")
        if not relative:
            continue
        if os.path.isabs(relative) or ".." in relative.split("/"):
            raise HTTPException(status_code=400, detail=f"非法的文件路径: {raw}")

        relative = os.path.normpath(relative).replace(os.sep, "/")
        if relative in seen:
            continue
        seen.add(relative)

        abs_path = os.path.abspath(os.path.join(root, relative))
        try:
            inside = os.path.commonpath([root, abs_path]) == root
        except ValueError:
            inside = False
        if not inside:
            raise HTTPException(status_code=400, detail=f"文件路径越界: {raw}")
        if not os.path.isfile(abs_path):
            invalid.append(relative)
            continue

        extension = os.path.splitext(relative)[1].lower()
        valid.append({
            "relative_path": relative,
            "name": os.path.basename(relative),
            "language": _SOURCE_LANGUAGE_BY_EXT.get(extension, ""),
        })

    return valid, invalid


@router.post("/unit-test/divide-modules")
async def divide_unit_test_modules(req: DivideUnitModulesRequest):
    """调用 AI 把选中的被测文件划分为「固定类别 → 器件 → 文件」三级结构。"""
    root = _resolve_source_dir(req.directory)
    valid_files, invalid_files = _collect_divide_files(root, req.files)
    if not valid_files:
        raise HTTPException(status_code=400, detail="请先选择被测代码文件")
    if len(valid_files) > _MAX_DIVIDE_FILES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"一次最多划分 {_MAX_DIVIDE_FILES} 个文件，"
                f"当前选了 {len(valid_files)} 个，请缩小选择范围"
            ),
        )

    ai_service = _get_ai_service()
    if not ai_service.enabled:
        raise HTTPException(
            status_code=400,
            detail="AI 功能未启用，请先在「AI 配置」中开启",
        )

    result = await ai_service.divide_unit_modules(
        valid_files, force_refresh=req.force_refresh
    )
    if result.get("_error"):
        raise HTTPException(
            status_code=502,
            detail=f"AI 划分失败: {result['_error']}",
        )

    return {
        "directory": root,
        "categories": list(UNIT_MODULE_CATEGORIES),
        "modules": result.get("modules", []),
        "unassigned_files": result.get("unassigned_files", []),
        "files": valid_files,
        "invalid_files": invalid_files,
        "file_count": len(valid_files),
        "_model": result.get("_model", ""),
        "_tokens": result.get("_tokens", 0),
    }


# ============================================================================
# 单元测试用例：按 Module 划分生成固定测试目录模板
# ============================================================================

class UnitTestScaffoldDevice(BaseModel):
    """Module 第二级：器件名称与归属该器件的源文件相对路径。"""
    name: str = ""
    files: list[str] = []


class UnitTestScaffoldCategory(BaseModel):
    """Module 第一级：固定类别与器件列表。"""
    category: str
    devices: list[UnitTestScaffoldDevice] = []


class GenerateUnitTestScaffoldRequest(BaseModel):
    """按当前三级 Module 划分为每个源文件生成固定测试目录模板。"""
    source_directory: str
    test_directory: str
    modules: list[UnitTestScaffoldCategory] = []
    # 本次扫描中所有被选中的文件，用于校验每个文件都已归入器件
    files: list[str] = []
    unassigned_files: list[str] = []


_TEMPLATE_ROOT = os.path.join(_BACKEND_ROOT, "app", "templates", "unit_test")
_MAX_SCAFFOLD_FILES = _MAX_DIVIDE_FILES
_SCAFFOLD_HEADER_EXTS = (".h", ".hpp", ".hh", ".hxx", ".cuh", ".inl")
_UNSAFE_PATH_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _sanitize_path_component(value: str, fallback: str, max_length: int = 80) -> str:
    """把器件名 / 文件名转成安全的目录名，保留中文与字母数字。"""
    text = _UNSAFE_PATH_CHARS.sub("_", (value or "").strip())
    text = re.sub(r"\s+", "_", text)
    text = text.strip(" ._")
    return text[:max_length] or fallback


def _relative_posix(root: str, path: str) -> str:
    return os.path.relpath(path, root).replace(os.sep, "/")


def _resolve_test_dir(path: str) -> str:
    """解析用户指定的测试目录；不存在时校验最近存在的父目录可写。"""
    raw = (path or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="请提供测试目录路径")

    target = os.path.expanduser(raw)
    if not os.path.isabs(target):
        target = os.path.join(_BACKEND_ROOT, target)
    target = os.path.abspath(target)

    if os.path.exists(target):
        if not os.path.isdir(target):
            raise HTTPException(status_code=400, detail=f"测试目录不是文件夹: {target}")
        if not os.access(target, os.W_OK):
            raise HTTPException(status_code=403, detail=f"没有权限写入测试目录: {target}")
        return target

    parent = os.path.dirname(target)
    while parent and not os.path.exists(parent):
        next_parent = os.path.dirname(parent)
        if next_parent == parent:
            break
        parent = next_parent
    if not os.path.isdir(parent):
        raise HTTPException(status_code=400, detail=f"测试目录的上级目录不存在: {parent}")
    if not os.access(parent, os.W_OK):
        raise HTTPException(status_code=403, detail=f"没有权限创建测试目录: {target}")
    return target


def _copy_file_if_absent(src: str, dst: str) -> bool:
    """复制文件；目标已存在时跳过，避免覆盖用户后续补充的 gtest / stub 内容。"""
    if os.path.exists(dst):
        return False
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    return True


def _copy_tree_if_absent(
    src: str,
    dst: str,
    test_root: str,
    created: list[str],
    skipped: list[str],
) -> None:
    """递归复制目录，逐文件跳过已存在目标，并记录相对测试根目录的路径。"""
    if not os.path.isdir(src):
        raise RuntimeError(f"模板资源缺失: {src}")
    os.makedirs(dst, exist_ok=True)
    for entry in sorted(os.scandir(src), key=lambda item: item.name):
        src_path = entry.path
        dst_path = os.path.join(dst, entry.name)
        if entry.is_dir(follow_symlinks=False):
            _copy_tree_if_absent(src_path, dst_path, test_root, created, skipped)
            continue
        relative = _relative_posix(test_root, dst_path)
        if os.path.exists(dst_path):
            skipped.append(relative)
            continue
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        shutil.copy2(src_path, dst_path)
        created.append(relative)


def _write_text_if_absent(path: str, content: str, test_root: str,
                          created: list[str], skipped: list[str]) -> None:
    relative = _relative_posix(test_root, path)
    if os.path.exists(path):
        skipped.append(relative)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    created.append(relative)


def _same_stem_headers(source_path: str) -> list[str]:
    """返回与源文件同目录、同主文件名的头文件（不含源文件自身）。"""
    base, extension = os.path.splitext(source_path)
    if extension.lower() in _SCAFFOLD_HEADER_EXTS:
        return []
    headers: list[str] = []
    for header_ext in _SCAFFOLD_HEADER_EXTS:
        candidate = base + header_ext
        if os.path.isfile(candidate):
            headers.append(candidate)
    return headers


def _build_unit_test_root_prompt(
    test_root: str,
    items: list[dict],
) -> str:
    """生成测试目录根下的总览提示词，用于一次驱动多个源文件的 AI 生成任务。"""
    rows = "\n".join(
        f"| {index} | {item['category']} | {item['device']} | {item['file']} | "
        f"`{item['test_directory']}` |"
        for index, item in enumerate(items, start=1)
    )
    return f"""# 单元测试用例生成任务总览

你是熟悉 GoogleTest、C/C++ 单元测试、桩（stub/mock）设计和覆盖率分析的测试工程师。
本测试目录需要为下列被测源文件生成单元测试。请按子目录逐个执行，不要跳过。

- 测试目录根：`{test_root}`
- 内置工具链：`{test_root}/tools/gtest`、`{test_root}/tools/lcov`
- 只依据各测试目录内 `mirror/` 下的被测代码编写用例：不要访问、查找或依赖测试目录之外的任何源码目录；缺少的依赖头文件在对应测试目录内自行补齐。

## 执行方式

1. 依次进入下表每个测试目录，阅读并严格遵守该目录内的 `AI_PROMPT.md`。
2. 按提示词要求补齐缺失的头文件：`mirror/` 中已有的直接使用，其余在对应测试目录的 `stubs/` 中建立 shadow 头文件，所有构建依赖都必须位于测试目录内，不依赖源码项目路径参与构建。
3. 在对应 `stubs/` 中按需添加桩，在 `test_*.cpp` 中生成尽可能高覆盖率的 gtest 用例。
4. 如果源文件包含 static 函数，必须按子目录提示词第 3 节在 `mirror` 源文件末尾追加 `UNIT_TEST_ENABLED` UT Helper 块，为每个 static 函数提供 `UT_<函数名>` direct-call wrapper，并用 `LCOV_EXCL_START/STOP` 排除覆盖率统计。
5. 每个 `TEST` / `TEST_F` 上方必须按子目录提示词中的固定 `CASE_BEGIN` / `CASE_END` 字段格式添加注释，便于后续程序解析。
6. 每个目录执行 `bash run.sh`，确认 build、gtest、coverage 全部成功，覆盖率尽可能高。
7. 每个目录完成最终覆盖率分析后，必须按子目录提示词第 5 节生成固定格式的 `doc/UNCOVERED_REPORT.md`，逐条列出未覆盖的函数、行、分支和条件及补充建议；覆盖率 100% 时也要生成。
8. 只修改各测试目录内的测试代码、stubs 和必要的 Makefile include 配置；`mirror` 业务代码不得改动，唯一例外是文件末尾的 UT Helper 块；不要访问或修改测试目录之外的任何源码 / 文件。

## 源文件任务列表

| # | Module | Device | Source | Test directory |
| --- | --- | --- | --- | --- |
{rows}
"""


def _build_unit_test_ai_prompt(
    test_root: str,
    test_dir: str,
    plan: dict,
) -> str:
    """生成交给 AI 工具的单文件单元测试提示词。

    提示词只基于测试目录内 mirror 下的被测代码，不提供源码项目路径；
    生成的测试代码与构建依赖都必须位于测试目录内。
    """
    source_name = plan["source_name"]
    source_stem = plan["source_stem"]
    test_dir_abs = test_dir.replace(os.sep, "/")
    test_root_abs = test_root.replace(os.sep, "/")

    return f"""# 单元测试用例生成提示词

你是一名熟悉 GoogleTest、C/C++ 单元测试、桩（stub/mock）设计和覆盖率分析的测试工程师。
请在当前测试目录内，根据 `mirror/` 中已提供的被测代码编写尽可能高覆盖率的 gtest 单元测试，并保证可以直接构建执行。

## 1. 任务上下文

- 被测源文件在本测试目录的 mirror 副本：`{test_dir_abs}/mirror/{source_name}`
- 目标测试文件：`{test_dir_abs}/test_{source_stem}.cpp`（当前为空）
- 桩 / mock 目录：`{test_dir_abs}/stubs/`（当前为空）
- Makefile：`{test_dir_abs}/Makefile`
- 构建 / 执行脚本：`{test_dir_abs}/run.sh`
- 测试产物目录：`{test_dir_abs}/doc/`
- 未覆盖部分报告（最终必须生成）：`{test_dir_abs}/doc/UNCOVERED_REPORT.md`
- 内置工具链：`{test_root_abs}/tools/gtest`、`{test_root_abs}/tools/lcov`
- 只依据本测试目录内的代码编写用例：不要访问、查找或依赖测试目录之外的任何源码目录。
- 被测源文件 mirror 副本的业务代码必须保持原样；只允许在文件末尾追加 `#ifdef UNIT_TEST_ENABLED` 的 UT Helper 块（见第 3 节）。

## 2. 工作步骤

1. 阅读被测源文件、同目录头文件以及调用链，识别所有函数、分支、循环、错误返回和边界条件。
2. 根据源文件中的 `#include` 与实际调用关系补齐缺失的头文件，**所有构建需要的头文件都必须位于本测试目录内**，不能引用测试目录之外的路径（gtest / lcov 工具除外）：
   - `mirror/` 中已有同主文件名头文件的直接使用。
   - 其余头文件按代码中的使用方式在 `stubs/` 中建立同名 shadow 头文件，声明被测代码实际用到的类型、宏与函数原型；保持与 `#include` 中出现的相对路径结构一致，必要时复制到 `mirror/`，或调整 `EXTRA_INCLUDES` / `INCLUDES` 中的 `-I` 参数。
   - 不得访问测试目录之外的文件，也不要修改源码项目中的任何文件。
3. 对外部依赖（硬件寄存器、OS 调用、SDK、其他模块函数、全局状态等）在 `stubs/` 中编写最小可用桩。桩的函数签名要与真实头文件一致，并尽量做到返回值、输出参数和调用次数可控。Makefile 默认编译 `stubs/*.c`；如果新增子目录或需要额外源文件，请同步完善 `MOCK_SRCS`。
4. 在 `test_{source_stem}.cpp` 中编写 gtest 用例。每个用例只验证一个明确行为，使用有效的 `EXPECT_*` / `ASSERT_*` 断言，不写空测试，不依赖真实硬件、网络、sleep 或不确定的时序。
5. 执行 `bash run.sh`，根据 `doc/build.log`、`doc/test_execution.log`、`doc/test_results.xml` 和 `doc/coverage_summary.txt` 修复编译 / 链接 / 断言问题，并迭代补充用例，直到全部测试通过且覆盖率尽可能高。
6. 覆盖率要求：尽量覆盖行覆盖、函数覆盖和分支覆盖。至少考虑正常路径、边界值（0 / 1 / 最大值 / 最小值）、空指针、非法参数、错误码、失败分支、循环 0 次 / 1 次 / 多次、提前返回和资源释放路径。不要通过跳过测试、空断言或伪造输出提高覆盖率。
7. 完成最终一轮 `bash run.sh` 后，必须读取最终覆盖率数据，并按第 5 节的固定格式生成 `doc/UNCOVERED_REPORT.md`；报告必须反映最终代码和最终覆盖率，不能使用中间某一轮的旧数据。

## 3. static 函数必须加 direct-call wrappers（skill §3.3）

如果源文件存在文件作用域 `static` 函数、`static inline` 函数、匿名命名空间函数或其他无法从测试文件直接链接的函数，测试不能直接调用它们。必须为这些函数追加 UT Helper 块：

- 追加位置：`mirror` 源文件的**末尾**，不得改动原文件已有业务代码。
- 使用 `#ifdef UNIT_TEST_ENABLED ... #endif` 包裹；块内再加 `/* LCOV_EXCL_START */ ... /* LCOV_EXCL_STOP */`，UT Helper 不计入业务代码覆盖率。Makefile 已定义 `-DUNIT_TEST_ENABLED`。
- 每个 static 函数提供一个 `UT_<原函数名>` direct-call wrapper：参数与原函数保持一致；返回值按原类型返回；如果返回的是不透明句柄 / 内部结构指针，可以返回 `void *` 并在 wrapper 内显式转换。
- wrapper 只做参数透传和返回值转换，不得写业务逻辑、不得增加额外校验、不得改变副作用或调用时序。
- 如果测试策略需要通过函数指针替换实现，再为相关 static 函数提供地址导出：`void *UT_Addr_<原函数名>(void)`，返回 `(void *)(uintptr_t)&<原函数名>`。
- wrapper 必须定义在原 static 函数之后；在 `test_*.cpp` 或共享测试头文件中声明对应的 `UT_*` 原型后再调用。
- 示例（函数名、参数类型和返回类型按实际源码替换）：

```c
#ifdef UNIT_TEST_ENABLED
/* LCOV_EXCL_START */

/* ---- direct-call wrappers for the static functions (skill §3.3) ---------- */
void *UT_GetHandlePrivBR24H128(DevBlkCDIDevice const *handle)
{{
    return (void *)getHandlePrivBR24H128(handle);
}}

/* ---- address exports for runtime stub patching (skill §3.4) ------------- */
void *UT_Addr_getHandlePrivBR24H128(void)
{{
    return (void *)(uintptr_t)&getHandlePrivBR24H128;
}}

/* LCOV_EXCL_STOP */
#endif /* UNIT_TEST_ENABLED */
```

不要因为 static 函数“测试文件不可见”就跳过它对应的分支；应通过 wrapper 覆盖其正常、边界和错误路径。

## 4. 每个用例必须带固定格式注释

每个 `TEST` / `TEST_F` **正上方**必须写一个完整的 `CASE_BEGIN` / `CASE_END` 注释块。字段顺序和字段名不能改，每行只写一个字段，值必须是单行；缺失或不适用时填 `N/A`。后续程序会按这个格式解析，因此不要省略字段、不要合并字段、不要在块内写其他内容。

```cpp
// CASE_BEGIN
// Case 序号: 1
// ID: D004-F086.001
// Unit: {plan['category']}
// Function: <被测函数名>
// Test Suite: {source_name}
// Test Case: <测试用例名>
// 测试用例设计方法: <需求分析 / 边界值分析 / 错误推测 / 等价类划分>
// 测试方法: 接口测试
// 测试先决条件: 系统正常运行
// 测试环境: <host gtest + stubs 等>
// Case Type: <有效输入 / 无效输入 等>
// Priority: <1 / 2 / 3 等>
// Test Input: <输入数据，单行；必要时用 \\n 表示换行>
// Expected Result: <预期结果，单行；必要时用 \\n 表示换行>
// CASE_END
TEST_F(ExampleSuite, ExampleCase) {{
    // ...
}}
```

- `Case 序号` 在同一文件中从 1 开始递增，必须唯一。
- `ID` 按 `D<Module Number>-F<Function Number>.<Case Number>` 的格式填写，例如 `D004-F086.001`：`D004` 为 Module Number，`F086` 为 Function Number（`F` 表示 Function），`001` 为 Case Number；各段数字不足 3 位时前面补 0，Function Number 与 Case Number 按顺序从 `001` 开始递增。不要填写 `N/A` 或其他格式。
- `Unit` 填该源文件所属的 Module 类别 / 分区名称（例如 `CameraModule`、`Serializer`、`PMIC`），不要填写器件型号（如 `imx623`）、测试文件名或被测源文件名；本测试目录对应的类别为 `{plan['category']}`。
- `Test Suite` 固定填写被测源文件名（即 `{source_name}`），不要填写由函数名关键词拼接出的描述；`Test Case` 填测试用例名，建议与实际的 `TEST` / `TEST_F` 第二个参数一致，使两者能唯一定位该用例。
- `测试方法` 固定填写 `接口测试`，不要填写其他值。
- `测试用例设计方法` 只能填写 `需求分析`、`边界值分析`、`错误推测`、`等价类划分` 之一（或其中的组合），不要填写其他值。
- `测试先决条件` 固定填写 `系统正常运行`，不要填写其他值。
- `Case Type` 填写输入类型描述，如 `有效输入`、`无效输入` 等，不要填写 `正常`、`异常`、`错误处理` 等描述。
- `Priority` 填写数字序号（如 `1`、`2`、`3` 等），不要填写 `P0`、`P1`、`P2` 等带前缀的值。
- `Test Input` 和 `Expected Result` 如果包含换行，请用字面量 `\\n` 转义，保证字段仍然只有一行。

## 5. 必须生成固定格式的未覆盖部分报告

完成最终覆盖率分析后，必须读取 `doc/coverage_summary.txt`、`doc/coverage_uut.info` 以及 `doc/coverage/html/` 中的明细，在 `doc/UNCOVERED_REPORT.md` 生成报告。报告必须与最终代码和最终覆盖率一致；不得编造未覆盖项，也不得隐藏未覆盖项。每次补充/修改用例后重新生成，保证文件是最新版本；即使覆盖率 100%，也必须生成该文件。

报告字段、顺序和分隔标记固定如下，后续程序会按此解析：

```markdown
# 未覆盖部分报告

## 概要
- 源文件: {source_name}
- 覆盖率摘要: 行 <xx>% / 函数 <xx>% / 分支 <xx>%
- 未覆盖行数: <N>
- 未覆盖分支数: <N>
- 未覆盖函数数: <N>
- 生成时间: <YYYY-MM-DD HH:MM:SS>

## 未覆盖明细

<!-- UNCOVERED_REPORT_BEGIN -->
| 序号 | 范围类型 | 文件 | 函数 | 行号 | 分支/条件 | 未覆盖代码或条件 | 未覆盖原因 | 建议补充用例 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 行 | mirror/{source_name} | <函数名> | 42 | N/A | <该行代码，单行> | <未覆盖原因> | <具体补充用例> | P1 |
<!-- UNCOVERED_REPORT_END -->
```

- `范围类型` 只能是 `函数`、`行`、`分支`、`条件` 四者之一。
- 每一个未覆盖点占一行；同一行有多个未覆盖分支/条件时必须拆成多行，不能合并成一条。
- `文件` 填测试目录内的相对路径（如 `mirror/{source_name}`、`stubs/xxx.c`）；不适用的字段统一填 `N/A`。
- `行号` 填被测源文件中的行号；缺失时填 `N/A`。
- `分支/条件` 填分支或条件表达式（如 `if (x > 0)` 的真分支、`case 3`、`&&` 右侧条件），没有时填 `N/A`。
- `未覆盖代码或条件` 必须是单行，换行用字面量 `\\n` 转义。
- `未覆盖原因` 必须说明属于“缺少用例 / 外部依赖不可控 / 防御性不可达代码 / 测试环境限制 / 其它”中的哪一类，并给出具体理由；不能只写“未覆盖”。
- `建议补充用例` 必须给出可执行的补充方式（输入数据、mock/stub 行为、需要的断言）；确实不可达时填 `无需补充（不可达）` 并说明原因。
- `优先级` 填 `P0`、`P1` 或 `P2`。
- 如果最终没有任何未覆盖项，明细表仍保留表头，并写固定的一行：`| 1 | N/A | N/A | N/A | N/A | N/A | 无未覆盖项 | 覆盖率 100% | N/A | N/A |`。
- 不得把无法执行或不可达的代码伪装成已覆盖；报告中必须如实列出。

## 6. 修改范围

- 只修改本测试目录内的 `test_{source_stem}.cpp`、`stubs/`、必要的 include 路径和 Makefile 编译参数。
- `mirror/{source_name}` 中的生产代码不得改动；唯一允许的修改是在文件末尾追加第 3 节规定的 `UNIT_TEST_ENABLED` UT Helper 块（direct-call wrappers + 地址导出），并放在 `LCOV_EXCL_START` / `LCOV_EXCL_STOP` 之间。
- 不要访问或修改测试目录之外的任何源码 / 文件；不要依赖外部源码目录参与编译。
- 不要删除 `doc/` 产物，不要改动 `tools/` 工具链。
- 完成后运行 `bash run.sh`，确认 build、gtest、coverage 全部成功；再按第 5 节生成/更新 `doc/UNCOVERED_REPORT.md`，并把覆盖率结论和报告路径写入最终回复。
"""


def _render_template(name: str, replacements: dict[str, str]) -> str:
    template_path = os.path.join(_TEMPLATE_ROOT, name)
    try:
        with open(template_path, "r", encoding="utf-8") as handle:
            content = handle.read()
    except OSError as exc:
        raise RuntimeError(f"读取模板失败 {template_path}: {exc}") from exc
    for key, value in replacements.items():
        content = content.replace("{{" + key + "}}", value)
    return content


def _normalize_scaffold_file(root: str, raw: str) -> str:
    """校验单个源文件相对路径并返回规范化形式，文件不存在时报 400。"""
    valid, invalid = _collect_divide_files(root, [raw])
    if invalid:
        raise HTTPException(
            status_code=400,
            detail=f"源文件在扫描后已不存在，无法生成测试目录: {invalid[0]}",
        )
    if not valid:
        raise HTTPException(status_code=400, detail=f"非法的源文件路径: {raw}")
    return valid[0]["relative_path"]


def _plan_scaffold_modules(
    root: str,
    modules: list[UnitTestScaffoldCategory],
    selected_files: list[str],
    unassigned_files: list[str],
) -> list[dict]:
    """校验三级划分，返回每个已分配源文件的测试目录生成计划。"""
    if not modules:
        raise HTTPException(status_code=400, detail="请先完成 Module 划分，再生成测试目录")
    if unassigned_files:
        raise HTTPException(
            status_code=400,
            detail=(
                f"还有 {len(unassigned_files)} 个文件未归入器件，"
                "请先在「Module 划分」中处理未分配文件"
            ),
        )

    selected: set[str] = set()
    invalid_selected: list[str] = []
    if selected_files:
        valid_selected, invalid_selected = _collect_divide_files(root, selected_files)
        if invalid_selected:
            raise HTTPException(
                status_code=400,
                detail=f"以下文件在扫描后已不存在: {', '.join(invalid_selected[:5])}",
            )
        selected = {item["relative_path"] for item in valid_selected}
    if len(selected) > _MAX_SCAFFOLD_FILES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"一次最多为 {_MAX_SCAFFOLD_FILES} 个源文件生成测试目录，"
                f"当前选了 {len(selected)} 个，请缩小选择范围"
            ),
        )

    plans: list[dict] = []
    assigned: set[str] = set()
    seen_categories: set[str] = set()
    for category_item in modules:
        category = canonical_category(category_item.category)
        if not category:
            raise HTTPException(
                status_code=400,
                detail=f"未知的 Module 类别: {category_item.category}",
            )
        if category in seen_categories:
            raise HTTPException(status_code=400, detail=f"Module 类别重复: {category}")
        seen_categories.add(category)
        category_number = UNIT_MODULE_CATEGORIES.index(category) + 1

        for device_index, device_item in enumerate(category_item.devices, start=1):
            device_name = strip_device_numbering(device_item.name or "") or "device"
            device_component = _sanitize_path_component(device_name, f"device_{device_index}")

            for file_index, raw_file in enumerate(device_item.files, start=1):
                relative = _normalize_scaffold_file(root, raw_file)
                if relative in assigned:
                    raise HTTPException(
                        status_code=400,
                        detail=f"文件被重复归入多个器件: {relative}",
                    )
                if selected and relative not in selected:
                    raise HTTPException(
                        status_code=400,
                        detail=f"文件不在本次选择范围内: {relative}",
                    )
                assigned.add(relative)

                source_path = os.path.join(root, relative)
                source_name = os.path.basename(source_path)
                source_stem = os.path.splitext(source_name)[0]
                safe_stem = _sanitize_path_component(
                    source_stem, f"source_{file_index}", max_length=100
                )
                plans.append({
                    "category": category,
                    "category_number": category_number,
                    "device": device_name,
                    "device_index": device_index,
                    "device_number": f"{category_number}.{device_index}",
                    "file": relative,
                    "file_index": file_index,
                    "file_number": f"{category_number}.{device_index}.{file_index}",
                    "source_path": source_path,
                    "source_name": source_name,
                    "source_stem": safe_stem,
                    "headers": _same_stem_headers(source_path),
                    "device_component": f"{category_number}.{device_index}_{device_component}",
                    "directory_component": (
                        f"{category_number}.{device_index}.{file_index}_{safe_stem}"
                    ),
                })

    if selected:
        missing = sorted(selected - assigned)
        if missing:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"还有 {len(missing)} 个文件未归入器件，例如: "
                    f"{', '.join(missing[:5])}"
                ),
            )
    if not plans:
        raise HTTPException(status_code=400, detail="Module 划分中没有可生成测试目录的源文件")
    if len(plans) > _MAX_SCAFFOLD_FILES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"一次最多为 {_MAX_SCAFFOLD_FILES} 个源文件生成测试目录，"
                f"当前为 {len(plans)} 个"
            ),
        )
    return plans


def _generate_unit_test_scaffold(
    root: str,
    test_root: str,
    plans: list[dict],
) -> dict:
    """按生成计划创建测试目录；已存在的文件一律跳过，不覆盖用户内容。"""
    os.makedirs(test_root, exist_ok=True)
    created: list[str] = []
    skipped: list[str] = []
    tools_created: list[str] = []
    tools_skipped: list[str] = []

    # 1) 把项目内置的 gtest / lcov 工具复制到测试目录根下
    for tool_name in ("gtest", "lcov"):
        tool_src = os.path.join(_TEMPLATE_ROOT, tool_name)
        tool_dst = os.path.join(test_root, "tools", tool_name)
        _copy_tree_if_absent(tool_src, tool_dst, test_root, tools_created, tools_skipped)

    # 2) 每个源文件一个测试目录：类别 / 器件 / 源文件（带 Module 编号）
    items: list[dict] = []
    for plan in plans:
        category_dir = os.path.join(
            test_root,
            f"{plan['category_number']}_{_sanitize_path_component(plan['category'], 'category')}",
        )
        device_dir = os.path.join(category_dir, plan["device_component"])
        test_dir = os.path.join(device_dir, plan["directory_component"])
        mirror_dir = os.path.join(test_dir, "mirror")
        # 固定模板阶段 stubs 目录只创建、不预置内容，供后续按源文件依赖补充
        stubs_dir = os.path.join(test_dir, "stubs")
        # 测试输出产物（gtest XML / 日志 / 覆盖率报告）统一放在 doc/
        doc_dir = os.path.join(test_dir, "doc")
        os.makedirs(mirror_dir, exist_ok=True)
        os.makedirs(stubs_dir, exist_ok=True)
        os.makedirs(doc_dir, exist_ok=True)

        mirror_files: list[str] = []
        mirror_source = os.path.join(mirror_dir, plan["source_name"])
        if _copy_file_if_absent(plan["source_path"], mirror_source):
            created.append(_relative_posix(test_root, mirror_source))
        else:
            skipped.append(_relative_posix(test_root, mirror_source))
        mirror_files.append(_relative_posix(test_root, mirror_source))

        for header_path in plan["headers"]:
            header_name = os.path.basename(header_path)
            header_dst = os.path.join(mirror_dir, header_name)
            if _copy_file_if_absent(header_path, header_dst):
                created.append(_relative_posix(test_root, header_dst))
            else:
                skipped.append(_relative_posix(test_root, header_dst))
            mirror_files.append(_relative_posix(test_root, header_dst))

        # Makefile：按源文件、编号与相对工具路径渲染
        root_rel = os.path.relpath(test_root, test_dir).replace(os.sep, "/")
        source_extension = os.path.splitext(plan["source_name"])[1].lower()
        is_c_source = source_extension == ".c"
        makefile_path = os.path.join(test_dir, "Makefile")
        makefile_content = _render_template("Makefile.template", {
            "ROOT_REL": root_rel,
            "SOURCE_NAME": plan["source_name"],
            "SOURCE_STEM": plan["source_stem"],
            "CATEGORY": plan["category"],
            "CATEGORY_INDEX": str(plan["category_number"]),
            "DEVICE": plan["device"],
            "DEVICE_INDEX": str(plan["device_number"]),
            "FILE_INDEX": str(plan["file_number"]),
            "UUT_COMPILER": "$(CC)" if is_c_source else "$(CXX)",
            "UUT_FLAGS": "$(CFLAGS)" if is_c_source else "$(CXXFLAGS)",
        })
        _write_text_if_absent(makefile_path, makefile_content, test_root, created, skipped)

        # 空白的 gtest 测试文件，后续补充用例代码
        test_file_path = os.path.join(test_dir, f"test_{plan['source_stem']}.cpp")
        _write_text_if_absent(test_file_path, "", test_root, created, skipped)

        # 交给 AI 工具的单文件测试用例生成提示词
        prompt_path = os.path.join(test_dir, "AI_PROMPT.md")
        prompt_content = _build_unit_test_ai_prompt(test_root, test_dir, plan)
        _write_text_if_absent(prompt_path, prompt_content, test_root, created, skipped)

        # build + gtest + coverage 脚本
        script_path = os.path.join(test_dir, "run.sh")
        script_content = _render_template("run.sh.template", {
            "SOURCE_NAME": plan["source_name"],
            "SOURCE_STEM": plan["source_stem"],
        })
        if not os.path.exists(script_path):
            _write_text_if_absent(script_path, script_content, test_root, created, skipped)
            os.chmod(script_path, 0o755)
        else:
            skipped.append(_relative_posix(test_root, script_path))

        items.append({
            "category": plan["category"],
            "category_number": plan["category_number"],
            "device": plan["device"],
            "device_number": plan["device_number"],
            "file": plan["file"],
            "file_number": plan["file_number"],
            "test_directory": _relative_posix(test_root, test_dir),
            "mirror_files": mirror_files,
            "test_file": _relative_posix(test_root, test_file_path),
            "prompt_file": _relative_posix(test_root, prompt_path),
            "makefile": _relative_posix(test_root, makefile_path),
            "stubs_directory": _relative_posix(test_root, stubs_dir),
            "doc_directory": _relative_posix(test_root, doc_dir),
            "script": _relative_posix(test_root, script_path),
        })

    # 测试目录根下的总览提示词：一次驱动全部源文件的 AI 生成任务
    root_prompt_path = os.path.join(test_root, "AI_PROMPT.md")
    root_prompt_content = _build_unit_test_root_prompt(test_root, items)
    _write_text_if_absent(root_prompt_path, root_prompt_content, test_root, created, skipped)

    return {
        "test_directory": test_root,
        "prompt_file": _relative_posix(test_root, root_prompt_path),
        "file_count": len(items),
        "directory_count": len(items),
        "tools_directory": "tools",
        "tools_copied": bool(tools_created),
        "tools_file_count": len(tools_created),
        "created_files": created,
        "skipped_files": skipped,
        "items": items,
    }


@router.post("/unit-test/generate-scaffold")
async def generate_unit_test_scaffold(req: GenerateUnitTestScaffoldRequest):
    """按三级 Module 划分，为每个源文件生成固定测试目录模板。"""
    root = _resolve_source_dir(req.source_directory)
    test_root = _resolve_test_dir(req.test_directory)
    try:
        if os.path.commonpath([root, test_root]) == root:
            raise HTTPException(
                status_code=400,
                detail="测试目录不能与源码目录相同或位于其内部，请选择源码目录之外的路径",
            )
    except ValueError:
        pass

    plans = _plan_scaffold_modules(
        root, req.modules, req.files, req.unassigned_files
    )

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None,
            _generate_unit_test_scaffold,
            root,
            test_root,
            plans,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500, detail=f"生成测试目录失败: {exc}"
        ) from exc

    result["source_directory"] = root
    result["categories"] = list(UNIT_MODULE_CATEGORIES)
    return result


@router.get("/download/{filename}")
async def download_exported_file(filename: str):
    """下载已导出的 Excel 文件"""
    export_dir = os.path.join(_BACKEND_ROOT, "exports")
    file_path = os.path.join(export_dir, filename)

    if not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="文件不存在")

    from fastapi.responses import FileResponse
    from urllib.parse import quote
    encoded = quote(filename)
    return FileResponse(
        file_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )
