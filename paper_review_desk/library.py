"""稿件库：一篇论文包含一份正文和任意多份补充文件，每份文件有自己的版本序列。

目录结构（默认 ~/.paper-review-desk）：
    token                         访问口令
    papers/<论文>/paper.json       名称与文件清单
    papers/<论文>/documents/<文件>/<名称>_v0001.docx …
    papers/<论文>/documents/<文件>/<名称>_v0001.md   用 Markdown 写作时的源文件，同名 Word 由它生成
    papers/<论文>/documents/<文件>/media/           Markdown 引用的图片
    papers/<论文>/documents/<文件>/outputs/revision_ledger.jsonl   修订与处理记录
    papers/<论文>/inbox/<文件>.json                                批注
    settings.json                 工作路径、上次打开的文件
已有目录可以“链接”进来：paper.json 中写绝对路径，文件留在原处。

设置工作路径后，新增的文件改存到那里，目录用论文和文件的名称，便于直接在资源管理器中查找：
    <工作路径>/<论文>/<文件>/<名称>_v0001.docx …
    <工作路径>/<论文>/批注/<文件>.json
    <工作路径>/<论文>/导出/        带批注的 Word、离线网页和备份
    <工作路径>/<论文>/待处理批注.md  交给 AI 的改稿说明，随批注自动更新（见 brief.py）
"""
from __future__ import annotations

import datetime as dt
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import zipfile
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from . import markdown, wordedit
from .ooxml import validate
from .wordstyle import headline

VERSION = re.compile(r'(?P<stem>.+)_v(?P<number>\d{4})\.docx')
IDENTIFIER = re.compile(r'[a-z0-9][a-z0-9-]{0,40}')
RESOLUTIONS = {'applied', 'partial', 'rejected', 'needs_confirm'}
SETTLED = {'applied', 'rejected'}
MEDIA = re.compile(r'media/img-[0-9a-f]{16}\.(?:png|jpeg|gif|webp)')
STARTERS = Path(__file__).resolve().parent / 'starters'


class NotFound(KeyError):
    pass


