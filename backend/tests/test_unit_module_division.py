"""单元测试用例：AI 三级 Module 划分。

覆盖：AI 返回结构归一化（类别别名 / 编号前缀 / 去重 / 未分配）、
AIService 调用与缓存、划分接口的路径校验与上限。
"""
import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

_HERE = Path(__file__).resolve().parent
_BACKEND_DIR = _HERE.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.ai.cache import AICache  # noqa: E402
from app.ai.providers.base import LLMResponse  # noqa: E402
from app.ai.service import AIService  # noqa: E402
from app.api import casegen_routes  # noqa: E402
from app.api.casegen_routes import (  # noqa: E402
    DivideUnitModulesRequest,
    _collect_divide_files,
    divide_unit_test_modules,
)
from app.core.unit_modules import (  # noqa: E402
    UNIT_MODULE_CATEGORIES,
    canonical_category,
    normalize_division,
    strip_device_numbering,
)


FILES = [
    {"relative_path": "serializer/max9295.c", "name": "max9295.c", "language": "C"},
    {"relative_path": "camera/cdi_imx728.c", "name": "cdi_imx728.c", "language": "C"},
    {"relative_path": "camera/imx728_reg.c", "name": "imx728_reg.c", "language": "C"},
    {"relative_path": "misc/unknown.c", "name": "unknown.c", "language": "C"},
]
ALLOWED = [file["relative_path"] for file in FILES]


def test_canonical_category_aliases():
    assert canonical_category("serializer") == "Serializer"
    assert canonical_category("Camera Module") == "CameraModule"
    assert canonical_category("nvsipl-camera") == "nvsipl_camera"
    assert canonical_category("串行器") == "Serializer"
    assert canonical_category("未知类别") is None


def test_strip_device_numbering():
    assert strip_device_numbering("1.1 imx728v3") == "imx728v3"
    assert strip_device_numbering("1.1、max9295") == "max9295"
    assert strip_device_numbering("1.1. imx728") == "imx728"
    # 器件型号本身含数字时不应被误删
    assert strip_device_numbering("max9295") == "max9295"


def test_normalize_division_full_structure():
    raw = {
        "modules": [
            {
                "category": "serializer",
                "devices": [
                    {"name": "1.1 max9295", "files": ["serializer/max9295.c"]},
                ],
            },
            {
                "category": "CameraModule",
                "devices": [
                    {
                        "name": "imx728v3",
                        "files": ["camera/cdi_imx728.c", "camera/imx728_reg.c"],
                    },
                ],
            },
        ],
        "unassigned_files": ["misc/unknown.c", "not-in-input.c"],
    }
    result = normalize_division(raw, ALLOWED)

    assert [m["category"] for m in result["modules"]] == ["Serializer", "CameraModule"]
    assert result["modules"][0]["devices"] == [
        {"name": "max9295", "files": ["serializer/max9295.c"]}
    ]
    assert result["modules"][1]["devices"] == [
        {
            "name": "imx728v3",
            "files": ["camera/cdi_imx728.c", "camera/imx728_reg.c"],
        }
    ]
    # 非输入文件被丢弃，输入清单里 AI 漏掉的文件进入未分配
    assert result["unassigned_files"] == ["misc/unknown.c"]


def test_normalize_division_ignores_unassigned_that_are_assigned():
    raw = {
        "modules": [
            {
                "category": "Serializer",
                "devices": [{"name": "max9295", "files": ["serializer/max9295.c"]}],
            }
        ],
        # AI 同时把已归属的文件列进未分配，应以器件归属为准
        "unassigned_files": ["serializer/max9295.c", "misc/unknown.c"],
    }
    result = normalize_division(raw, ["serializer/max9295.c", "misc/unknown.c"])
    assert result["unassigned_files"] == ["misc/unknown.c"]


def test_normalize_division_duplicate_and_invalid_category():
    raw = {
        "modules": [
            {
                "category": "Serializer",
                "devices": [
                    {"name": "max9295", "files": ["serializer/max9295.c"]},
                    {"name": "max9295", "files": ["camera/cdi_imx728.c"]},
                ],
            },
            {
                "category": "NotACategory",
                "devices": [
                    {"name": "x", "files": ["camera/imx728_reg.c"]},
                ],
            },
        ]
    }
    result = normalize_division(raw, ALLOWED)

    # 同名器件合并；同一文件只保留第一次归属
    assert len(result["modules"]) == 1
    assert result["modules"][0]["devices"][0]["name"] == "max9295"
    assert result["modules"][0]["devices"][0]["files"] == [
        "serializer/max9295.c",
        "camera/cdi_imx728.c",
    ]
    # 类别无法识别 → 文件进入未分配；清单里漏掉的文件也进入未分配
    assert result["unassigned_files"] == ["camera/imx728_reg.c", "misc/unknown.c"]


def test_normalize_division_ignores_empty_devices_and_bad_items():
    raw = {
        "modules": [
            "not-a-dict",
            {"category": "PMIC", "devices": "not-a-list"},
            {"category": "PMIC", "devices": [{"name": "pmic", "files": []}]},
            {"category": "PMIC", "devices": [{"name": "pmic", "files": [1, None]}]},
        ]
    }
    result = normalize_division(raw, [])
    assert result == {"modules": [], "unassigned_files": []}


class _FakeProvider:
    name = "fake"

    def __init__(self, content: str):
        self.content = content
        self.calls = 0

    async def complete(self, system_prompt, user_prompt, *, model="", temperature=0.3, max_tokens=2048):
        self.calls += 1
        return LLMResponse(
            content=self.content,
            model="fake-model",
            input_tokens=11,
            output_tokens=22,
        )


