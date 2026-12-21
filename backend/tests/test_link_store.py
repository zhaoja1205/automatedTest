"""P1 link_store：links.json 多对多关联 CRUD、校验、版本隔离、幂等。"""
from __future__ import annotations

import json
import os

import pytest

from app.core import creator_store, link_store


@pytest.fixture()
def pid():
    p = creator_store.create_project("关联测试", project_type="unified")
    return p["project_id"]


def _link(**kw):
    base = {
        "from_type": "swe6_case", "from_id": "FUNC_001", "case_version": "v1",
        "to_type": "swe1_req", "to_id": "PREDEV_001-R001",
        "relation": "tests", "source": "manual",
    }
    base.update(kw)
    return base


def test_add_and_list_links(pid):
    res = link_store.add_links(pid, [_link()])
    assert len(res["added"]) == 1
    assert res["added"][0]["id"].startswith("l_")
    links = link_store.list_links(pid)
    assert len(links) == 1
    assert links[0]["to_id"] == "PREDEV_001-R001"
    assert os.path.isfile(link_store.links_file(pid))


def test_many_to_many_and_filters(pid):
    link_store.add_links(pid, [
        _link(from_id="C1", to_type="swe1_req", to_id="R1"),
        _link(from_id="C1", to_type="swe3_detail", to_id="D1"),
        _link(from_id="C2", to_type="swe1_req", to_id="R1", relation="relates"),
    ])
    assert len(link_store.list_links(pid)) == 3
    assert len(link_store.list_links(pid, from_id="C1")) == 2
    assert [x["to_type"] for x in link_store.list_links(pid, to_id="R1")] == ["swe1_req", "swe1_req"]
    assert len(link_store.list_links(pid, from_id="C2", relation="relates")) == 1


def test_duplicate_link_skipped(pid):
    link_store.add_links(pid, [_link()])
    res = link_store.add_links(pid, [_link()])
    assert len(res["added"]) == 0
    assert len(res["skipped"]) == 1
    assert len(link_store.list_links(pid)) == 1


def test_case_version_isolation(pid):
    link_store.add_links(pid, [
        _link(case_version="v1"),
        _link(case_version="v2"),
    ])
    assert len(link_store.list_links(pid, case_version="v1")) == 1
    assert len(link_store.list_links(pid, case_version="v2")) == 1
    removed = link_store.delete_links_for_case(pid, "swe6_case", "FUNC_001", "v1")
    assert removed == 1
    assert len(link_store.list_links(pid, case_version="v1")) == 0
    assert len(link_store.list_links(pid, case_version="v2")) == 1


def test_validation_errors(pid):
    with pytest.raises(ValueError):
        link_store.add_links(pid, [_link(to_type="bogus")])
    with pytest.raises(ValueError):
        link_store.add_links(pid, [_link(case_version="")])  # 用例节点必须有版本
    with pytest.raises(ValueError):
        link_store.add_links(pid, [_link(from_id="X", to_id="X", from_type="swe1_req",
                                         to_type="swe1_req")])
    # 失败不写入
    assert link_store.list_links(pid) == []


def test_delete_link(pid):
    res = link_store.add_links(pid, [_link()])
    lid = res["added"][0]["id"]
    assert link_store.delete_link(pid, lid) is True
    assert link_store.list_links(pid) == []
    assert link_store.delete_link(pid, lid) is False


def test_links_file_format(pid):
    link_store.add_links(pid, [_link(source="auto")])
    with open(link_store.links_file(pid), encoding="utf-8") as f:
        data = json.load(f)
    assert set(data) == {"links"}
    assert data["links"][0]["source"] == "auto"
    assert data["links"][0]["created_at"]


def test_add_requires_existing_project():
    with pytest.raises(ValueError):
        link_store.add_links("nope", [_link()])
