"""§13 常量/变量：规则抽取（供 swe3_common_scan 复用）。"""
from app.core import swe3_const_var as cv

SAMPLE_HEADER = '''\
#ifndef FOO_H
#define FOO_H

/** 摄像头默认分辨率 */
#define CAMPWR_DEFAULT_RES  1280
#define MAX_LINK_COUNT 4  // 最多链路数

namespace cam {
const uint32_t kVendorId = 0x10DE;
}

class CameraSerializer {
public:
    /** 最大通道数 */
    static constexpr uint32_t kMaxChannel = 4;
    static const char* const kDefaultName = "serializer";

    NvMediaStatus m_status;
    uint32_t m_frameCount = 0U;
    std::unique_ptr<Foo> m_foo{};
};

#endif
'''


def test_extract_defines():
    rows = cv.extract_from_text("include/foo.h", SAMPLE_HEADER)
    consts = {r["name"]: r for r in rows if r["kind"] == "const"}
    assert "CAMPWR_DEFAULT_RES" in consts
    assert consts["CAMPWR_DEFAULT_RES"]["value"] == "1280"
    assert consts["CAMPWR_DEFAULT_RES"]["type"] == "宏"
    assert consts["MAX_LINK_COUNT"]["value"] == "4"       # 行尾注释被剥掉
    assert "FOO_H" not in consts                         # guard 宏没有 value，不算


def test_extract_namespace_const():
    rows = cv.extract_from_text("include/foo.h", SAMPLE_HEADER)
    consts = {r["name"]: r for r in rows if r["kind"] == "const"}
    assert "kVendorId" in consts
    assert consts["kVendorId"]["value"] == "0x10DE"


def test_extract_class_members():
    rows = cv.extract_from_text("include/foo.h", SAMPLE_HEADER)
    by = {(r["owner"], r["kind"], r["name"]): r for r in rows}
    assert ("CameraSerializer", "const", "kMaxChannel") in by
    assert by[("CameraSerializer", "const", "kMaxChannel")]["type"] == "uint32_t"
    assert by[("CameraSerializer", "const", "kMaxChannel")]["value"] == "4"
    assert ("CameraSerializer", "var", "m_status") in by
    assert by[("CameraSerializer", "var", "m_status")]["type"] == "NvMediaStatus"
    assert ("CameraSerializer", "var", "m_frameCount") in by
    assert by[("CameraSerializer", "var", "m_frameCount")]["value"] == "0U"


def test_extract_dedupes():
    rows = cv.extract_from_text("x.h", "#define A_B_C 1\n#define A_B_C 2\n")
    assert [r["name"] for r in rows] == ["A_B_C"]


def test_extract_skips_function_like_members():
    text = "class K {\n  NvMediaStatus DoWork(int a);\n  uint32_t m_n;\n};\n"
    names = {r["name"] for r in cv.extract_from_text("k.h", text)}
    assert "m_n" in names
    assert "DoWork" not in names


def test_strip_internal():
    rows = cv.extract_from_text("x.h", "#define A_B_C 1\n")
    assert "_doc" in rows[0]
    pub = cv.strip_internal(rows)
    assert all(not k.startswith("_") for k in pub[0])


# ---- 多行聚合初始化器 / 长值（第 15 章变量表要用）----

SAMPLE_MULTILINE = '''\
// Revision table
static const Revision supportedRevisions[] = {
    { CDI_IMX623_REV_0, 0x00u },
    { CDI_IMX623_REV_1, 0x01u },   // 第二版
};

static const uint32_t colorIndex[4] = {0u, 1u, 2u, 3u};

static const char* const kName = "a;b";
'''


def test_extract_multiline_aggregate_initializer():
    rows = cv.extract_from_text("cam/cdi_imx623.c", SAMPLE_MULTILINE)
    consts = {r["name"]: r for r in rows if r["kind"] == "const"}
    rev = consts["supportedRevisions"]
    assert rev["type"] == "Revision"
    # 跨行原样保留（行尾注释剥离）
    assert rev["value"] == (
        "{\n"
        "    { CDI_IMX623_REV_0, 0x00u },\n"
        "    { CDI_IMX623_REV_1, 0x01u },\n"
        "}"
    )
    assert rev["source"] == "cam/cdi_imx623.c"


def test_extract_single_line_braces_array():
    rows = cv.extract_from_text("cam/cdi_imx623.c", SAMPLE_MULTILINE)
    consts = {r["name"]: r for r in rows if r["kind"] == "const"}
    assert consts["colorIndex"]["value"] == "{0u, 1u, 2u, 3u}"
    assert consts["colorIndex"]["type"] == "uint32_t"


def test_extract_semicolon_inside_string_does_not_split():
    rows = cv.extract_from_text("cam/a.c", SAMPLE_MULTILINE)
    consts = {r["name"]: r for r in rows if r["kind"] == "const"}
    assert consts["kName"]["value"] == '"a;b"'


def test_clean_value_no_longer_truncates():
    long_val = "{\n" + "\n".join(f"  {{MODE_{i}, 0x{i:02x}u}}," for i in range(20)) + "\n}"
    assert len(long_val) > 120
    out = cv._clean_value(long_val)
    assert out == long_val
    assert "..." not in out


def test_clean_value_strips_line_comments_keeps_newlines():
    assert cv._clean_value("{\n  a, // 注释\n  b,\n}") == "{\n  a,\n  b,\n}"
