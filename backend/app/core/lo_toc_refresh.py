"""用 LibreOffice（UNO）重算 docx 里的目录，并清掉占位提示段。

为什么需要它
------------
Word 的目录是域（`TOC \\o "1-9" \\h \\u`），域里缓存着上次生成的条目。
docxtpl 只渲染正文、不碰域缓存，于是导出的文档里目录还是模板时代的旧条目，
和正文章节号对不上；靠 `w:updateFields` 让 Word 打开时重建，用户体验是
"下载后还得手动更新域"，直接否掉。

LibreOffice 能真正把目录算出来（含页码），但它**只能把目录导出成纯文本段落**
（不写 TOC 域、不写 HYPERLINK 缓存），所以流程是：

    导出 docx → LO 打开、refresh + 更新索引 → 存回 docx（目录已是最终文本）
              → 删掉 `_TOC_PLACEHOLDER` 占位段 → 重新打 updateFields 标记

其中 `soffice --convert-to` 不会更新域，必须走 UNO：起 socket 监听进程，
再用 pyuno 连进去操作文档对象。

依赖
----
`uno` 只在系统 Python（/usr/lib/python3/dist-packages）里，项目 venv 拿不到。
所以真正操作文档的脚本是用系统解释器单独跑的，模板引擎这边只管起进程、
传路径、收结果。环境里没有 soffice 时所有函数返回 None / False，调用方降级
到"Word 打开时刷新"的旧路径。
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

# 与 template_engine._TOC_PLACEHOLDER 必须一致；单独放一份避免循环 import
TOC_PLACEHOLDER = "（目录待更新：在 Word 中打开将自动刷新，或右键 → 更新域）"

# LO 内部脚本：连 UNO 端口 → 打开 → 刷新 → 更新所有目录 → 存回 docx
_UNO_SCRIPT = r'''
import sys, time
import uno
from com.sun.star.beans import PropertyValue


def _p(name, value):
    pv = PropertyValue()
    pv.Name = name
    pv.Value = value
    return pv


def _connect(port, deadline=60.0):
    """连上 soffice 的 UNO 端口。

    坑：soffice 起进程比开监听快，端口还没 listen 时 `resolver.resolve` 不会
    快速抛 ConnectionRefused，而是卡住（实测能挂几分钟）。所以先自己用
    socket 探端口是否 listen，探到了再 resolve。另外要确保 socket 模块名字
    没被别的同名对象覆盖。
    """
    import socket as _socket
    url = ("uno:socket,host=127.0.0.1,port=%d;urp;StarOffice.ComponentContext"
           % port)
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", local)
    start = time.time()
    while time.time() - start < deadline:
        s = _socket.socket()
        try:
            s.settimeout(1.0)
            s.connect(("127.0.0.1", port))
        except OSError:
            time.sleep(0.2)
            continue
        finally:
            s.close()
        try:
            return resolver.resolve(url)
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("连不上 soffice UNO 端口 %d" % port)


def main(src, dst, port):
    port = int(port)
    ctx = _connect(port)
    desktop = ctx.ServiceManager.createInstanceWithContext(
        "com.sun.star.frame.Desktop", ctx)
    doc = desktop.loadComponentFromURL(
        uno.systemPathToFileUrl(src), "_blank", 0, (_p("Hidden", True),))
    if doc is None:
        raise RuntimeError("LibreOffice 读不了 %s" % src)
    try:
        try:
            doc.refresh()
        except Exception:
            pass
        indexes = doc.getDocumentIndexes()
        for i in range(indexes.getCount()):
            indexes.getByIndex(i).update()
        try:
            doc.refresh()
        except Exception:
            pass
        doc.storeToURL(
            uno.systemPathToFileUrl(dst),
            (_p("FilterName", "MS Word 2007 XML"),))
    finally:
        try:
            doc.close(False)
        except Exception:
            pass


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
'''


def soffice_available() -> bool:
    """soffice 和 uno 都在 → 才走 LO 重算；否则调用方降级。"""
    if shutil.which("soffice") is None:
        return False
    try:
        import uno  # noqa: F401  (只有系统 Python 有)
        return True
    except Exception:
        pass
    # venv 里没有 uno：找系统 python 的 uno 模块
    return _system_python_with_uno() is not None


def _system_python_with_uno() -> str | None:
    for cand in ("/usr/bin/python3", shutil.which("python3")):
        if not cand:
            continue
        try:
            r = subprocess.run(
                [cand, "-c", "import uno"],
                capture_output=True, timeout=20,
            )
        except Exception:
            continue
        if r.returncode == 0:
            return cand
    return None


def _free_port() -> int:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def strip_toc_placeholder(docx_path: Path) -> int:
    """删掉含占位提示的整段 `<w:p>`，返回删掉的段数（幂等）。"""
    needle = TOC_PLACEHOLDER[:6]  # "（目录待更新"
    docx_path = Path(docx_path)
    with zipfile.ZipFile(docx_path) as z:
        items = [(i, z.read(i.filename)) for i in z.infolist()]

    pat = re.compile(
        r"<w:p>(?:(?!</w:p>).)*?" + re.escape(needle)
        + r"(?:(?!</w:p>).)*?</w:p>",
        re.S,
    )
    removed = 0
    out: list[tuple[zipfile.ZipInfo, bytes]] = []
    for info, data in items:
        if info.filename == "word/document.xml":
            text = data.decode("utf-8")
            text, n = pat.subn("", text)
            removed += n
            data = text.encode("utf-8")
        out.append((info, data))

    if removed:
        tmp = docx_path.with_suffix(".tmp.docx")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for info, data in out:
                z.writestr(info, data)
        os.replace(tmp, docx_path)
    return removed


def refresh_fields_via_libreoffice(docx_path: Path, *, timeout: float = 180.0) -> bool:
    """用 LO 重算整份 docx 的目录/域，就地覆盖 `docx_path`。

    返回 True 表示 LO 跑成功且文件被覆盖；False 表示环境不支持或失败
    （调用方照常交付原文件，Word 打开时会凭 updateFields 刷新）。
    """
    docx_path = Path(docx_path)
    if not docx_path.is_file():
        return False
    py = _system_python_with_uno()
    soffice = shutil.which("soffice")
    if py is None or soffice is None:
        logger.info("没有 soffice/uno，跳过目录重算（靠 Word 打开时刷新）")
        return False

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="lo_refresh_") as td:
        td_path = Path(td)
        home = td_path / "home"
        home.mkdir()
        script = td_path / "refresh_toc.py"
        script.write_text(_UNO_SCRIPT, encoding="utf-8")
        out_docx = td_path / "out.docx"

        env = dict(os.environ)
        env["HOME"] = str(home)            # 隔离 LO 用户配置，避免和已开的 LO 抢锁
        env["TMPDIR"] = str(td_path)
        proc = subprocess.Popen(
            [
                soffice, "--headless", "--norestore", "--nologo",
                "--invisible", "--nodefault", "--nolockcheck",
                f"-env:UserInstallation=file://{home}/profile",
                f"--accept=socket,host=127.0.0.1,port={port};urp;",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            r = subprocess.run(
                [py, "-I", str(script), str(docx_path.resolve()), str(out_docx), str(port)],
                env=env, capture_output=True, timeout=timeout,
            )
            if r.returncode != 0 or not out_docx.is_file():
                logger.warning(
                    "LibreOffice 重算目录失败: rc=%s stderr=%s",
                    r.returncode, (r.stderr or b"").decode("utf-8", "ignore")[-800:],
                )
                return False
        except subprocess.TimeoutExpired:
            logger.warning("LibreOffice 重算目录超时（%ss）", timeout)
            return False
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except Exception:
                proc.kill()

        os.replace(out_docx, docx_path)

    n = strip_toc_placeholder(docx_path)
    if n:
        logger.info("已删除目录占位段 %d 处", n)
    return True