def _ai_service(tmp_path: Path, content: str) -> AIService:
    service = AIService({
        "ai_enabled": True,
        "ai_protocol": "openai",
        "ai_api_key": "test-key",
        "ai_cache_ttl_hours": 1,
    })
    service._provider = _FakeProvider(content)  # noqa: SLF001 — 测试替身
    service._cache = AICache(cache_dir=str(tmp_path / "ai_cache"), ttl_hours=1)
    return service


def test_ai_service_divide_modules(tmp_path: Path):
    content = (
        '{"modules": ['
        '{"category": "Serializer", "devices": ['
        '{"name": "max9295", "files": ["serializer/max9295.c"]}]},'
        '{"category": "CameraModule", "devices": ['
        '{"name": "imx728v3", "files": ["camera/cdi_imx728.c", "camera/imx728_reg.c"]}]}'
        '], "unassigned_files": ["misc/unknown.c"]}'
    )
    service = _ai_service(tmp_path, content)
    result = asyncio.run(service.divide_unit_modules(FILES))

    assert result["modules"][0]["devices"][0]["name"] == "max9295"
    assert result["unassigned_files"] == ["misc/unknown.c"]
    assert result["_model"] == "fake-model"
    assert result["_tokens"] == 33

    # 同样输入再调用一次应命中缓存，不再请求模型
    cached = asyncio.run(service.divide_unit_modules(FILES))
    assert cached["_from_cache"] is True
    assert service._provider.calls == 1

    # force_refresh 跳过缓存
    refreshed = asyncio.run(service.divide_unit_modules(FILES, force_refresh=True))
    assert not refreshed.get("_from_cache")
    assert service._provider.calls == 2


def test_ai_service_divide_modules_errors(tmp_path: Path):
    disabled = AIService({"ai_enabled": False})
    assert asyncio.run(disabled.divide_unit_modules([]))["_error"] == "AI 功能未启用"

    service = _ai_service(tmp_path, "not json at all")
    result = asyncio.run(service.divide_unit_modules(FILES, force_refresh=True))
    assert "_error" in result


def _write(path: Path, content: str = "int x;\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_collect_divide_files(tmp_path: Path):
    _write(tmp_path / "a.cpp")
    _write(tmp_path / "sub" / "b.h")

    valid, invalid = _collect_divide_files(str(tmp_path), [
        "a.cpp", "sub/b.h", "a.cpp", "missing.c", "./sub/b.h",
    ])
    assert [item["relative_path"] for item in valid] == ["a.cpp", "sub/b.h"]
    assert valid[1]["language"] == "C/C++"
    assert invalid == ["missing.c"]

    with pytest.raises(HTTPException) as escape:
        _collect_divide_files(str(tmp_path), ["../outside.c"])
    assert escape.value.status_code == 400

    with pytest.raises(HTTPException) as absolute:
        _collect_divide_files(str(tmp_path), [str(tmp_path / "a.cpp")])
    assert absolute.value.status_code == 400


class _StubAIService:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled

    async def divide_unit_modules(self, files, force_refresh=False):
        return {
            "modules": [
                {
                    "category": "CameraModule",
                    "devices": [
                        {"name": "imx728", "files": [files[0]["relative_path"]]},
                    ],
                }
            ],
            "unassigned_files": [file["relative_path"] for file in files[1:]],
            "_model": "stub-model",
            "_tokens": 5,
        }


def test_divide_modules_endpoint(tmp_path: Path, monkeypatch):
    _write(tmp_path / "a.c")
    _write(tmp_path / "b.c")
    monkeypatch.setattr(casegen_routes, "_get_ai_service", lambda: _StubAIService())

    result = asyncio.run(divide_unit_test_modules(DivideUnitModulesRequest(
        directory=str(tmp_path), files=["a.c", "b.c", "gone.c"],
    )))
    assert result["file_count"] == 2
    assert result["invalid_files"] == ["gone.c"]
    assert result["modules"][0]["devices"][0]["name"] == "imx728"
    assert result["unassigned_files"] == ["b.c"]
    assert result["categories"] == list(UNIT_MODULE_CATEGORIES)
    assert result["_model"] == "stub-model"


def test_divide_modules_endpoint_guards(tmp_path: Path, monkeypatch):
    _write(tmp_path / "a.c")
    _write(tmp_path / "b.c")

    monkeypatch.setattr(casegen_routes, "_MAX_DIVIDE_FILES", 1)
    with pytest.raises(HTTPException) as too_many:
        asyncio.run(divide_unit_test_modules(DivideUnitModulesRequest(
            directory=str(tmp_path), files=["a.c", "b.c"],
        )))
    assert too_many.value.status_code == 400

    monkeypatch.setattr(casegen_routes, "_MAX_DIVIDE_FILES", 300)
    monkeypatch.setattr(casegen_routes, "_get_ai_service", lambda: _StubAIService(enabled=False))
    with pytest.raises(HTTPException) as disabled:
        asyncio.run(divide_unit_test_modules(DivideUnitModulesRequest(
            directory=str(tmp_path), files=["a.c"],
        )))
    assert disabled.value.status_code == 400

    with pytest.raises(HTTPException) as empty:
        asyncio.run(divide_unit_test_modules(DivideUnitModulesRequest(
            directory=str(tmp_path), files=["gone.c"],
        )))
    assert empty.value.status_code == 400
