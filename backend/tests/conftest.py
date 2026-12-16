"""全局测试隔离：所有 store 的 BASE_DIR 默认指向临时目录。

这些 store 的 BASE_DIR 是模块级常量，默认落在 ``runtime/`` 下的真实运行目录。
以前有测试漏写 ``monkeypatch.setattr(creator_store, "BASE_DIR", ...)``，
每跑一次测试就往 ``runtime/creator_projects/`` 里多写一对垃圾项目
（例如 aspice-x / aspice-y）。这里用 autouse fixture 兜底：
测试里再自己 patch 也没关系，后应用的覆盖前面的值。
"""
import pytest

from app.core import classdiag_store, creator_store, seqdiag_store

_STORES = (creator_store, seqdiag_store, classdiag_store)


@pytest.fixture(autouse=True)
def _isolate_store_base_dirs(tmp_path, monkeypatch):
    for module in _STORES:
        if hasattr(module, "BASE_DIR"):
            monkeypatch.setattr(module, "BASE_DIR", str(tmp_path / module.__name__.rsplit(".", 1)[-1]))
