"""判断本机连接来自哪个系统账户，让本人不用输入口令。

服务只监听 127.0.0.1，但同一台服务器上的其他账户也能连接。Linux 会列出每个连接所属的账户；
经 SSH 或编辑器转发的连接属于登录的账户，同样能认出来。
"""
from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

TABLES = Path('/proc/net/tcp'), Path('/proc/net/tcp6')


def _wsl() -> bool:
    return 'microsoft' in platform.release().lower()


def account(client: int, server: int) -> int | None:
    """从本机 client 端口连到 server 端口的账户编号；查不到时为 None。"""
    for table in TABLES:
        try:
            lines = table.read_text(encoding='ascii').splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            part = line.split()
            near, far = part[1].split(':'), part[2].split(':')
            # 只认本机回环地址之间的连接（IPv6 表中为 ::ffff:127.0.0.1）
            if int(near[1], 16) == client and int(far[1], 16) == server and all(
                    place in ('0100007F', '0000000000000000FFFF00000100007F') for place in (near[0], far[0])):
                return int(part[7])
    return None


def owner(client: int, server: int) -> bool:
    """连接是否来自运行本网站的人。个人电脑（Windows、macOS、WSL）不区分账户。"""
    if not sys.platform.startswith('linux') or _wsl():
        return True
    return account(client, server) == os.getuid()
