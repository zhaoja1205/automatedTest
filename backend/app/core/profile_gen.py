"""Profile 生成：平台 JSON → 板卡骨架；用例库 → criterion_mapping 草稿（Phase 3）。

设计原则（见 docs/platform_profile_plan.md §3.6）：

- 只生成**确定性**内容：连接结构、组件型号、判据类型映射。
- 实测字段（``usable_mask_positions``、每位可用性/失败码）是物理事实，
  一律留 ``PENDING_MARK`` 占位并登记进 ``pending_fields``，由 probe 回填。
- 生成器永不覆盖已有 profile：产物只进 ``_drafts/``。
"""
from __future__ import annotations

import copy
import os
import re
from typing import Any, Iterable

# 草稿里待人工 / 探测补全的占位标记
PENDING_MARK = "<★需实测>"

DRAFTS_DIR = "_drafts"

# 芯片型号：MAX96724_Fusa_nv / MAX96717 / MPQ5864 等，后缀是驱动变体名
_CHIP_RE = re.compile(r'\b(MAX\d{2,5}|MPQ\d{2,5}|TPS\d{2,5}|LT\d{2,5}|ISX\d{3,4}|'
                      r'IMX\d{3,4}|OX0\d[A-Z0-9]*|AR0\d{3}|OV\d{4})\b', re.IGNORECASE)

_SENSOR_PREFIXES = ("IMX", "ISX", "OX0", "AR0", "OV0")


