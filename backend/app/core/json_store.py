"""P0 存储原语：JSON 原子写 + 基于 flock 的进程间/线程间文件锁。

用法（P1 接入 creator_store / link_store）：
    with file_lock(project_file):
        data = read_json(project_file, default={})
        ...
        atomic_write_json(project_file, data)
"""
from __future__ import annotations

import fcntl
import json
import os
import threading
import time
from contextlib import contextmanager
from typing import Any
from uuid import uuid4


def atomic_write_json(path: str, data: Any, *, indent: int = 2) -> None:
    """写同目录临时文件 → fsync → os.replace；失败清理临时文件。"""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.{uuid4().hex[:6]}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


def read_json(path: str, default: Any = None) -> Any:
    if not os.path.isfile(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


@contextmanager
def file_lock(path: str, timeout: float = 5.0, poll: float = 0.02):
    """对 <path>.lock 加排他 flock 锁；超时抛 TimeoutError。"""
    lock_path = f"{path}.lock"
    os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
    fh = open(lock_path, "a+")
    deadline = time.monotonic() + max(timeout, 0)
    acquired = False
    try:
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"获取文件锁超时: {lock_path}")
                time.sleep(poll)
        yield
    finally:
        if acquired:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()
