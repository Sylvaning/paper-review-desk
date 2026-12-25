"""论文所依据的项目：改稿时供 AI 只读查看代码、配置和结果。

AI 不能直接访问磁盘，只能提出“列目录、搜索、读文件”，由本程序在选定的文件夹内执行。
隐藏文件、密钥类文件和作者指定的内容一律不提供；作者要求隐去的词（例如患者姓名）在发出前替换。
"""
from __future__ import annotations

import fnmatch
import os
import re
import time
from pathlib import Path, PurePosixPath

from . import wordedit

SKIP = {'node_modules', '__pycache__', 'venv', 'env', 'site-packages', 'dist', 'build', 'wandb', 'mlruns'}
SECRET = ('*.pem', '*.key', '*.p12', '*.pfx', '*.kdbx', 'id_rsa*', 'id_ed25519*', '*password*', '*passwd*', '*credential*', '*secret*', 'token', 'token.*', '*_token.*',
          '*apikey*', '*api_key*', 'services.json')
BINARY = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.tif', '.tiff', '.pdf', '.zip', '.gz', '.tar', '.7z', '.rar', '.npy', '.npz', '.pt', '.pth', '.ckpt',
          '.h5', '.hdf5', '.pkl', '.vtk', '.vtu', '.vtp', '.stl', '.cas', '.dat.h5', '.mat', '.mp4', '.avi', '.so', '.dll', '.exe', '.bin', '.onnx', '.parquet',
          '.xlsx', '.xls', '.pptx', '.doc', '.safetensors', '.whl', '.pyc'}
BIG = 3_000_000  # 搜索和读取的单个文件上限
ROWS, WIDE = 400, 1500  # 一次读取的行数，单行的字符数
BUDGET = 8.0  # 一次搜索最多用的秒数


def _pattern(query: str) -> re.Pattern:
    """逐行匹配用的表达式。重复一个分组，或多处不限长度的重复，可能长时间卡住，按普通文字处理。"""
    query = re.sub(r'^(\.[*+])+|(\.[*+])+$', '', query) or query
    if not re.search(r'\)[+*{]', query) and len(re.findall(r'(?<!\\)[+*]|\{\d*,', query)) <= 2:
        try:
            return re.compile(query, re.I)
        except re.error:
            pass
    return re.compile(re.escape(query), re.I)


def _split(text: str) -> list[str]:
    return [item.strip() for item in re.split(r'[\n,，、;；]', text) if item.strip()]