def _as_list(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _chip_name(text: Any) -> str:
    """从 ``MAX96724_Fusa_nv`` 这类名字里取纯型号。"""
    raw = str(text or "").strip()
    if not raw:
        return ""
    match = _CHIP_RE.search(raw)
    if match:
        return match.group(1).upper()
    # 没有匹配到已知前缀时，截掉第一个下划线后的驱动变体名
    return raw.split("_")[0].strip().upper()


def _iter_blocks(platform: dict) -> Iterable[dict]:
    for config in _as_list(platform.get("platformConfigs") or platform.get("platform_configs")):
        if not isinstance(config, dict):
            continue
        for block in _as_list(config.get("deviceBlocks") or config.get("device_blocks")):
            if isinstance(block, dict):
                yield block
    # UDDF 形态：transport settings 直接描述板卡
    for setting in _as_list(platform.get("platformTransportSettings")):
        if isinstance(setting, dict):
            yield setting


def _collect_from_platform(platform: dict) -> dict:
    deserializers: list[str] = []
    serializers: list[str] = []
    sensors: list[str] = []
    platform_config = ""

    for config in _as_list(platform.get("platformConfigs") or platform.get("platform_configs")):
        if isinstance(config, dict) and not platform_config:
            platform_config = str(config.get("name") or "")

    for block in _iter_blocks(platform):
        deser_info = block.get("deserInfo") or block.get("deser_info")
        deser_raw = (deser_info.get("name") if isinstance(deser_info, dict)
                     else deser_info) or block.get("deserializer")
        name = _chip_name(deser_raw)
        if name and name not in deserializers:
            deserializers.append(name)

        for camera in _as_list(block.get("cameraModules") or block.get("camera_modules")):
            if not isinstance(camera, dict):
                continue
            ser_list = _as_list(camera.get("serializers"))
            ser_raw = camera.get("serializer") or (ser_list[0] if ser_list else {})
            ser_name = _chip_name(
                ser_raw.get("name") if isinstance(ser_raw, dict) else ser_raw)
            if ser_name and ser_name not in serializers:
                serializers.append(ser_name)
            for sensor in _as_list(camera.get("sensors")):
                if not isinstance(sensor, dict):
                    continue
                sensor_name = _chip_name(sensor.get("name"))
                if sensor_name and sensor_name not in sensors:
                    sensors.append(sensor_name)

    # UDDF 顶层数组
    for deser in _as_list(platform.get("deserializers")):
        if isinstance(deser, dict):
            name = _chip_name(deser.get("name"))
            if name and name not in deserializers:
                deserializers.append(name)
    for sensor in _as_list(platform.get("imageSensors") or platform.get("image_sensors")):
        if isinstance(sensor, dict):
            name = _chip_name(sensor.get("name"))
            if name and name not in sensors:
                sensors.append(name)

    return {
        "platform_config": platform_config,
        "deserializers": deserializers,
        "serializers": serializers,
        "sensors": sensors,
    }


def generate_board_skeleton(
    platform: dict,
    name: str = "",
    host: str = "",
    workdir: str = "~/cbn",
) -> dict:
    """平台 JSON → 板卡 profile 骨架。

    返回的 dict 可直接序列化为 yaml；``pending_fields`` 列出所有需要
    人工或探测补全的路径，供前端高亮。
    """
    platform = platform if isinstance(platform, dict) else {}
    found = _collect_from_platform(platform)
    pending: list[str] = []

    board: dict[str, Any] = {
        "name": name or "draft",
        "host": host or PENDING_MARK,
        "password": "",
        "workdir": workdir,
        "board_type": "linux",
    }
    if not host:
        pending.append("board.host")
    if found["platform_config"]:
        board["platform_config"] = found["platform_config"]

    deserializer = found["deserializers"][0] if found["deserializers"] else ""
    serializer = found["serializers"][0] if found["serializers"] else ""
    if not deserializer:
        pending.append("components.deserializer")
    if not serializer:
        pending.append("components.serializer")
    if not found["sensors"]:
        pending.append("components.sensors_available")

    sensors = [s for s in found["sensors"] if s.upper().startswith(_SENSOR_PREFIXES)]

    pending.extend([
        "usable_mask_positions",
        "mask_positions",
    ])

    return {
        "inherit": "defaults",
        "name": name or "draft",
        "board": board,
        "middle": {
            "use_middle": False,
            "user": "",
            "host": "",
            "port": 22,
            "password": "",
            "dir": "",
            "txt_dir": "",
        },
        "components": {
            "deserializer": deserializer,
            "serializer": serializer,
            "power": "",
            "sensors_available": sensors,
            "drv_sos": [],
        },
        "usable_mask_positions": [],
        "mask_positions": {},
        "pending_fields": pending,
    }


def strip_pending_fields(skeleton: dict) -> dict:
    """去掉生成期的辅助键，得到可直接写盘的 yaml 内容。"""
    data = copy.deepcopy(skeleton or {})
    data.pop("pending_fields", None)
    return data


def _drafts_root() -> str:
    from app.core.test_profile import PROFILES_DIR

    return os.path.join(PROFILES_DIR, DRAFTS_DIR)


def save_draft(skeleton: dict, layer: str = "boards", name: str = "") -> dict:
    """把骨架/回填结果写进 ``runtime/profiles/_drafts/``。

    草稿与正式层完全隔离：``_`` 开头的目录不会被 ``list_profiles`` 枚举，
    人工确认后才由人移进 ``boards/`` / ``projects/``。同名草稿不覆盖，
    自动追加 ``-2``、``-3`` 后缀，保留每次生成的痕迹。
    """
    import yaml

    if layer not in ("boards", "projects"):
        raise ValueError(f"草稿只能落在 boards / projects 层: {layer!r}")
    stem = (name or (skeleton or {}).get("name") or "draft").strip() or "draft"
    stem = re.sub(r"[^A-Za-z0-9_.\-]+", "_", stem).strip("._") or "draft"

    root = os.path.join(_drafts_root(), layer)
    os.makedirs(root, exist_ok=True)
    candidate = os.path.join(root, f"{stem}.yaml")
    index = 2
    while os.path.exists(candidate):
        candidate = os.path.join(root, f"{stem}-{index}.yaml")
        index += 1

    content = strip_pending_fields(skeleton)
    for key in ("probe",):
        content.pop(key, None)
    with open(candidate, "w", encoding="utf-8") as f:
        yaml.safe_dump(content, f, allow_unicode=True, sort_keys=False)

    rel = os.path.relpath(candidate, _drafts_root()).replace(os.sep, "/")
    return {"path": f"{DRAFTS_DIR}/{rel}", "name": os.path.basename(candidate)}


# ---------------------------------------------------------------------------
# 3.2 用例库 → criterion_mapping 草稿
# ---------------------------------------------------------------------------

# 没有 defaults 时使用的内置判据配置（与 defaults.yaml 保持一致）
_BUILTIN_CRITERION_SPECS: dict[str, dict] = {
    "log_keyword_present": {"oracle": "keyword", "threshold": 0.8},
    "log_keyword_absent": {"oracle": "absent"},
    "return_code_zero": {"oracle": "return_code"},
    "file_exists_yuv": {"oracle": "file", "min_count": 1},
    "long_run_no_error": {"oracle": "duration"},
    "loop_no_error": {"oracle": "loop"},
    "numeric_fps": {"oracle": "numeric", "tolerance": 0.2},
}

_ABSENT_PATTERNS = (
    r'不出现', r'不应出现', r'不得出现',
    r'not.*(?:appear|present|occur)',
)
# 「无报错 / 不报错」描述的是输出整体干净，不是某个关键字缺失
_CLEAN_OUTPUT_PATTERNS = (
    r'无.*(?:报错|错误|异常|失败)',
    r'不报错', r'没有.*(?:报错|错误|异常)',
    r'no\s+error', r'without\s+error',
)
_LONG_RUN_PATTERNS = (
    r'长时间', r'持续运行', r'稳定运行', r'老化',
    r'\d+\s*(?:分钟|小时)\s*无', r'long[- ]run',
)
_LOOP_PATTERNS = (r'循环', r'反复', r'重复.*次', r'loop', r'repeat')
_FPS_PATTERNS = (r'fps', r'帧率', r'frame\s*rate')
_KEYWORD_ID_RE = re.compile(r'\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b')


def _criterion_types_for(expected: str) -> set[str]:
    """从一条预期结果推断它涉及哪些判据类型。

    复用 ExpectedResultParser 的解析结果，再补齐它不直接暴露出来的类型
    （关键字缺失、长跑、循环）。
    """
    from app.core.expected_parser import ExpectedResultParser

    text = str(expected or "")
    if not text.strip():
        return set()

    found: set[str] = set()
    criteria = ExpectedResultParser().parse(text)

    if criteria.file_check:
        found.add("file_exists_yuv")
    if criteria.fps_stability_check:
        found.add("numeric_fps")
    elif any(re.search(p, text, re.IGNORECASE) for p in _FPS_PATTERNS):
        found.add("numeric_fps")

    lowered = text.lower()
    if any(re.search(p, text, re.IGNORECASE) for p in _ABSENT_PATTERNS):
        found.add("log_keyword_absent")
    if any(re.search(p, text, re.IGNORECASE) for p in _LONG_RUN_PATTERNS):
        found.add("long_run_no_error")
    if any(re.search(p, text, re.IGNORECASE) for p in _LOOP_PATTERNS):
        found.add("loop_no_error")

    # 有具体关键字、技术标识符，或明确说「出现/包含」某内容 → 关键字存在
    has_idents = bool(_KEYWORD_ID_RE.search(text))
    if criteria.keywords or has_idents or re.search(r'出现|包含，?含?|printed|appears', text):
        found.add("log_keyword_present")

    # 整体干净输出且没有更具体的判据 → 退出码判据
    clean = any(re.search(p, text, re.IGNORECASE) for p in _CLEAN_OUTPUT_PATTERNS)
    if clean and not found:
        found.add("return_code_zero")

    return found


def _load_cases_from_files(files: Iterable[str], warnings: list[str]) -> list[dict]:
    from app.core.excel_handler import ExcelHandler

    cases: list[dict] = []
    for path in files or []:
        try:
            handler = ExcelHandler(str(path))
            loaded = handler.load(str(path))
        except Exception as exc:  # 单个文件坏掉不影响整体统计
            warnings.append(f"跳过 {os.path.basename(str(path))}：{exc}")
            continue
        for tc in loaded:
            cases.append({
                "case_id": getattr(tc, "case_id", ""),
                "expected_result": getattr(tc, "expected_result", ""),
            })
    return cases


def generate_criterion_draft(
    files: Iterable[str] = (),
    cases: Iterable[dict] | None = None,
    defaults: dict | None = None,
) -> dict:
    """统计用例库中出现的判据类型，生成 ``criterion_mapping`` 草稿。

    只覆盖用例里实际出现的类型；阈值沿用 defaults（或内置值），
    并标记 ``needs_review`` 提醒人工确认。
    """
    warnings: list[str] = []
    case_list = list(cases or [])
    if not case_list and files:
        case_list = _load_cases_from_files(files, warnings)

    base_specs = {}
    if isinstance(defaults, dict) and isinstance(defaults.get("criterion_mapping"), dict):
        base_specs.update(defaults["criterion_mapping"])
    for key, spec in _BUILTIN_CRITERION_SPECS.items():
        base_specs.setdefault(key, spec)

    counts: dict[str, int] = {}
    for case in case_list:
        for crit in _criterion_types_for((case or {}).get("expected_result", "")):
            counts[crit] = counts.get(crit, 0) + 1

    mapping: dict[str, dict] = {}
    for crit in sorted(counts):
        mapping[crit] = copy.deepcopy(base_specs.get(crit) or {})

    if not case_list:
        warnings.append("没有可统计的用例：请先上传用例文件或传入 cases")

    return {
        "criterion_mapping": mapping,
        "case_counts": counts,
        "total_cases": len(case_list),
        "warnings": warnings,
        "needs_review": bool(mapping),
    }

