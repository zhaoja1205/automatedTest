"""P0 存储原语：原子写 + 文件锁。"""
from __future__ import annotations

import json
import os
import threading
import time

import pytest

from app.core import json_store


def test_atomic_write_and_read(tmp_path):
    p = str(tmp_path / "a.json")
    json_store.atomic_write_json(p, {"x": 1, "中文": "值"})
    assert json_store.read_json(p) == {"x": 1, "中文": "值"}
    # 不残留临时文件
    assert os.listdir(tmp_path) == ["a.json"]


def test_read_json_missing_returns_default(tmp_path):
    assert json_store.read_json(str(tmp_path / "nope.json")) is None
    assert json_store.read_json(str(tmp_path / "nope.json"), default={}) == {}


def test_atomic_write_creates_parent_dir(tmp_path):
    p = str(tmp_path / "sub" / "dir" / "a.json")
    json_store.atomic_write_json(p, [1, 2, 3])
    assert json_store.read_json(p) == [1, 2, 3]


def test_atomic_write_failure_cleans_temp(tmp_path, monkeypatch):
    p = str(tmp_path / "a.json")
    json_store.atomic_write_json(p, {"ok": True})

    real_replace = os.replace

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(json_store.os, "replace", boom)
    with pytest.raises(OSError):
        json_store.atomic_write_json(p, {"ok": False})
    # 原文件不变，临时文件已清理
    assert json_store.read_json(p) == {"ok": True}
    assert os.listdir(tmp_path) == ["a.json"]
    monkeypatch.setattr(json_store.os, "replace", real_replace)


def test_concurrent_writes_never_produce_partial_json(tmp_path):
    p = str(tmp_path / "c.json")
    errors: list[Exception] = []

    def writer(i: int):
        try:
            for j in range(30):
                json_store.atomic_write_json(p, {"i": i, "j": j, "pad": "x" * 500})
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    data = json_store.read_json(p)
    assert isinstance(data, dict) and "i" in data
    leftovers = [n for n in os.listdir(tmp_path) if n != "c.json"]
    assert leftovers == []


def test_file_lock_is_exclusive(tmp_path):
    p = str(tmp_path / "x.json")
    result: dict = {}

    def contender():
        try:
            with json_store.file_lock(p, timeout=0.15):
                result["acquired"] = True
        except TimeoutError:
            result["timeout"] = True

    with json_store.file_lock(p, timeout=1.0):
        t = threading.Thread(target=contender)
        t.start()
        t.join()
    assert result.get("timeout") is True
    # 释放后可再次获取
    with json_store.file_lock(p, timeout=1.0):
        pass


def test_file_lock_reentrant_not_required_but_sequential_ok(tmp_path):
    p = str(tmp_path / "y.json")
    for _ in range(3):
        with json_store.file_lock(p, timeout=1.0):
            json_store.atomic_write_json(p, {"v": 1})
    assert json_store.read_json(p) == {"v": 1}


def test_lock_contention_eventually_acquires(tmp_path):
    p = str(tmp_path / "z.json")
    got = {}

    def holder():
        with json_store.file_lock(p, timeout=1.0):
            time.sleep(0.1)

    t = threading.Thread(target=holder)
    t.start()
    time.sleep(0.02)
    start = time.time()
    with json_store.file_lock(p, timeout=2.0):
        got["waited"] = time.time() - start
    t.join()
    assert got["waited"] >= 0.05
