"""YUV 裸数据转 RGB 的回归测试。

重点是 4:2:2 打包格式（UYVY / YUYV）的色度平面：4:2:2 只在水平方向
降采样，垂直方向每行都有独立的 U/V。早期实现按 4:2:0 取 ``h//2``，
只用到上半部分的色度并拉伸到全幅，导致图像下半部分颜色串行。
"""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core import yuv2img  # noqa: E402

# 上半部分是偏红的色度，下半部分是偏蓝的色度，Y 固定 128
_TOP_UV = (90, 128)
_BOTTOM_UV = (160, 200)

_CONV = {"uyvy": "uyvy_to_rgb", "yuyv": "yuyv_to_rgb"}


def _packed422_frame(w, h, fmt, top_uv=_TOP_UV, bottom_uv=_BOTTOM_UV):
    """按行构造 4:2:2 打包帧：上半用 top_uv，下半用 bottom_uv。"""
    data = bytearray(w * h * 2)
    for row in range(h):
        u, v = top_uv if row < h // 2 else bottom_uv
        for x in range(0, w, 2):
            off = (row * w + x) * 2
            if fmt == "uyvy":       # U Y0 V Y1
                data[off:off + 4] = bytes((u, 128, v, 128))
            else:                   # YUYV: Y0 U Y1 V
                data[off:off + 4] = bytes((128, u, 128, v))
    return bytes(data)


@pytest.mark.skipif(not yuv2img._PIL_AVAILABLE, reason="需要 Pillow")
@pytest.mark.parametrize("fmt", ["uyvy", "yuyv"])
def test_packed422_uses_chroma_of_every_row(fmt):
    w, h = 16, 8
    img = getattr(yuv2img, _CONV[fmt])(
        _packed422_frame(w, h, fmt), w, h, limited=False)
    top = img.getpixel((0, 0))
    bottom = img.getpixel((0, h - 1))
    assert top != bottom, "下半部分应使用自己的色度，不能串成上半部分的颜色"

    # 与纯色参考帧逐行比对，确认每行色度都按本行取值
    for row, uv in ((0, _TOP_UV), (h - 1, _BOTTOM_UV)):
        ref = getattr(yuv2img, _CONV[fmt])(
            _packed422_frame(w, h, fmt, uv, uv), w, h, limited=False)
        assert img.getpixel((0, row)) == ref.getpixel((0, row))


@pytest.mark.parametrize("fmt", ["uyvy", "yuyv"])
def test_fallback_encoder_uses_chroma_of_every_row(fmt):
    w, h = 16, 8
    rgb = yuv2img._fallback_yuv_to_rgb(
        _packed422_frame(w, h, fmt), w, h, fmt, limited=False)
    stride = w * 3
    top = tuple(rgb[0:3])
    bottom = tuple(rgb[(h - 1) * stride:(h - 1) * stride + 3])
    assert top != bottom


@pytest.mark.skipif(not yuv2img._PIL_AVAILABLE, reason="需要 Pillow")
def test_uyvy_and_yuyv_are_different_interpretations():
    w, h = 16, 8
    data = _packed422_frame(w, h, "uyvy")
    uyvy = yuv2img.uyvy_to_rgb(data, w, h, limited=False).getpixel((0, 0))
    yuyv = yuv2img.yuyv_to_rgb(data, w, h, limited=False).getpixel((0, 0))
    # 同一份字节按两种布局解读，U/V 互换，颜色必然不同
    assert uyvy != yuyv


@pytest.mark.skipif(not yuv2img._PIL_AVAILABLE, reason="需要 Pillow")
def test_420_chroma_still_vertical_subsampled():
    w, h = 16, 8
    n = w * h
    data = bytes([128]) * n + bytes([128]) * (n // 2)
    assert yuv2img.nv12_to_rgb(data, w, h, limited=False).getpixel(
        (0, 0)) == (128, 128, 128)
    assert yuv2img.i420_to_rgb(data, w, h, limited=False).getpixel(
        (0, 0)) == (128, 128, 128)
