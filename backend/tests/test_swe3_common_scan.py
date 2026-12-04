"""§13 共通定义自动识别（swe3_common_scan）单元测试。"""
import json
import re
from pathlib import Path

import pytest

from app.core import swe3_common_scan as cs


SAMPLE_H = """
/** 相机默认分辨率 */
#define CAMPWR_DEFAULT_RES 1920

#define CAM_FPS_MAX 60   // 最大帧率

namespace camera {
constexpr int kVendorId = 0x1234;
}

enum class PixelFormat : uint8_t {
    kRaw8 = 0,
    kRaw10,      // 10bit
    kRgb888,
};

typedef struct {
    uint32_t width;
    uint32_t height;
    char name[32];
} ImageSize;

struct FrameMeta {
    uint64_t ts_us;   /* 时间戳 */
    int sensor_id;
};
"""


def test_parse_defines_and_namespace_const():
    rows = cs.cv.extract_from_text("cam/a.h", SAMPLE_H)
    consts = {r["name"]: r for r in rows if r["kind"] == "const"}
    assert consts["CAMPWR_DEFAULT_RES"]["value"] == "1920"
    assert consts["CAM_FPS_MAX"]["value"] == "60"
    assert consts["kVendorId"]["value"] == "0x1234"


def test_parse_enums_scoped_and_typedef_and_anonymous():
    enums = cs.parse_enums("cam/a.h", SAMPLE_H)
    by_name = {e["name"]: e for e in enums}
    assert "PixelFormat" in by_name
    assert [v["value"] for v in by_name["PixelFormat"]["values"]] == [
        "kRaw8", "kRaw10", "kRgb888"]
    assert [v["seq"] for v in by_name["PixelFormat"]["values"]] == ["1", "2", "3"]


def test_parse_structures_typedef_and_named():
    structs = {s["name"]: s for s in cs.parse_structures("cam/a.h", SAMPLE_H)}
    assert set(structs) == {"ImageSize", "FrameMeta"}
    img = structs["ImageSize"]
    assert [f["name"] for f in img["fields"]] == ["width", "height", "name"]
    assert img["fields"][2]["type"] == "char[32]"
    assert img["declaration"].startswith("struct ImageSize {")
    fm = structs["FrameMeta"]
    assert [f["name"] for f in fm["fields"]] == ["ts_us", "sensor_id"]


def test_parse_enum_with_assignments_and_comments():
    src = """
enum Mode {
    A = 1 << 2,
    B = A | 0x10, // 组合
    C = -1
};
"""
    enums = cs.parse_enums("x.h", src)
    assert [v["value"] for v in enums[0]["values"]] == ["A", "B", "C"]


def test_parse_struct_pointer_and_array_members():
    src = """
struct Buf {
    uint8_t *ptr;
    int vals[8];
    struct Buf *next;
};
"""
    s = cs.parse_structures("x.h", src)[0]
    assert [f["name"] for f in s["fields"]] == ["ptr", "vals", "next"]
    assert s["fields"][1]["type"] == "int[8]"


def test_config_file_detect():
    assert cs.parse_config_file("cfg/app.ini", "[dev]\nkey=1\n") is not None
    assert cs.parse_config_file("cfg/notes.txt", "just some words here\n") is None
    assert cs.parse_config_file("cfg/params.txt", "fps = 30\n") is not None


