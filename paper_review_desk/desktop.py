"""与运行本网站的电脑打交道：打开浏览器、在文件管理器中显示文件夹、找到已在运行的网站。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
import webbrowser
from pathlib import Path

FOLDER = '论文审稿台'


def screen() -> bool:
    """这台电脑有没有桌面；通过 SSH 使用的服务器没有。"""
    return sys.platform in ('win32', 'darwin') or bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))


def browse(url: str) -> bool:
    """打开浏览器。没有桌面时不尝试，以免在终端里启动文字浏览器；在 VS Code 的终端里，它会转发并在使用者的电脑上打开。"""
    return (screen() or os.environ.get('TERM_PROGRAM') == 'vscode') and webbrowser.open(url)


def reveal(folder: Path) -> None:
    if not screen():
        raise ValueError('网站所在的电脑没有桌面，请按显示的路径查找')
    if not folder.is_dir():
        raise ValueError(f'文件夹不存在：{folder}')
    if sys.platform == 'win32':
        os.startfile(folder)
    else:
        subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', str(folder)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def running(library, port: int) -> bool:
    """这个端口上是不是正在运行同一稿件库的网站。"""
    try:
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with direct.open(f'http://127.0.0.1:{port}/api/workdir', timeout=3) as reply:
            return json.loads(reply.read(65536)).get('home') == str(library.papers)
    except (OSError, ValueError, AttributeError):
        return False


def settle(library) -> None:
    """第一次使用时，把文件放在主目录下看得见的“论文审稿台”文件夹；已有论文或已设置过的不变。

    不用“文档”文件夹：它可能被 OneDrive 或 iCloud 同步到网上，在 macOS 上还需要授权。
    """
    if 'workdir' in library.settings() or library.all():
        return
    try:
        library.set_workdir(str(Path.home() / FOLDER), create=True)
    except (OSError, ValueError) as error:
        print(f'没有建立默认文件夹：{error}', file=sys.stderr)