class Project:
    def __init__(self, root: str | Path, exclude: str = '', private: Path | None = None, hide: str = ''):
        self.root = Path(root).resolve()
        self.exclude = [item.strip('/').removeprefix('./') for item in _split(exclude) if item.strip('/')]
        words = sorted(_split(hide), key=len, reverse=True)
        self.hidden = re.compile('|'.join(map(re.escape, words)), re.I) if words else None
        self.private = private.resolve() if private else None  # 稿件库中有口令和密钥，即使在项目内也不提供
        self.seen: list[str] = []

    def allowed(self, relative: PurePosixPath) -> bool:
        if self.hidden and self.hidden.search(str(relative)):
            return False  # 文件名本身就含要隐去的词
        for number, name in enumerate(relative.parts):
            low = name.lower()
            if name.startswith('.') or low in SKIP or any(fnmatch.fnmatchcase(low, pattern) for pattern in SECRET):
                return False
            whole = '/'.join(relative.parts[:number + 1])
            if any(fnmatch.fnmatchcase(name, pattern) or fnmatch.fnmatchcase(whole, pattern) for pattern in self.exclude):
                return False
        path = self.root / relative
        return not (self.private and (path == self.private or self.private in path.parents))

    def locate(self, raw: str) -> Path:
        """把 AI 给出的路径换成实际位置；越出项目、经链接指向外面或不提供的，一律当作不存在。"""
        path = (self.root / str(raw or '').strip().lstrip('/')).resolve()
        if path != self.root and self.root not in path.parents or not self.allowed(self.name(path)):
            raise ValueError('没有这个文件，或不提供查看')
        return path

    def name(self, path: Path) -> PurePosixPath:
        return PurePosixPath(path.relative_to(self.root).as_posix())

    def files(self, start: Path, until: float):
        """逐个给出可以查看的文件；到时间就停。"""
        for folder, folders, names in os.walk(start):
            here = Path(folder)
            folders[:] = sorted(name for name in folders if not (here / name).is_symlink() and self.allowed(self.name(here / name)))
            for name in sorted(names):
                path = here / name
                if not path.is_symlink() and self.allowed(self.name(path)):
                    yield path
            if time.monotonic() > until:
                return

    def text(self, path: Path) -> str | None:
        """文本文件或 Word 的内容；其他格式为 None。"""
        try:
            if path.suffix.lower() in BINARY or not path.is_file() or path.stat().st_size > BIG:
                return None
            data = path.read_bytes()
            if path.suffix.lower() == '.docx':
                return '\n'.join(''.join(text for _, text in row) for row in wordedit.document(data)[0])
        except Exception:  # 损坏的文件不影响其他文件
            return None
        if b'\0' in data[:8000]:
            return None
        for code in ('utf-8', 'gb18030'):
            try:
                return data.decode(code)
            except UnicodeDecodeError:
                continue
        return data.decode('latin-1')

    def list(self, raw: str = '', limit: int = 200) -> str:
        path = self.locate(raw)
        if not path.is_dir():
            raise ValueError('这不是文件夹')
        rows = []
        for item in sorted(path.iterdir(), key=lambda item: (item.is_file(), item.name.lower())):
            if self.allowed(self.name(item)) and not item.is_symlink():
                rows.append(item.name + '/' if item.is_dir() else f'{item.name}（{max(1, item.stat().st_size // 1024)} KB）')
        return '\n'.join([*rows[:limit], *([f'……另有 {len(rows) - limit} 项'] if len(rows) > limit else [])]) or '（空）'

    def search(self, query: str, raw: str = '') -> str:
        path, query = self.locate(raw), str(query or '').strip()[:200]
        if not query:
            raise ValueError('没有给出要查找的内容')
        pattern = _pattern(query)
        plain = re.compile(re.escape(query), re.I)  # 很长的行，后面部分只按普通文字找
        until, hits, names = time.monotonic() + BUDGET, [], []
        for item in [path] if path.is_file() else self.files(path, until):
            name = str(self.name(item))
            if pattern.search(name):
                names.append(name)
            found = 0
            for number, line in enumerate((self.text(item) or '').splitlines(), 1):
                if number % 50 == 0 and time.monotonic() > until:
                    break
                match, shift = pattern.search(line[:600]), 0
                if not match and len(line) > 600:
                    match, shift = plain.search(line[500:20000]), 500
                if match:
                    begin = max(0, match.start() + shift - 100)
                    hits.append(f'{name}:{number}: {line[begin:begin + 260].strip()}')
                    found += 1
                    if found == 6:
                        break
            if len(hits) >= 80 or time.monotonic() > until:
                break
        rows = ([f'文件名匹配：{"，".join(names[:30])}'] if names else []) + hits
        if len(hits) >= 80:
            rows.append('……结果太多，只列出一部分，请缩小范围')
        elif time.monotonic() > until:
            rows.append('……项目较大，没有搜完，请用 path 指定文件夹')
        return '\n'.join(rows) or '没有找到'

    def read(self, raw: str, start: int = 1) -> str:
        path = self.locate(raw)
        content = self.text(path)
        if content is None:
            raise ValueError('不能读取：不是文本或 Word 文件，或文件太大。可用 search 查找其中的文字' if path.is_file() else '没有这个文件')
        lines, start = content.splitlines(), max(1, start)
        name = str(self.name(path))
        if name not in self.seen:
            self.seen.append(name)
        chosen, size = [], 0
        for line in lines[start - 1:start - 1 + ROWS]:
            chosen.append(line if len(line) <= WIDE else line[:WIDE] + '……（本行过长，已截断）')
            size += len(chosen[-1])
            if size > 24000:
                break
        end = start - 1 + len(chosen)
        return f'（第 {start}–{end} 行，共 {len(lines)} 行）\n' + '\n'.join(chosen)

    def answer(self, request: dict) -> str:
        """执行 AI 的一项查看请求，返回带标题的结果。"""
        action, path, query = request.get('action'), str(request.get('path') or ''), str(request.get('query') or '')
        try:
            if action == 'list':
                title, result = f'list {path or "."}', self.list(path)
            elif action == 'search':
                title, result = f'search {query} {path}'.rstrip(), self.search(query, path)
            elif action == 'read':
                start = request.get('start')
                title, result = f'read {path}', self.read(path, start if isinstance(start, int) else 1)
            else:
                title, result = str(action), '只支持 list、search 和 read'
        except (ValueError, OSError) as error:
            title, result = f'{action} {path or query}', str(error) if isinstance(error, ValueError) else '读取失败'
        return self.mask(f'## {title}\n{result}')

    def mask(self, text: str) -> str:
        return self.hidden.sub('〔已隐去〕', text) if self.hidden else text

    def overview(self) -> str:
        """两层目录和说明文件的开头，让 AI 知道从哪里看起。"""
        rows = []
        for item in sorted(self.root.iterdir(), key=lambda item: (item.is_file(), item.name.lower())):
            if item.is_symlink() or not self.allowed(self.name(item)):
                continue
            if item.is_dir():
                try:
                    inside = [child.name + ('/' if child.is_dir() else '') for child in sorted(item.iterdir()) if self.allowed(self.name(child))]
                except OSError:
                    inside = []
                rows.append(f'{item.name}/  {"，".join(inside[:14])}{"……" if len(inside) > 14 else ""}')
            else:
                rows.append(item.name)
        guide = next((path for name in ('README.md', 'README.txt', 'readme.md', 'README') if (path := self.root / name).is_file() and self.allowed(PurePosixPath(name))), None)
        text = '\n'.join(rows[:80])
        return self.mask(text + (f'\n\n{guide.name} 的开头：\n{(self.text(guide) or "")[:4000]}' if guide else ''))

    def count(self, seconds: float = 3.0) -> tuple[int, bool]:
        """可以查看的文件数；第二项表示是否数完。"""
        until = time.monotonic() + seconds
        number = sum(1 for path in self.files(self.root, until) if path.suffix.lower() not in BINARY)
        return number, time.monotonic() <= until
