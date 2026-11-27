"""
生成测试用例模块 API 路由。

当前提供平台配置文件（predev_mixgroup_platform.json）的读取与解析，
用于第二步选择平台配置并推导硬件拓扑。
"""
import asyncio
import json
import os
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.config_store import ConfigStore
from app.core.test_case import AIConfig
from app.core.unit_modules import UNIT_MODULE_CATEGORIES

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
    """读取并解析平台配置文件，返回全部 platformConfigs 及其硬件拓扑。"""
    path = _resolve_path(req.path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"配置文件不是合法 JSON: {exc}")
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"读取配置文件失败: {exc}")

    configs = raw.get("platformConfigs") or raw.get("platform_configs")
    if not isinstance(configs, list) or not configs:
        raise HTTPException(
            status_code=400,
            detail="配置文件中未找到 platformConfigs 数组",
        )

    parsed = [
        _parse_platform_config(config, index)
        for index, config in enumerate(configs)
        if isinstance(config, dict)
    ]
    if not parsed:
        raise HTTPException(status_code=400, detail="platformConfigs 中没有有效配置项")

    return {
        "path": path,
        "file_name": os.path.basename(path),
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

    return {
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
    # 用户点击「重新划分」时跳过缓存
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
        "_from_cache": bool(result.get("_from_cache", False)),
    }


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
