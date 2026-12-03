"""预期结果 YUV 标注解析与按相机序号匹配测试。

标注格式：``cam0：（1920x1080, uyvy）``，序号对应 YUV 文件名里的
``cam_<序号>``（如 ``default_cam_10_out_0.yuv``），从 0 开始。
同一用例可写多条标注，也兼容不带序号的旧写法 ``yuv图（1920x1536）``。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.executor_adapter import (  # noqa: E402
    _YuvAnnotation,
    _parse_cam_index_from_filename,
    _parse_pixfmt_from_text,
    _parse_resolution_from_text,
    _parse_yuv_annotations,
    _select_yuv_annotation,
)


def test_parse_multiple_cam_annotations():
    text = (
        "1、执行命令无报错，可生成.yuv文件\n"
        "2、cam0：（1920x1080, uyvy）可正常查看，无异常\n"
        "3、cam1：（1920x1536, nv12）可正常查看，无异常\n"
    )
    annotations = _parse_yuv_annotations(text)
    assert annotations == [
        _YuvAnnotation(index=0, width=1920, height=1080, pixfmt="uyvy"),
        _YuvAnnotation(index=1, width=1920, height=1536, pixfmt="nv12"),
    ]


def test_annotation_index_matches_cam_in_filename():
    annotations = _parse_yuv_annotations(
        "cam0：（1920x1080, uyvy）\ncam10：（1280x720, yuyv）\n")
    # cam_10 不能被误识别成 cam_1
    assert _parse_cam_index_from_filename("default_cam_10_out_0.yuv") == 10
    assert _parse_cam_index_from_filename("_cam_0_out_0.yuv") == 0
    assert _parse_cam_index_from_filename("no_index.yuv") is None

    assert _select_yuv_annotation(
        annotations, "default_cam_0_out_0.yuv").pixfmt == "uyvy"
    assert _select_yuv_annotation(
        annotations, "default_cam_10_out_0.yuv").pixfmt == "yuyv"


def test_unindexed_annotation_applies_to_all_files():
    annotations = _parse_yuv_annotations(
        "2、yuv图（1920x1536）可正常查看，无异常")
    assert annotations == [
        _YuvAnnotation(index=None, width=1920, height=1536, pixfmt=None),
    ]
    selected = _select_yuv_annotation(annotations, "default_cam_3_out_0.yuv")
    assert (selected.width, selected.height) == (1920, 1536)


def test_unindexed_annotation_is_default_fallback():
    annotations = _parse_yuv_annotations(
        "yuv图（1920x1536）可正常查看\ncam5：（1280x720, yuyv）可正常查看")
    # 命中序号的用专属标注，未命中的回退到默认标注
    assert _select_yuv_annotation(
        annotations, "default_cam_5_out_0.yuv").width == 1280
    default = _select_yuv_annotation(annotations, "default_cam_2_out_0.yuv")
    assert (default.width, default.height) == (1920, 1536)


def test_english_translation_not_treated_as_separate_annotation():
    text = (
        "2、cam0：（1920x1080, uyvy）可正常查看，无异常\n"
        "2. The .yuv(1920x1080,uyvy) file can be viewed normally\n"
    )
    annotations = _parse_yuv_annotations(text)
    assert annotations == [
        _YuvAnnotation(index=0, width=1920, height=1080, pixfmt="uyvy"),
    ]


def test_english_only_expectation_still_parses():
    annotations = _parse_yuv_annotations(
        "The .yuv(1920x1080,uyvy) file can be viewed normally")
    assert annotations == [
        _YuvAnnotation(index=None, width=1920, height=1080, pixfmt="uyvy"),
    ]


def test_old_yuv_index_syntax_still_supported():
    annotations = _parse_yuv_annotations("yuv图10（1920x1080, uyvy）可正常查看")
    assert annotations == [
        _YuvAnnotation(index=10, width=1920, height=1080, pixfmt="uyvy"),
    ]


def test_legacy_resolution_without_yuv_prefix():
    text = "分辨率（1920x1080, uyvy）正常"
    assert _parse_yuv_annotations(text) == []
    assert _parse_resolution_from_text(text) == (1920, 1080)
    assert _parse_pixfmt_from_text(text) == "uyvy"