def trouble(error: OSError) -> str:
    """常见读写错误的中文说明。"""
    return {errno.EACCES: '没有写入权限', errno.EPERM: '没有写入权限', errno.EROFS: '该位置只读', errno.ENOSPC: '磁盘空间不足', errno.EDQUOT: '磁盘配额已用完',
            errno.ENOENT: '文件或文件夹不存在', errno.ENAMETOOLONG: '名称过长'}.get(error.errno, error.strerror or str(error))


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix='.tmp-')
    try:
        with os.fdopen(handle, 'wb') as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def create_new(path: Path, data: bytes) -> None:
    """写入一个此前不存在的文件；已存在时报错，绝不覆盖旧版本。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'xb') as file:
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            path.unlink(missing_ok=True)
            raise


def clean_name(text, fallback: str, limit: int = 80) -> str:
    text = re.sub(r'[\x00-\x1f\x7f]+', ' ', str(text or '')).strip()
    return text[:limit].strip() or fallback


def plain_name(filename: str) -> str:
    return re.sub(r'\.(?:docx|md|markdown)$', '', filename, flags=re.I)


# 看不出是哪篇论文的文件名，例如“正文”“论文终稿”“paper final”
VAGUE = re.compile(r'(?:我的|新|毕业|小|大|正文|论文|文章|主|初|终|定|最|修改|返修|稿|件|版|'
                   r'main|manuscript|paper|draft|article|text|final|revised|new|v|\d|[\s_\-().（）])+', re.I)


def folder_name(text: str, fallback: str) -> str:
    """由名称得到各系统都能用的目录名。"""
    return re.sub(r'[\\/:*?"<>|\s]+', ' ', clean_name(text, '')).strip(' .')[:60].strip(' .') or fallback


def unused(folder: Path, name: str, suffix: str = '', also=lambda name: False) -> Path:
    """folder 中尚未使用的名称；已被占用时加“ (2)”等编号。"""
    for number in range(1, 10000):
        label = name if number == 1 else f'{name} ({number})'
        if not (folder / (label + suffix)).exists() and not also(label):
            return folder / (label + suffix)
    raise ValueError(f'同名文件过多：{name}')


def is_markdown(filename: str) -> bool:
    return bool(re.search(r'\.(?:md|markdown)$', filename, re.I))


def stem_of(text: str) -> str:
    """由文件名或标题得到安全的版本文件主名。"""
    stem = plain_name(text)
    stem = re.sub(r'[_\-\s]*(?:v|V|第)\d+(?:版)?$', '', stem)
    return re.sub(r'[^\w\-]+', '_', stem).strip('_-')[:60] or 'manuscript'


@lru_cache(maxsize=2048)
def file_hash(path: Path, stamp: int) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Document:
    def __init__(self, paper: 'Paper', record: dict):
        self.paper = paper
        self.record = record
        self.id = record['id']
        self.name = record['name']
        self.kind = record['kind']
        self.root = paper.locate(record['root'])
        self.inbox = paper.locate(record['inbox'])
        # outside：文件不在稿件库目录中，移除时留在原处；其中 linked 是登记的已有目录
        self.outside = Path(record['root']).is_absolute()
        self.linked = self.outside and not record.get('managed')

    @property
    def lock(self):
        return self.paper.library.lock

    def versions(self) -> list[Path]:
        """按版本号排列；目录中有多个主名时只取登记的那一个。"""
        found = self.listed()
        return self.listed() if self.build(found) else found

    def listed(self) -> list[Path]:
        found = []
        for path in self.root.glob('*_v[0-9][0-9][0-9][0-9].docx'):
            match = VERSION.fullmatch(path.name)
            if match and match['stem'] == self.record['stem'] and not path.is_symlink():
                found.append(path)
        return sorted(found)

    def build(self, found: list[Path]) -> bool:
        """外部程序写入更高编号的 .md 后，补上对应的 Word。刚写入的文件稍等片刻，以免读到一半。"""
        last = found[-1].stem if found else ''
        waiting = [path for path in self.root.glob('*_v[0-9][0-9][0-9][0-9].md')
                   if path.stem > last and path.stem[:-6] == self.record['stem'] and not path.is_symlink()]
        made = False
        for path in sorted(waiting):
            with self.lock:
                target = path.with_suffix('.docx')
                try:
                    if target.exists() or time.time() - path.stat().st_mtime < 1.5:
                        continue
                    data = markdown.to_docx(markdown.decode(path.read_bytes()), self.picture)
                    validate(data)
                    create_new(target, data)
                    made = True
                except (OSError, ValueError):
                    break
        return made

    def picture(self, src: str) -> bytes | None:
        """media 目录中的图片；不读取其他位置。"""
        path = self.root / src
        if not re.fullmatch(r'(?:\./)?media/[^/\\]+', src) or path.is_symlink() or not path.is_file():
            return None
        return path.read_bytes()

    def keep_picture(self, data: bytes) -> str:
        if not markdown.usable(data):
            raise ValueError('图片须为 PNG、JPEG、GIF 或 WebP')
        name = f'media/img-{hashlib.sha256(data).hexdigest()[:16]}.{markdown.measure(data)[0]}'
        if not (self.root / name).is_file():
            write_atomic(self.root / name, data)
        return name

    def source(self, version: Path) -> Path | None:
        """该版本的 Markdown 源文件；由 Word 导入的版本没有。"""
        path = version.with_suffix('.md')
        return path if path.is_file() and not path.is_symlink() else None

    def add_markdown(self, text: str, base: str | None = None) -> Path:
        """存为下一版：写入 .md，并生成同名 Word。"""
        data = markdown.to_docx(text, self.picture)
        validate(data)
        return self.add(data, base, text.encode())

    @property
    def draft_path(self) -> Path:
        return self.inbox.with_name(self.inbox.stem + '.writing.json')

    def draft(self) -> dict | None:
        try:
            found = json.loads(self.draft_path.read_text(encoding='utf-8'))
            return found if isinstance(found.get('text'), str) else None
        except (OSError, ValueError, AttributeError):
            return None

    def keep_draft(self, text: str | None, base: str = '', was: str = '') -> str:
        """保存写作草稿，返回其标识；was 与现有草稿不符时拒绝，避免两个窗口互相覆盖。"""
        with self.lock:
            now = self.draft()
            if now and was != now['id']:
                raise ValueError('草稿已在另一个窗口中修改，请刷新')
            if text is None:
                self.draft_path.unlink(missing_ok=True)
                return ''
            identifier = secrets.token_hex(6)
            write_atomic(self.draft_path, json.dumps(dict(id=identifier, base=base, text=text, saved=time.time()), ensure_ascii=False).encode())
            return identifier

    def known(self) -> dict[str, str]:
        """已有内容的 SHA-256 -> 版本，用于导入文件夹时跳过已导入的文件。"""
        found = dict(self.record.get('imported', {}))
        for path in self.versions():
            found.setdefault(file_hash(path, path.stat().st_mtime_ns), path.stem[-5:])
        return found

    def remember(self, digest: str, version: Path) -> None:
        with self.lock:
            self.record.setdefault('imported', {})[digest] = version.stem[-5:]
            self.paper.save()

    def add(self, data: bytes, base: str | None = None, source: bytes | None = None) -> Path:
        """存为下一版。base 给出时要求它仍是最新版。"""
        with self.lock:
            history = self.versions()
            if base is not None and (not history or history[-1].name != base):
                raise ValueError('已有更新版本，请复制修改后刷新')
            previous = self.source(history[-1]) if history else None
            if history and history[-1].read_bytes() == data and (source is None or previous and previous.read_bytes() == source):
                raise ValueError(f'内容与当前的 {history[-1].stem[-5:]} 完全相同，没有新建版本')
            number = int(history[-1].stem[-4:]) + 1 if history else 1
            if number > 9999:
                raise ValueError('版本号已用完')
            target = self.root / f'{self.record["stem"]}_v{number:04d}.docx'
            if source is None:
                create_new(target, data)
                return target
            create_new(target.with_suffix('.md'), source)
            try:
                create_new(target, data)
            except BaseException:
                target.with_suffix('.md').unlink(missing_ok=True)
                raise
            return target

    def edit(self, base: str, edits: dict) -> Path:
        if not edits:
            raise ValueError('没有修改内容')
        history = self.versions()
        if not history or history[-1].name != base:
            raise ValueError('已有更新版本，请复制修改后刷新')
        _, data = wordedit.document(history[-1].read_bytes(), edits)
        return self.add(data, base)

    # 批注与处理记录

    def comments(self) -> list[dict]:
        try:
            found = json.loads(self.inbox.read_text(encoding='utf-8')).get('comments')
        except (OSError, ValueError, AttributeError):
            return []
        return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []

    def results(self) -> dict:
        from .engine import history_extractor
        return history_extractor.load_revision_ledger(self.root)['comment_results']

    def pending(self) -> list[dict]:
        results = self.results()
        return [item for item in self.comments()
                if results.get(item.get('comment_id'), {}).get('resolution') not in SETTLED]

    @property
    def ledger(self) -> Path:
        """处理记录；沿用旧位置已有的文件。"""
        path = self.root / 'outputs' / 'revision_ledger.jsonl'
        old = self.root / 'revision_ledger.jsonl'
        return old if not path.is_file() and old.is_file() else path

    def record_event(self, event: dict) -> None:
        """在处理记录末尾追加一行，不改写旧行。"""
        path = self.ledger
        event = {'event_id': f'evt-{secrets.token_hex(6)}', 'date': dt.date.today().isoformat(), 'actor': 'author', **event}
        with self.lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, 'a+b') as file:
                size = file.seek(0, os.SEEK_END)
                if size:
                    file.seek(size - 1)
                    if file.read(1) != b'\n':
                        file.write(b'\n')
                file.write(json.dumps(event, ensure_ascii=False).encode() + b'\n')

    def resolve(self, comment: str, resolution: str, why: str = '') -> None:
        """人工标记批注的处理结果；'open' 表示重新打开。"""
        if not any(item.get('comment_id') == comment for item in self.comments()):
            raise NotFound(comment)
        if resolution == 'open':
            for _ in range(100):
                result = self.results().get(comment)
                if not result:
                    return
                self.record_event({'event_type': 'supersede', 'ref_event_id': result['event_id'], 'why': '作者重新打开批注'})
            return
        if resolution not in RESOLUTIONS:
            raise ValueError('未知的处理结果')
        history = self.versions()
        self.record_event({'event_type': 'comment_result', 'comment_id': comment, 'resolution': resolution,
                           'to_version': history[-1].stem[-5:] if history else '',
                           'why': clean_name(why, '作者手动标记', 500)})


class Paper:
    def __init__(self, library: 'Library', identifier: str):
        self.library = library
        self.id = identifier
        self.home = library.papers / identifier
        try:
            self.record = json.loads((self.home / 'paper.json').read_text(encoding='utf-8'))
            self.title = self.record['title']
            self.documents = [Document(self, item) for item in self.record['documents']]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise NotFound(identifier) from error

    def locate(self, raw: str) -> Path:
        path = Path(raw)
        if path.is_absolute():
            return path
        path = (self.home / path).resolve()
        if self.home.resolve() not in path.parents:
            raise ValueError('paper.json 中的路径越界')
        return path

    def save(self) -> None:
        write_atomic(self.home / 'paper.json', json.dumps(self.record, ensure_ascii=False, indent=2).encode())

    def document(self, identifier: str) -> Document:
        for item in self.documents:
            if item.id == identifier:
                return item
        raise NotFound(identifier)

    @property
    def main(self) -> Document:
        return next(item for item in self.documents if item.kind == 'main')

    @property
    def supplements(self) -> list[Document]:
        return [item for item in self.documents if item.kind != 'main']

    @property
    def folder(self) -> Path | None:
        """这篇论文在工作路径中的目录；还没有时为 None。"""
        return Path(self.record['folder']) if self.record.get('folder') else None

    def place(self) -> Path:
        """给人看的位置：工作路径中的论文目录、链接的原目录，或稿件库中的目录。"""
        if self.folder and self.folder.is_dir():
            return self.folder
        return self.main.root if self.documents and self.main.outside else self.home

    def project(self):
        """论文所依据的项目，供 AI 改稿时只读查看；没有关联时为 None。"""
        from .project import Project
        found = self.record.get('project') or {}
        if not found.get('path'):
            return None
        if not Path(found['path']).is_dir():
            raise ValueError(f'找不到关联的项目文件夹：{found["path"]}。请重新选择，或取消关联')
        return Project(found['path'], found.get('exclude', ''), self.library.home, found.get('hide', ''))

    def set_project(self, path: str, exclude: str = '', hide: str = '') -> None:
        with self.library.lock:
            if not path:
                self.record.pop('project', None)
            else:
                folder = Path(path).expanduser()
                if not folder.is_absolute() or not folder.is_dir():
                    raise ValueError('项目文件夹不存在')
                folder = folder.resolve()
                if folder in (Path(folder.anchor), Path.home()):
                    raise ValueError('范围太大，请选择项目自己的文件夹')
                self.record['project'] = dict(path=str(folder), exclude=exclude.strip()[:4000], hide=hide.strip()[:4000])
            self.save()

    def make_folder(self) -> Path | None:
        """取得工作路径中的论文目录，需要时新建；没有设置工作路径时返回 None。"""
        with self.library.lock:
            workdir = self.library.ready()
            if not workdir:
                return None
            if self.folder and self.folder.is_dir() and workdir in self.folder.parents:
                return self.folder
            target = unused(workdir, folder_name(self.title, '未命名论文'))
            target.mkdir()
            self.record['folder'] = str(target)
            self.save()
            return target

    def export(self, filename: str, data: bytes) -> Path:
        """把导出的文件存到工作路径；不覆盖已有文件，内容相同时沿用。"""
        with self.library.lock:
            folder = self.make_folder()
            if not folder:
                raise ValueError('还没有设置工作路径')
            stem, dot, suffix = filename.rpartition('.')
            same = folder / '导出' / f'{folder_name(stem, "导出")}{dot}{suffix}'
            if same.is_file() and same.read_bytes() == data:
                return same
            target = unused(folder / '导出', folder_name(stem, '导出'), dot + suffix)
            create_new(target, data)
            return target

    def new_document(self, kind: str, name: str, filename: str, root: Path | None = None, inbox: Path | None = None,
                     stem: str | None = None) -> Document:
        with self.library.lock:
            if kind == 'main' and any(item.kind == 'main' for item in self.documents):
                raise ValueError('这篇论文已有正文；请把文件导入为新版本或补充文件')
            taken = {item.id for item in self.documents} | {path.name for path in (self.home / 'documents').glob('*')}
            identifier = 'main' if kind == 'main' else next(
                f'supp-{number}' for number in range(1, 10000) if f'supp-{number}' not in taken)
            count = len(self.supplements) + 1
            name = clean_name(name, '正文' if kind == 'main' else f'补充文件 {count}', 40)
            managed = {}
            if not root and (folder := self.make_folder()):
                notes = folder / '批注'
                root = unused(folder, folder_name(name, f'补充文件 {count}'),
                              also=lambda label: label in ('批注', '导出') or (notes / f'{label}.json').exists())
                root.mkdir()
                inbox, managed = notes / f'{root.name}.json', dict(managed=True)
            record = dict(id=identifier, kind=kind, name=name, **managed,
                          stem=stem or stem_of(filename), root=str(root) if root else f'documents/{identifier}',
                          inbox=str(inbox) if inbox else f'inbox/{identifier}.json')
            self.record['documents'].append(record)
            self.save()
            item = Document(self, record)
            self.documents.append(item)
            return item

    def rename(self, title: str) -> None:
        with self.library.lock:
            self.record['title'] = self.title = clean_name(title, self.title)
            self.save()

    def rename_document(self, identifier: str, name: str) -> None:
        with self.library.lock:
            item = self.document(identifier)
            item.record['name'] = item.name = clean_name(name, item.name, 40)
            self.save()

    def move_document(self, identifier: str, step: int) -> None:
        """补充文件前移或后移一位；正文始终在最前。"""
        with self.library.lock:
            items = [item.record for item in self.supplements]
            place = next((index for index, item in enumerate(items) if item['id'] == identifier), None)
            if place is None:
                raise NotFound(identifier)
            other = min(max(place + step, 0), len(items) - 1)
            items[place], items[other] = items[other], items[place]
            self.record['documents'] = [self.main.record, *items]
            self.save()

    def remove_document(self, identifier: str) -> None:
        """移出清单。库内文件移到 .trash；工作路径和链接目录中的文件原样保留。"""
        with self.library.lock:
            item = self.document(identifier)
            if item.kind == 'main':
                raise ValueError('正文不能单独移除；可移除整篇论文')
            if not item.outside:
                bin = self.library.trash(f'{self.id}-{identifier}')
                for path in (item.root, item.inbox, item.draft_path):
                    if path.exists():
                        shutil.move(str(path), str(bin / path.name))
            self.record['documents'] = [record for record in self.record['documents'] if record['id'] != identifier]
            self.save()

    def summary(self) -> dict:
        documents = []
        for item in self.documents:
            history = item.versions()
            documents.append(dict(id=item.id, kind=item.kind, name=item.name, outside=item.outside, stem=item.record['stem'],
                                  markdown=bool(history and item.source(history[-1])), draft=bool(item.draft()),
                                  versions=len(history), version=history[-1].stem[-5:] if history else '',
                                  updated=history[-1].stat().st_mtime if history else 0, pending=len(item.pending())))
        return dict(id=self.id, title=self.title, created=self.record.get('created', ''), documents=documents,
                    updated=max((item['updated'] for item in documents), default=0))

    def backup(self) -> bytes:
        """整篇打包：全部版本、批注和处理记录；链接的目录也复制进去，解压后可独立使用。"""
        output = BytesIO()
        record = json.loads(json.dumps(self.record))
        record.pop('folder', None)
        record.pop('project', None)
        with self.library.lock, zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
            for item, copy in zip(self.documents, record['documents']):
                copy['root'], copy['inbox'] = f'documents/{item.id}', f'inbox/{item.id}.json'
                copy.pop('managed', None)
                for path in item.versions():
                    archive.write(path, f'{self.id}/{copy["root"]}/{path.name}', zipfile.ZIP_STORED)
                    if item.source(path):
                        archive.write(item.source(path), f'{self.id}/{copy["root"]}/{path.stem}.md')
                for path in sorted((item.root / 'media').glob('*')):
                    if MEDIA.fullmatch(f'media/{path.name}') and not path.is_symlink():
                        archive.write(path, f'{self.id}/{copy["root"]}/media/{path.name}', zipfile.ZIP_STORED)
                if item.draft_path.is_file():
                    archive.write(item.draft_path, f'{self.id}/inbox/{item.id}.writing.json')
                for place in ('outputs/revision_ledger.jsonl', 'revision_ledger.jsonl'):
                    if (item.root / place).is_file():
                        archive.write(item.root / place, f'{self.id}/{copy["root"]}/{place}')
                if item.inbox.is_file():
                    archive.write(item.inbox, f'{self.id}/{copy["inbox"]}')
            archive.writestr(f'{self.id}/paper.json', json.dumps(record, ensure_ascii=False, indent=2))
        return output.getvalue()


class Library:
    def __init__(self, home: Path):
        self.home = home.expanduser().resolve()
        self.papers = self.home / 'papers'
        self.papers.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()

    def token(self) -> str:
        path = self.home / 'token'
        with self.lock:
            if not path.is_file() or not path.read_text().strip():
                write_atomic(path, secrets.token_urlsafe(24).encode())
            os.chmod(path, 0o600)
            return path.read_text().strip()

    @property
    def workdir(self) -> Path | None:
        """工作路径：设置后新增的文件存到这里。"""
        raw = self.setting('workdir')
        return Path(raw) if raw else None

    def settings(self) -> dict:
        try:
            found = json.loads((self.home / 'settings.json').read_text(encoding='utf-8'))
            return found if isinstance(found, dict) else {}
        except (OSError, ValueError):
            return {}

    def setting(self, name: str) -> str:
        value = self.settings().get(name)
        return value if isinstance(value, str) else ''

    def remember(self, **values: str) -> None:
        """保存设置：workdir 工作路径，port 上次使用的端口，open 默认打开什么，last 上次打开的文件，ai 上次使用的 AI 工具。"""
        with self.lock:
            now = self.settings()
            if any(now.get(name) != value for name, value in values.items()):
                write_atomic(self.home / 'settings.json', json.dumps({**now, **values}, ensure_ascii=False).encode())

    def entrance(self) -> str:
        """打开网站时进入的页面，审阅页总是显示最新一版。

        按设置进入论文清单或指定的文件；没有设置或那份文件已移除时，进入上次打开的文件，
        否则为最近更新的论文。没有论文时为空。
        """
        chosen = self.setting('open')
        if chosen == 'list':
            return '/papers'
        for place in (chosen, self.setting('last')):
            paper, _, document = place.partition('/')
            try:
                if self.paper(paper).document(document).versions():
                    return f'/p/{paper}/{document}/'
            except (NotFound, ValueError):
                pass
        found = [item.summary() for item in self.all() if item.documents]
        latest = max((item for item in found if item['updated']), key=lambda item: item['updated'], default=None)
        return f'/p/{latest["id"]}/main/' if latest else ''

    def set_entrance(self, value) -> str:
        """设置打开网站时进入哪里：空为上次打开的文件，list 为论文清单，<论文>/<文件> 为指定的一份。"""
        if not isinstance(value, str):
            raise ValueError('请求内容无效')
        if value not in ('', 'list'):
            paper, _, document = value.partition('/')
            self.paper(paper).document(document)
        self.remember(open=value)
        return value

    def ready(self) -> Path | None:
        """工作路径；已设置但找不到时报错，不悄悄另建（可能是磁盘没有挂载）。"""
        found = self.workdir
        if found and not found.is_dir():
            raise ValueError(f'工作路径不存在：{found}。请在首页重新设置')
        return found

    def set_workdir(self, raw: str, create: bool = False) -> Path | None:
        """设置工作路径；空文字表示恢复为稿件库目录。已有文件不移动。"""
        raw = str(raw or '').strip()
        target = None
        if raw:
            target = Path(os.path.expanduser(raw))
            if not target.is_absolute():
                raise ValueError('请填写完整路径，例如 /home/me/论文')
            target = target.resolve()
            if target == self.home or self.home in target.parents:
                raise ValueError('请选择稿件库以外的文件夹')
            if target == Path(target.anchor):
                raise ValueError('不能使用根目录')
            try:
                if create:
                    target.mkdir(parents=True, exist_ok=True)
                if not target.is_dir():
                    raise ValueError(f'文件夹不存在：{target}')
                with tempfile.TemporaryFile(dir=target):
                    pass
            except OSError as error:
                raise ValueError(f'无法写入这个文件夹：{trouble(error)}') from error
        self.remember(workdir=str(target) if target else '')
        return target

    def trash(self, label: str) -> Path:
        target = self.home / '.trash' / f'{dt.datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}-{label}'
        target.mkdir(parents=True)
        return target

    def paper(self, identifier: str) -> Paper:
        if not IDENTIFIER.fullmatch(identifier):
            raise NotFound(identifier)
        return Paper(self, identifier)

    def all(self) -> list[Paper]:
        found = []
        for path in self.papers.glob('*/paper.json'):
            try:
                found.append(self.paper(path.parent.name))
            except (NotFound, ValueError):
                continue
        return found

    def create(self, title: str) -> Paper:
        with self.lock:
            identifier = f'p-{secrets.token_hex(4)}'
            home = self.papers / identifier
            home.mkdir(mode=0o700)
            write_atomic(home / 'paper.json', json.dumps(dict(
                schema='paper-review-desk.paper.v1', title=clean_name(title, '未命名论文'),
                created=dt.datetime.now().astimezone().isoformat(timespec='seconds'), documents=[]), ensure_ascii=False).encode())
            return self.paper(identifier)

    def remove(self, identifier: str) -> None:
        with self.lock:
            shutil.move(str(self.paper(identifier).home), str(self.trash(identifier)))

    def store(self, data: bytes, role: str, filename: str, paper: str = '', document: str = '',
              title: str = '', name: str = '', images: dict[str, bytes] | None = None) -> tuple[Paper, Document, Path]:
        """导入一份 Word 或 Markdown：role 为 main、supplement 或 version；images 为 Markdown 中的图片地址 -> 字节。"""
        text = None
        if is_markdown(filename):
            text = markdown.decode(data)
            word = markdown.to_docx(text)
            validate(word)
        else:
            word = data
            validate(data)
        if role == 'version':
            owner = self.paper(paper)
            item = owner.document(document)
            return owner, item, self.put(item, data, text, images)
        if role not in ('main', 'supplement'):
            raise ValueError('未知的导入方式')
        if role == 'supplement' and not paper:
            raise ValueError('请先导入正文，再添加补充文件')
        self.ready()
        if not paper:
            title = title or plain_name(filename)
            title = VAGUE.fullmatch(title) and headline(word) or title
        owner = self.paper(paper) if paper else self.create(title)
        item = owner.new_document(role, name, filename)
        return owner, item, self.put(item, data, text, images)

    @staticmethod
    def put(item: Document, data: bytes, text: str | None, images: dict[str, bytes] | None) -> Path:
        if text is None:
            version = item.add(data)
        else:
            places = {src: item.keep_picture(image) for src, image in (images or {}).items() if markdown.usable(image)}
            version = item.add_markdown(markdown.relocate(text, places))
        item.remember(hashlib.sha256(data).hexdigest(), version)
        return version

    def start(self, title: str, starter: str, author: str = '', paper: str = '') -> tuple[Paper, Document]:
        """新写一篇论文，或为已有论文新写一份补充文件。"""
        if starter not in ('zh', 'en', 'blank', 'supplement') or (starter == 'supplement') != bool(paper):
            raise ValueError('未知的模板')
        title = clean_name(title, '补充文件' if paper else '未命名论文')
        text = (STARTERS / f'{starter}.md').read_text(encoding='utf-8')
        text = text.replace('{{TITLE}}', markdown.quote(title))
        author = clean_name(author, '')
        text = text.replace('{{AUTHOR}}', markdown.quote(author)) if author else text.replace('{{AUTHOR}}\n\n', '')
        self.ready()
        owner = self.paper(paper) if paper else self.create(title)
        item = owner.new_document('supplement' if paper else 'main', title if paper else '', title)
        item.add_markdown(text)
        return owner, item

    def example(self) -> tuple[Paper, Path]:
        """内置的虚构示例：一份正文和两份补充文件。"""
        self.ready()
        source = STARTERS / 'example'
        images = {path.name: path.read_bytes() for path in source.glob('*.png')}
        paper, _, version = self.store((source / 'paper.md').read_bytes(), 'main', '共享单车需求预测.md', title='示例：共享单车需求预测', images=images)
        for name, title in (('data', '补充文件1 数据'), ('stations', '补充文件2 更多结果')):
            self.store((source / f'{name}.md').read_bytes(), 'supplement', f'{title}.md', paper.id, name=title, images=images)
        return self.paper(paper.id), version

    def link(self, title: str, main: tuple[Path, Path], supplements: list[tuple[str, Path, Path]]) -> Paper:
        """登记已有目录，文件留在原处。每个目录须含 <名称>_v0001.docx 形式的文件。"""
        prepared = []
        for kind, name, root, inbox in [('main', '正文', *main), *(('supplement', *item) for item in supplements)]:
            root, inbox = root.expanduser().resolve(), inbox.expanduser().resolve()
            found = [match for path in sorted(root.glob('*.docx')) if (match := VERSION.fullmatch(path.name))]
            if not found:
                raise ValueError(f'{root} 中没有 <名称>_v0001.docx 形式的文件')
            if len({match['stem'] for match in found}) > 1:
                raise ValueError(f'{root} 中有多个不同名称的稿件，请分目录存放')
            if root == inbox or root in inbox.parents:
                raise ValueError(f'批注文件须放在稿件目录之外：{inbox}')
            prepared.append((kind, name, root, inbox, found[0]['stem']))
        paper = self.create(title)
        for kind, name, root, inbox, stem in prepared:
            paper.new_document(kind, name, '', root, inbox, stem)
        return paper
