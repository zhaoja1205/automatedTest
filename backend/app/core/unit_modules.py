"""单元测试用例 — Module 划分的数据规范与校验。

第一层 category 固定（见 ``UNIT_MODULE_CATEGORIES``），
第二层为器件名称（如 imx728v3），第三层为代码文件（相对路径）。
AI 返回的原始结构在这里做归一化：类别别名纠正、器件名去掉编号前缀、
过滤非输入文件、去重，未能归属的文件统一进入 ``unassigned_files``。
"""
from __future__ import annotations

import re
from typing import Optional

UNIT_MODULE_CATEGORIES = (
    "Serializer",
    "Deserializer",
    "EEPROM",
    "CameraModule",
    "nvsipl_camera",
    "nvsipl_multicast",
    "PMIC",
)

# 英文别名按「去除非字母数字并转小写」后匹配，兼容 AI 输出的大小写 / 空格差异
_EN_CATEGORY_ALIASES = {
    "serializer": "Serializer",
    "ser": "Serializer",
    "deserializer": "Deserializer",
    "des": "Deserializer",
    "eeprom": "EEPROM",
    "cameramodule": "CameraModule",
    "camera": "CameraModule",
    "nvsiplcamera": "nvsipl_camera",
    "nvsiplmulticast": "nvsipl_multicast",
    "pmic": "PMIC",
}

# 中文别名（AI 偶尔会用中文类别名）
_CN_CATEGORY_ALIASES = {
    "串行器": "Serializer",
    "解串器": "Deserializer",
    "相机模组": "CameraModule",
    "相机模块": "CameraModule",
    "电源管理": "PMIC",
}

# 器件名前的三级编号，例如 "1.1 imx728v3" / "1.1. imx728v3" / "1.1、imx728v3"
_DEVICE_NUMBERING_PREFIX = re.compile(r"^\s*\d+(?:\.\d+)+(?:\s|[、,，:：\-\.])*")


def canonical_category(value) -> Optional[str]:
    """把 AI 返回的类别名归一化为固定类别之一，无法识别时返回 None。"""
    text = str(value or "").strip()
    if not text:
        return None
    if text in _CN_CATEGORY_ALIASES:
        return _CN_CATEGORY_ALIASES[text]
    compact = re.sub(r"[^0-9a-z]", "", text.lower())
    return _EN_CATEGORY_ALIASES.get(compact)


def strip_device_numbering(name) -> str:
    """去掉器件名前的编号，例如 ``1.1 imx728v3`` → ``imx728v3``。"""
    text = str(name or "").strip()
    return _DEVICE_NUMBERING_PREFIX.sub("", text).strip()


def normalize_division(raw: dict, allowed_files: list[str]) -> dict:
    """把 AI 返回的 Module 划分归一化为前端可直接使用的结构。

    - 类别必须属于 ``UNIT_MODULE_CATEGORIES``，别名自动纠正
    - 器件名去掉编号前缀；同名器件（不区分大小写）合并
    - 只接受输入清单中的文件，同一文件只保留第一次归属
    - 类别无法识别、AI 明确列入 unassigned_files、以及漏掉的文件，
      统一按输入顺序进入 ``unassigned_files``
    """
    allowed = list(dict.fromkeys(path for path in allowed_files if isinstance(path, str)))
    allowed_set = set(allowed)

    seen_files: set[str] = set()
    unassigned: set[str] = set()
    # category -> {device_name_lower: {"name": ..., "files": [...]}}
    categories: dict[str, dict[str, dict]] = {}

    modules = raw.get("modules") if isinstance(raw, dict) else None
    for module in modules if isinstance(modules, list) else []:
        if not isinstance(module, dict):
            continue
        category = canonical_category(module.get("category"))
        devices = module.get("devices")
        for device in devices if isinstance(devices, list) else []:
            if not isinstance(device, dict):
                continue
            name = strip_device_numbering(device.get("name")) or "未命名器件"
            files = []
            for file_path in device.get("files") or []:
                if not isinstance(file_path, str):
                    continue
                relative = file_path.strip().replace("\\", "/")
                if relative not in allowed_set or relative in seen_files:
                    continue
                seen_files.add(relative)
                files.append(relative)
            if not files:
                continue
            if category is None:
                # 类别不在固定清单中：文件不强行归类，交给用户手动分配
                unassigned.update(files)
                continue
            buckets = categories.setdefault(category, {})
            key = name.lower()
            bucket = buckets.get(key)
            if bucket is None:
                buckets[key] = {"name": name, "files": files}
            else:
                bucket["files"].extend(files)

    # AI 显式列出的未分配文件
    if isinstance(raw, dict):
        for file_path in raw.get("unassigned_files") or []:
            if not isinstance(file_path, str):
                continue
            relative = file_path.strip().replace("\\", "/")
            # 已在器件中的文件以归属为准，忽略 AI 同时列出的未分配
            if relative in allowed_set and relative not in seen_files:
                unassigned.add(relative)

    # 输入清单中 AI 漏掉的文件同样进入未分配
    for file_path in allowed:
        if file_path not in seen_files:
            unassigned.add(file_path)

    normalized_modules = []
    for category in UNIT_MODULE_CATEGORIES:
        buckets = categories.get(category)
        if not buckets:
            continue
        normalized_modules.append({
            "category": category,
            "devices": list(buckets.values()),
        })

    unassigned_files = [path for path in allowed if path in unassigned]
    return {
        "modules": normalized_modules,
        "unassigned_files": unassigned_files,
    }