def test_scan_files_end_to_end(tmp_path, monkeypatch):
    root = tmp_path / "eng"
    (root / "cam").mkdir(parents=True)
    (root / "cfg").mkdir()
    (root / "cam" / "a.h").write_text(SAMPLE_H, encoding="utf-8")
    (root / "cfg" / "app.ini").write_text("fps=30\nmode=night\n", encoding="utf-8")
    monkeypatch.setattr(cs.engineering_store, "engineering_root", lambda pid: str(root))

    res = cs.scan_files("p1", ["cam/a.h", "cfg/app.ini", "cam/missing.h"])
    cd = res["common_defs"]
    assert {c["name"] for c in cd["constants"]} >= {"CAMPWR_DEFAULT_RES", "CAM_FPS_MAX"}
    assert [e["name"] for e in cd["enums"]] == ["PixelFormat"]
    assert {s["name"] for s in cd["structures"]} == {"ImageSize", "FrameMeta"}
    assert [c["location"] for c in cd["config_files"]] == ["cfg/app.ini"]
    assert cd["config_files"][0]["seq"] == "1"
    assert any(s["path"] == "cam/missing.h" for s in res["skipped"])
    # source：第 15 章表底「路径」行要用，必须从扫描一路带到落盘
    # source 统一带行号（第 15 章路径行要能跳到定义处）
    assert {c["source"].split(":")[0] for c in cd["constants"]} == {"cam/a.h"}
    assert {e["source"].split(":")[0] for e in cd["enums"]} == {"cam/a.h"}
    assert {s["source"].split(":")[0] for s in cd["structures"]} == {"cam/a.h"}
    assert all(re.fullmatch(r"cam/a\.h:\d+", c["source"]) for c in cd["constants"])
    # 落盘数据里不能残留 _pos
    assert all("_pos" not in c for c in cd["constants"])


def test_list_candidate_files_filters_keyword(tmp_path, monkeypatch):
    root = tmp_path / "eng"
    (root / "cam").mkdir(parents=True)
    (root / "cam" / "a.h").write_text("", encoding="utf-8")
    (root / "cam" / "b.cpp").write_text("", encoding="utf-8")
    (root / "cam" / "app.ini").write_text("", encoding="utf-8")
    monkeypatch.setattr(cs.engineering_store, "engineering_root", lambda pid: str(root))
    allf = cs.list_candidate_files("p1")
    assert len(allf) == 3
    assert cs.list_candidate_files("p1", "a.h")[0]["path"] == "cam/a.h"


def test_merge_defs_keeps_user_desc_and_is_idempotent():
    old = {"constants": [{"seq": "1", "name": "A", "value": "1", "desc": "用户写的"}],
           "variables": [], "enums": [], "structures": [], "config_files": []}
    new = {"constants": [{"seq": "1", "name": "A", "value": "1", "desc": "AI"},
                         {"seq": "2", "name": "B", "value": "2", "desc": "AI"}],
           "variables": [], "enums": [], "structures": [], "config_files": []}
    merged = cs.merge_defs(old, new)
    assert [c["name"] for c in merged["constants"]] == ["A", "B"]
    assert merged["constants"][0]["desc"] == "用户写的"
    assert merged["constants"][1]["desc"] == "AI"
    again = cs.merge_defs(merged, new)
    assert len(again["constants"]) == 2


def test_merge_defs_source_follows_latest_scan():
    """重扫时 source 以本次结果为准：新扫描有就刷新，没有就清空。"""
    old = {"constants": [
               {"name": "A", "value": "1", "desc": "用户写的", "source": "cam/a.h"},
               {"name": "B", "value": "2", "desc": "旧", "source": "cam/old.h"},
           ],
           "variables": [], "enums": [], "structures": [], "config_files": []}
    new = {"constants": [
               {"name": "A", "value": "1", "source": "cam/a.h:12"},
               {"name": "B", "value": "2"},          # 本次没定位到（如未勾选该文件）
           ],
           "variables": [], "enums": [], "structures": [], "config_files": []}
    merged = cs.merge_defs(old, new)
    assert merged["constants"][0]["source"] == "cam/a.h:12"
    assert merged["constants"][0]["desc"] == "用户写的"
    assert merged["constants"][1]["source"] == ""


def test_strip_private_removes_internal_fields():
    cd = {"constants": [{"name": "A", "value": "1", "source": "cam/a.h"}],
          "variables": [], "enums": [],
          "structures": [], "config_files": [{"location": "a.ini", "function": "",
                                              "_sample": "x"}]}
    out = cs.strip_private(cd)
    assert "_sample" not in out["config_files"][0]
    # source 是公开字段，不能被剥掉（否则第 15 章路径行没数据）
    assert out["constants"][0]["source"] == "cam/a.h"
    assert json.dumps(out)  # 可序列化
