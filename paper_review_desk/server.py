"""本机网页服务：单端口提供稿件库、全部论文及其所有文件的审阅页面。

只监听 127.0.0.1。同一台机器上的其他用户也能连到该端口，所以默认要求访问口令。
"""
from __future__ import annotations

import base64
import binascii
import gzip
import hashlib
import hmac
import html
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from . import __version__, amend, brief, checks, desktop, engine, markdown, peer, revise, services, wordedit, wordread
from .library import IDENTIFIER, MEDIA, Library, NotFound, Paper, is_markdown, trouble
from .ooxml import MAX_FILE, MAX_IMAGE, DocxError
from .wordstyle import formats, outline

STATIC = Path(__file__).resolve().parent / 'static'
TYPES = {'.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.woff2': 'font/woff2', '.svg': 'image/svg+xml'}
EMBEDDED = re.compile(rb'data:(image/(?:png|jpeg|gif|webp));base64,([A-Za-z0-9+/]{128,}={0,2})')
SUPPLEMENT_KEY = re.compile(r'(?<![A-Za-z0-9/])([图表]?\s*S\d+(?:\.\d+)*)(?![A-Za-z0-9])')
MAX_JSON = 5_000_000
EXAMPLE_NOTES = [
    ('共享单车是城市出行的重要组成部分', '摘要太长，压缩到三句以内，先写结果，去掉“应用前景”这类空话。'),
    ('本文方法在高峰时段的效果显著', '“效果显著”太空，改成具体数字。'),
    ('数据分为训练集、验证集和测试集。', '写清三个集合的比例和划分方式。'),
    ('三种方法的误差见图2和表1。', '这里加一句：本文方法在所有情况下都优于 GBT。'),
]
WORD = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


def script_json(value) -> str:
    return json.dumps(value, ensure_ascii=False).replace('<', r'\u003c').replace('\u2028', r'\u2028').replace('\u2029', r'\u2029')


def asset_tag() -> str:
    """页面自带脚本与样式的版本号，内容变化后浏览器自动取新文件。"""
    digest = hashlib.sha256()
    for path in sorted(STATIC.glob('*.*')):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


def folders(raw: str, home: Path) -> dict:
    """列出一个文件夹的下级文件夹，供选择工作路径；只给名称，不含文件。"""
    path = Path(os.path.expanduser(raw)) if raw else home
    if not path.is_absolute():
        raise Problem(400, '请填写完整路径')
    path = path.resolve()
    if not path.is_dir():
        raise Problem(404, f'文件夹不存在：{path}')
    found = []
    try:
        for item in path.iterdir():
            try:
                if not item.name.startswith('.') and item.is_dir():
                    found.append(item.name)
            except OSError:
                continue
    except OSError as error:
        raise Problem(403, f'没有权限查看：{path}') from error
    found.sort(key=str.lower)
    return dict(path=str(path), parent=str(path.parent) if path.parent != path else '', folders=found[:500], more=max(0, len(found) - 500),
                writable=os.access(path, os.W_OK | os.X_OK))


def find_previews(paper: Paper, key: str) -> list[dict]:
    """在全部补充文件的最新版中查找编号；不同文件可以有相同编号。"""
    found = []
    for item in paper.supplements:
        history = item.versions()
        entry = wordread.preview(history[-1], key) if history else None
        if entry:
            found.append(dict(entry, document=item.id, name=item.name))
    return found


class Workspace:
    """一份文件的审阅页面：引擎状态、图片缓存和生成好的页面。"""

    def __init__(self, document, title: str):
        self.base = f'/p/{document.paper.id}/{document.id}'
        self.state = engine.make_state(document, title)
        self.handler = engine.request_handler(self.state)
        self.images: dict[str, tuple[bytes, str]] = {}
        self.page_key = self.page_body = None
        self.lock = threading.Lock()

    def externalize(self, body: bytes) -> bytes:
        def swap(match):
            data = base64.b64decode(match[2])
            name = hashlib.sha256(data).hexdigest()
            self.images[name] = data, match[1].decode()
            return f'{self.base}/figure/{name}'.encode()
        return EMBEDDED.sub(swap, body).replace(b'"/api/asset', f'"{self.base}/api/asset'.encode())

    def page(self, body: bytes, paper: Paper, document) -> bytes:
        """在引擎页面中加入本站的主题、样式和脚本。内容不变时直接用上次的结果。"""
        history = document.versions()
        others = [path for item in paper.supplements for path in item.versions()[-1:]]
        tag = asset_tag()
        documents = [dict(id=item.id, name=item.name, kind=item.kind) for item in paper.documents]
        key = (hashlib.sha256(body).digest(), tag, json.dumps([paper.title, documents, str(paper.library.workdir or '')]),
               *((str(path), path.stat().st_mtime_ns) for path in [*history, *others]))
        with self.lock:
            if key == self.page_key:
                return self.page_body
            text = self.externalize(body)
            context = dict(paper=dict(id=paper.id, title=paper.title), document=document.id, documents=documents,
                           version=history[-1].name, workdir=str(paper.library.workdir or ''), markdown=bool(document.source(history[-1])),
                           headings=outline(history[-1]))
            subheadings = [title for level, title in outline(history[-1]) if level > 2]
            previews = {}
            if document.kind == 'main':
                wanted = {''.join(name.split()) for name in SUPPLEMENT_KEY.findall(body.decode())}
                previews = {name: find_previews(paper, name) for name in sorted(wanted)[:64]}
            head = (f'<script>window.deskBase={script_json(self.base)}</script><script src="/static/theme.js?{tag}"></script>'
                    f'<link rel="stylesheet" href="/static/vendor/katex/katex.min.css"><link rel="stylesheet" href="/static/themes.css?{tag}">'
                    f'<link rel="stylesheet" href="/static/desk.css?{tag}"></head>')
            tail = ('<script src="/static/vendor/katex/katex.min.js"></script><script src="/static/vendor/lucide/lucide.min.js"></script>'
                    f'<script>window.deskContext={script_json(context)};window.deskTitles={script_json(subheadings)};'
                    f'window.deskFormats={script_json(formats(history))};window.deskPreviews=').encode() \
                + self.externalize(script_json(previews).encode()) + f';</script><script src="/static/notice.js?{tag}"></script><script src="/static/count.js?{tag}"></script><script src="/static/tour.js?{tag}"></script><script src="/static/desk.js?{tag}"></script><script src="/static/tables.js?{tag}"></script><script src="/static/folder.js?{tag}"></script><script src="/static/amend.js?{tag}"></script><script src="/static/services.js?{tag}"></script><script src="/static/revise.js?{tag}"></script></body>'.encode()
            text = text.replace(b'</head>', head.encode(), 1)
            place = text.rindex(b'</body>')
            text = text[:place] + tail + text[place + 7:]
            self.page_key, self.page_body = key, text
            return text


class Site:
    def __init__(self, library: Library, token: str | None, hosts: set[str] = frozenset(), trust: bool = False):
        self.library = library
        self.token = token
        self.trust = trust  # 本人账户的连接不需要口令
        self.hosts = {'127.0.0.1', 'localhost', *hosts}
        self.cookie = 'prd-' + hashlib.sha256(str(library.home).encode()).hexdigest()[:8]
        self.spaces: dict[tuple, Workspace] = {}
        self.jobs: dict[str, revise.Job] = {}
        self.lock = threading.Lock()

    def session(self) -> str:
        return hmac.new(self.token.encode(), b'paper-review-desk session', 'sha256').hexdigest()

    def workspace(self, paper: Paper, document) -> Workspace:
        key = (paper.id, document.id, str(document.root), paper.title, document.name)
        with self.lock:
            if key not in self.spaces:
                for old in [item for item in self.spaces if item[:2] == key[:2]]:
                    del self.spaces[old]
                self.spaces[key] = Workspace(document, paper.title)
            return self.spaces[key]

    def brief(self, paper: Paper | str) -> Path | None:
        """更新论文目录中的改稿说明；写不进去时不影响审阅。"""
        try:
            return brief.refresh(self.library.paper(paper) if isinstance(paper, str) else paper)
        except (OSError, ValueError, NotFound):
            return None

    def forget(self, paper: str) -> None:
        with self.lock:
            for key in [item for item in self.spaces if item[0] == paper]:
                del self.spaces[key]


class Problem(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Desk(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'PaperReviewDesk/' + __version__
    site: Site
    timeout = 120
    workspace = None
    target = None
    mine = None  # 每个连接判断一次

    def log_message(self, *args):
        pass

    # 引擎处理类使用的接口

    def _check_host(self):
        return True

    def _allowed_origins(self):
        return {(self.headers.get('Origin') or '').strip().lower()}

    def _send_bytes(self, code, body, content_type, etag=None):
        path = urlsplit(self.path).path
        if self.workspace and code == 200:
            if path == '/':
                body = self.workspace.page(body, *self.target)
                etag = None
            elif path in ('/api/state', '/api/diff'):
                body = self.workspace.externalize(body)
        self.send(body, content_type, code, etag=etag)

    def _send_json(self, code, obj, etag=None):
        self._send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), 'application/json; charset=utf-8', etag)

    # 通用输出

    def send(self, body, mime='application/json; charset=utf-8', status=200, cache='no-store', filename=None, etag=None, headers=()):
        packed = (len(body) > 2048 and status == 200 and re.match(r'text/|application/json', mime)
                  and 'gzip' in self.headers.get('Accept-Encoding', ''))
        if packed:
            body = gzip.compress(body, 5)
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', cache)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('X-Frame-Options', 'DENY')
        if packed:
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Vary', 'Accept-Encoding')
        if filename:
            self.send_header('Content-Disposition', f"attachment; filename*=UTF-8''{quote(filename)}")
        if etag:
            self.send_header('ETag', etag)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def reply(self, value, status=200):
        self.send(json.dumps(value, ensure_ascii=False).encode(), status=status)

    def redirect(self, place, headers=()):
        self.send(b'', 'text/plain', 303, headers=[('Location', place), *headers])

    def template(self, name, **values):
        text = (STATIC / name).read_text(encoding='utf-8').replace('{{TAG}}', asset_tag()).replace('{{VERSION}}', __version__)
        for key, value in values.items():
            text = text.replace('{{' + key + '}}', value)
        self.send(text.encode(), 'text/html; charset=utf-8')

    # 准入

    def admit(self) -> bool:
        host = (self.headers.get('Host') or '').strip().lower()
        name = re.sub(r':\d+$', '', host)
        if name not in self.site.hosts:
            raise Problem(403, '不接受该主机名')
        origin = self.headers.get('Origin')
        if origin is not None and urlsplit(origin.lower()).netloc != host:
            raise Problem(403, '不接受跨站请求')
        if self.command == 'POST' and origin is None:
            raise Problem(403, '缺少来源信息')
        parts = urlsplit(self.path)
        # 不用口令时没有 Cookie 可依靠，由浏览器标明的来源挡住其他网页；从别处点链接进来不受影响
        if (self.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site')
                and (self.command == 'POST' or self.headers.get('Sec-Fetch-Mode') != 'navigate' or self.headers.get('Sec-Fetch-Dest') != 'document')):
            raise Problem(403, '不接受跨站请求')
        if parts.path.startswith('/static/'):
            return True
        if not self.site.token or self.known():
            if parts.path == '/login':
                self.redirect('/')
                return False
            return True
        grant = [('Set-Cookie', f'{self.site.cookie}={self.site.session()}; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000')]
        if parts.path == '/login':
            offered = (parse_qs(parts.query).get('token') or [''])[0]
            if self.command == 'POST':
                offered = (parse_qs(self.body(4096).decode(errors='replace')).get('token') or [''])[0].strip()
            if offered and hmac.compare_digest(offered.encode(), self.site.token.encode()):
                self.redirect('/', grant)
            else:
                self.template('login.html', MESSAGE='口令不正确，请重试。' if offered else '')
            return False
        cookies = re.findall(rf'(?:^|;\s*){re.escape(self.site.cookie)}=([0-9a-f]+)', self.headers.get('Cookie') or '')
        if any(hmac.compare_digest(item, self.site.session()) for item in cookies):
            return True
        if self.command == 'GET' and 'text/html' in self.headers.get('Accept', ''):
            self.redirect('/login')
            return False
        raise Problem(401, '请先输入访问口令')

    def known(self) -> bool:
        """是否为本人直接连接；经代理转来的请求看不出是谁，仍要口令。"""
        if not self.site.trust or any(self.headers.get(name) for name in ('Forwarded', 'X-Forwarded-For', 'X-Forwarded-Host', 'X-Real-IP', 'Via')):
            return False
        if self.mine is None:
            self.mine = peer.owner(self.client_address[1], self.server.server_port)
        return self.mine

    def body(self, limit: int) -> bytes:
        try:
            size = int(self.headers.get('Content-Length') or '0')
        except ValueError:
            raise Problem(400, '请求长度无效') from None
        if not 0 <= size <= limit:
            self.close_connection = True
            raise Problem(413, f'内容超过上限（{limit // 1048576 or 1} MB）')
        return self.rfile.read(size)

    def json_body(self) -> dict:
        if 'application/json' not in (self.headers.get('Content-Type') or ''):
            raise Problem(415, '需要 JSON 请求')
        value = json.loads(self.body(MAX_JSON))
        if not isinstance(value, dict):
            raise Problem(400, '请求内容无效')
        return value

    # 路由

    def handle_request(self):
        self.workspace = self.target = None
        try:
            if self.admit():
                path = urlsplit(self.path).path
                (self.get if self.command != 'POST' else self.post)(path)
                # 批注、处理结果或版本变化后，更新给 AI 的说明文件
                if self.command == 'POST' and (found := re.fullmatch(r'/p/([^/]+)/(?:manage|[^/]+/(?:api/comments|resolve|save|publish))', path)):
                    self.site.brief(found[1])
        except Problem as error:
            if self.command == 'POST':
                self.close_connection = True
            self.reply(dict(error=str(error)), error.status)
        except NotFound:
            self.reply(dict(error='没有找到'), 404)
        except (DocxError, ValueError, KeyError, TypeError, FileExistsError) as error:
            self.reply(dict(error=str(error) or '请求内容无效'), 409)
        except (BadZipFile, ParseError):
            self.reply(dict(error='Word 文件无法读取'), 409)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except OSError as error:
            self.reply(dict(error=f'文件读写失败：{trouble(error)}'), 500)

    do_GET = do_HEAD = do_POST = handle_request

    def get(self, path):
        library = self.site.library
        if path == '/':
            # 直接进入上次的审阅页；还没有论文时显示首页
            return self.redirect(library.entrance() or '/papers')
        if path == '/papers':
            return self.template('home.html')
        if path.startswith('/static/'):
            return self.static(path[8:])
        if path == '/api/library':
            papers = sorted((paper.summary() for paper in library.all()), key=lambda item: -item['updated'])
            return self.reply(papers)
        if path == '/api/workdir':
            return self.reply(dict(path=str(library.workdir or ''), home=str(library.papers),
                                   missing=bool(library.workdir and not library.workdir.is_dir()), screen=desktop.screen()))
        if path == '/api/entrance':
            return self.reply(dict(value=library.setting('open')))
        if path == '/api/services':
            return self.reply(dict(services=services.public(library), presets=services.PRESETS))
        if path == '/api/folders':
            return self.reply(folders((parse_qs(urlsplit(self.path).query).get('path') or [''])[0], Path.home()))
        parts = [unquote(part) for part in path.split('/')]
        if len(parts) < 3 or parts[1] != 'p':
            raise NotFound(path)
        paper = library.paper(parts[2])
        rest = parts[3:]
        if rest in ([], ['']):
            return self.redirect(f'/p/{paper.id}/{paper.main.id}/')
        if len(rest) == 1:
            if rest[0] == 'revise':
                return self.reply(self.revision(paper))
            if rest[0] == 'brief':
                everything = parse_qs(urlsplit(self.path).query).get('all') == ['1']
                content, count = brief.text(paper, everything)
                place = self.site.brief(paper)
                return self.reply(dict(text=content, count=count, folder=str(brief.folder(paper)), file=str(place or '')))
            if rest[0] == 'comments':
                self.site.brief(paper)
                return self.reply([dict(id=item.id, name=item.name, inbox=str(item.inbox), ledger=str(item.ledger),
                                        comments=item.comments(), results=item.results()) for item in paper.documents])
            if rest[0] == 'known':
                return self.reply({item.id: item.known() for item in paper.documents})
            if rest[0] == 'check':
                return self.reply(checks.report(paper))
            if rest[0] == 'backup.zip':
                return self.send(paper.backup(), 'application/zip', filename=f'{paper.title}.zip')
            if IDENTIFIER.fullmatch(rest[0]):
                return self.redirect(f'/p/{paper.id}/{paper.document(rest[0]).id}/')
        if len(rest) == 2 and rest[0] == 'preview':
            return self.reply(find_previews(paper, rest[1]))
        return self.document_get(paper, paper.document(rest[0]), rest[1:])

    def static(self, name):
        path = (STATIC / name).resolve()
        if STATIC not in path.parents or not path.is_file() or path.suffix not in TYPES:
            raise NotFound(name)
        fixed = name.startswith('vendor/') or urlsplit(self.path).query
        self.send(path.read_bytes(), TYPES[path.suffix], cache='private, max-age=604800' if fixed else 'no-cache')

    def version(self, document, name) -> Path:
        for item in document.versions():
            if name in (item.name, item.stem[-5:]):
                return item
        raise NotFound(name)

    def document_get(self, paper, document, rest):
        query = parse_qs(urlsplit(self.path).query)
        history = document.versions()
        if not history:
            raise Problem(409, '这份文件还没有任何版本')
        route = rest[0]
        source = document.source(history[-1])
        if route == 'write':
            if not source:
                return self.redirect('edit')
            return self.template('write.html', TITLE=html.escape(paper.title), NAME=html.escape(document.name))
        if route == 'source' and source:
            return self.reply(dict(text=markdown.decode(source.read_bytes()), base=history[-1].name, saved=source.stat().st_mtime, draft=document.draft()))
        if route == 'media' and len(rest) == 2:
            if not MEDIA.fullmatch(f'media/{rest[1]}') or not (data := document.picture(f'media/{rest[1]}')):
                raise NotFound(rest[1])
            return self.send(data, 'image/' + rest[1].rsplit('.', 1)[1], cache='private, max-age=31536000, immutable')
        if route == 'markdown' and len(rest) == 2:
            return self.markdown(document, self.version(document, rest[1]))
        if route == 'edit':
            if source:
                return self.redirect('write')
            return self.template('edit.html', TITLE=html.escape(paper.title), NAME=html.escape(document.name))
        if route == 'paper':
            rows, _ = wordedit.document(history[-1].read_bytes())
            return self.reply(dict(files=[item.name for item in history], rows=rows, saved=history[-1].stat().st_mtime))
        if route == 'passages':
            return self.reply(amend.passages(document))
        if route == 'tables':
            return self.reply(wordread.tables(self.version(document, rest[1])) if len(rest) > 1 else [item.stem[-5:] for item in history])
        if route == 'word' and len(rest) == 2:
            item = self.version(document, rest[1])
            return self.send(item.read_bytes(), WORD, filename=item.name)
        if route == 'commented':
            data, name, lost = self.commented(document, bool(query.get('all')))
            return self.send(data, WORD, filename=name, headers=[('X-Desk-Unplaced', str(lost))])
        if route == 'offline' and len(rest) == 2:
            data, name = self.offline(paper, document, rest[1])
            return self.send(data, 'text/html; charset=utf-8', filename=name)
        space = self.site.workspace(paper, document)
        if route == 'figure' and len(rest) == 2:
            if rest[1] not in space.images:
                raise NotFound(rest[1])
            data, mime = space.images[rest[1]]
            # 地址由内容哈希生成，可长期缓存
            return self.send(data, mime, cache='private, max-age=31536000, immutable')
        self.delegate(space, paper, document)
        if rest == ['']:
            self.site.library.remember(last=f'{paper.id}/{document.id}')

    def project(self, paper):
        """论文关联的项目文件夹。"""
        return dict(dict(path='', exclude='', hide=''), **(paper.record.get('project') or {}))

    def set_project(self, paper, request):
        path, exclude, hide = request.get('path'), request.get('exclude') or '', request.get('hide') or ''
        if not all(isinstance(value, str) for value in (path, exclude, hide)):
            raise Problem(400, '请求内容无效')
        paper.set_project(path.strip(), exclude, hide)
        self.site.brief(paper)
        number, whole = paper.project().count() if path.strip() else (0, True)
        self.reply(dict(self.project(paper), files=number, whole=whole))

    def services(self, request):
        """添加、测试和移除用密钥调用的 AI 服务。"""
        library, action = self.site.library, request.get('action')
        try:
            if action == 'remove':
                services.remove(library, str(request.get('id')))
            else:
                service = services.check(library, request)
                if action == 'models':
                    return self.reply(dict(models=services.models(service)))
                if action != 'save':
                    raise Problem(400, '未知操作')
                services.test(service)
                services.save(library, service)
                library.remember(ai=service['id'])
        except services.Failed as error:
            raise Problem(409, str(error)) from None
        self.reply(dict(services=services.public(library), presets=services.PRESETS))

    def revision(self, paper):
        """AI 改稿的状态，以及可选的工具。"""
        job, found = self.site.jobs.get(paper.id), revise.tools() + services.tools(self.site.library)
        chosen = self.site.library.setting('ai')
        return dict(job=job.status() if job else None, project=self.project(paper), tools=[dict(id=item['id'], name=item['name']) for item in found],
                    chosen=chosen if any(item['id'] == chosen for item in found) else found[0]['id'] if found else '')

    def revise(self, paper, request):
        site, now = self.site, self.site.jobs.get(paper.id)
        if request.get('action') == 'cancel':
            if now and now.state == 'running':
                now.cancel()
            return self.reply(self.revision(paper))
        tool = next((item for item in revise.tools() + services.tools(site.library) if item['id'] == request.get('tool')), None)
        comments = request.get('comments')
        if not tool:
            raise Problem(409, '没有找到这个 AI 工具，请重新选择')
        if not isinstance(comments, list):
            raise Problem(400, '请求内容无效')
        with site.lock:
            now = site.jobs.get(paper.id)
            if now and now.state == 'running':
                raise Problem(409, 'AI 正在修改这篇论文')
            site.jobs[paper.id] = revise.Job(site.library, paper, tool, [str(item) for item in comments], str(request.get('note') or ''), site.brief).start()
        site.library.remember(ai=tool['id'])
        self.reply(self.revision(paper))

    @staticmethod
    def commented(document, everything=False):
        latest = document.versions()[-1]
        chosen = document.comments() if everything else document.pending()
        data, lost = wordedit.with_comments(latest.read_bytes(), [comment_text(item) for item in chosen])
        return data, f'{latest.stem}_批注.docx', lost

    def offline(self, paper, document, version):
        item = self.version(document, version)
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'page.html'
            done = subprocess.run([sys.executable, '-m', 'paper_review_desk.offline', str(self.site.library.home), paper.id,
                                   document.id, item.name, str(output)], cwd=STATIC.parent.parent, timeout=180, capture_output=True)
            if done.returncode:
                raise Problem(500, '离线网页生成失败')
            return output.read_bytes(), f'{item.stem}.html'

    def keep(self, paper, document, request):
        """把导出的文件存到工作路径，而不是由浏览器下载。"""
        kind, lost = request.get('kind'), 0
        if not self.site.library.workdir:
            raise Problem(409, '还没有设置工作路径')
        if kind == 'backup':
            data, name = paper.backup(), f'{paper.title}.zip'
        elif document and not document.versions():
            raise Problem(409, '这份文件还没有任何版本')
        elif document and kind == 'commented':
            data, name, lost = self.commented(document)
        elif document and kind == 'offline':
            data, name = self.offline(paper, document, str(request.get('version') or ''))
        else:
            raise Problem(400, '未知的导出方式')
        self.reply(dict(path=str(paper.export(name, data)), lost=lost))

    def markdown(self, document, version):
        """下载 Markdown 源文件；引用了图片时连同图片打包。"""
        source = document.source(version)
        if not source:
            raise Problem(409, '这一版由 Word 导入，没有 Markdown 源文件')
        data = source.read_bytes()
        pictures = {src: document.picture(src) for src in markdown.sources(markdown.decode(data))}
        pictures = {src: content for src, content in pictures.items() if content}
        if not pictures:
            return self.send(data, 'text/markdown; charset=utf-8', filename=source.name)
        output = BytesIO()
        with ZipFile(output, 'w', ZIP_DEFLATED) as archive:
            archive.writestr(source.name, data)
            for src, content in pictures.items():
                archive.writestr(src.removeprefix('./'), content)
        self.send(output.getvalue(), 'application/zip', filename=f'{source.stem}.zip')

    def delegate(self, space, paper, document):
        """交给审阅引擎处理：去掉地址前缀，沿用它的接口。"""
        self.workspace, self.target = space, (paper, document)
        original, self.path = self.path, self.path[len(space.base):]
        try:
            (space.handler.do_POST if self.command == 'POST' else space.handler.do_GET)(self)
        finally:
            self.path = original

    def post(self, path):
        library = self.site.library
        if path == '/api/import':
            return self.receive()
        if path == '/api/new':
            request = self.json_body()
            paper, document = library.start(request.get('title'), request.get('starter'), request.get('author', ''), request.get('paper', ''))
            self.site.forget(paper.id)
            self.site.brief(paper.id)
            return self.reply(dict(paper=paper.id, document=document.id, url=f'/p/{paper.id}/{document.id}/write', path=str(document.versions()[-1])))
        if path == '/api/example':
            self.json_body()
            paper, version = library.example()
            notes = [dict(author='', date='', text=text, quote=quoted, paragraph='') for quoted, text in EXAMPLE_NOTES]
            engine.add_comments(self.site.workspace(paper, paper.main).state, version, notes)
            self.site.brief(paper)
            return self.reply(dict(url=f'/p/{paper.id}/main/', path=str(version)))
        if path == '/api/workdir':
            request = self.json_body()
            return self.reply(dict(path=str(library.set_workdir(request.get('path'), bool(request.get('create'))) or '')))
        if path == '/api/reveal':
            # 只打开网站自己的文件夹，不接受任意路径
            identifier = self.json_body().get('paper')
            paper = library.paper(str(identifier)) if identifier else None
            desktop.reveal(paper.place() if paper else library.workdir or library.papers)
            return self.reply({})
        if path == '/api/entrance':
            return self.reply(dict(value=library.set_entrance(self.json_body().get('value'))))
        if path == '/api/services':
            return self.services(self.json_body())
        parts = path.split('/')
        if len(parts) < 4 or parts[1] != 'p':
            raise NotFound(path)
        paper = library.paper(parts[2])
        rest = parts[3:]
        if rest == ['manage']:
            return self.manage(paper, self.json_body())
        if rest == ['keep']:
            return self.keep(paper, None, self.json_body())
        if rest == ['project']:
            return self.set_project(paper, self.json_body())
        if rest == ['revise']:
            return self.revise(paper, self.json_body())
        document = paper.document(rest[0])
        if rest[1:] == ['save']:
            request = self.json_body()
            version = document.edit(request['base'], request['edits'])
            return self.reply(dict(base=version.name, path=str(version)))
        if rest[1:] == ['amend']:
            return self.amend(paper, document, self.json_body())
        if rest[1:] == ['keep']:
            return self.keep(paper, document, self.json_body())
        if rest[1:] == ['draft']:
            request = self.json_body()
            text = request.get('text')
            if text is not None and not isinstance(text, str):
                raise Problem(400, '请求内容无效')
            return self.reply(dict(id=document.keep_draft(text, str(request.get('base') or ''), str(request.get('was') or ''))))
        if rest[1:] == ['publish']:
            request = self.json_body()
            version = document.add_markdown(str(request['text']), str(request['base']))
            document.keep_draft(None, was=(document.draft() or {}).get('id', ''))
            return self.reply(dict(base=version.name, saved=version.stat().st_mtime, path=str(version)))
        if rest[1:] == ['render']:
            text = str(self.json_body().get('text') or '')
            return self.reply(dict(html=markdown.to_html(text, lambda src: bool(document.picture(src)))))
        if rest[1:] == ['media']:
            return self.reply(dict(src=document.keep_picture(self.body(MAX_IMAGE))))
        if rest[1:] == ['resolve']:
            request = self.json_body()
            document.resolve(str(request['comment']), str(request['resolution']), str(request.get('why') or ''))
            return self.reply(document.results())
        if not document.versions():
            raise Problem(409, '这份文件还没有任何版本')
        self.delegate(self.site.workspace(paper, document), paper, document)

    def amend(self, paper, document, request):
        """作者在审阅页上直接修改：存为新版，标记顺带处理的批注，其余批注跟到新版。"""
        job = self.site.jobs.get(paper.id)
        if job and job.state == 'running':
            raise Problem(409, 'AI 正在改稿，等它完成后再存为新版；你的修改会留在页面上')
        done = [str(item) for item in request.get('done') or []]
        space = self.site.workspace(paper, document)
        _, before, _ = space.state.get_snapshot()
        version = amend.apply(document, str(request.get('seal') or ''), request.get('edits'))
        for comment in done:
            try:
                document.resolve(comment, 'applied', '作者自己修改')
            except NotFound:
                pass
        try:
            moved = engine.carry(space.state, before, {item['comment_id'] for item in document.pending()})
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            moved = 0  # 新版已存好；批注留在上一版，页面会列在“前几版的批注”中
        self.site.brief(paper.id)
        self.reply(dict(version=version.stem[-5:], path=str(version), moved=moved, results=document.results()))

    def receive(self):
        """导入 Word 或 Markdown：文件为请求正文，其余信息在地址参数中。

        Markdown 的正文为 JSON：content 是文件的 Base64，images 是图片地址 -> Base64。
        """
        query = {key: value[0] for key, value in parse_qs(urlsplit(self.path).query).items()}
        filename = Path(query.get('filename', '').replace('\\', '/')).name
        images = {}
        if is_markdown(filename):
            try:
                request = json.loads(self.body(MAX_FILE * 3 // 2))
                data = base64.b64decode(request['content'], validate=True)
                images = {str(src): base64.b64decode(content, validate=True) for src, content in request.get('images', {}).items()}
            except (binascii.Error, AttributeError, TypeError, KeyError) as error:
                raise Problem(400, '请求内容无效') from error
        elif filename.lower().endswith('.docx'):
            data = self.body(MAX_FILE)
        else:
            self.close_connection = True
            raise Problem(415, '只支持 .docx 和 .md；.doc、.wps、.odt 请先另存为 .docx')
        paper, document, version = self.site.library.store(
            data, query.get('role', ''), filename, query.get('paper', ''), query.get('document', ''), query.get('title', ''), query.get('name', ''), images)
        imported, note = 0, ''
        source = document.source(version)
        if source:
            lost = [src for src in markdown.sources(markdown.decode(source.read_bytes())) if not document.picture(src)]
            if lost:
                note = f'已导入，但缺少 {len(lost)} 张图片：' + '、'.join(lost[:3])
        elif query.get('comments') == '1':
            try:
                imported = engine.import_comments(self.site.workspace(paper, document).state, document, version)
            except (ValueError, KeyError, OSError, IndexError) as error:
                note = f'Word 批注未能导入：{error}'
        self.site.brief(paper.id)
        self.reply(dict(paper=paper.id, document=document.id, name=document.name, version=version.stem[-5:], comments=imported, note=note,
                        path=str(version), folder=str(version.parent.parent if document.record.get('managed') else version.parent),
                        url=f'/p/{paper.id}/{document.id}/'))

    def manage(self, paper, request):
        action = request.get('action')
        if action == 'rename':
            paper.rename(request['title'])
        elif action == 'rename-document':
            paper.rename_document(request['document'], request['name'])
        elif action == 'move-document':
            paper.move_document(request['document'], -1 if request.get('step') == -1 else 1)
        elif action == 'remove-document':
            paper.remove_document(request['document'])
        elif action == 'remove':
            self.site.library.remove(paper.id)
            self.site.forget(paper.id)
            return self.reply({})
        else:
            raise Problem(400, '未知操作')
        self.site.forget(paper.id)
        self.reply(self.site.library.paper(paper.id).summary())


def comment_text(item: dict) -> dict:
    """页面批注 -> Word 批注的文字；没有选中原文的批注在正文前写明范围。"""
    scope = {'document': '全文', 'section': '整节', 'figure': '图', 'title': '标题', 'heading': '标题', 'table': '表', 'caption': '题注',
             'cell': '单元格', 'gap': '插入位置', 'revision': '修订', 'range': '多段', 'linked': '关联选句'}.get(item.get('target_type'), '')
    quote_text = item.get('quote') or ''
    points = item.get('points') or []
    if points:
        quote_text = points[0].get('quote') or quote_text
    if item.get('target_type') == 'section':
        quote_text = item.get('section_heading') or quote_text
    if item.get('target_type') == 'range':
        quote_text = quote_text[:60]
    place = ' '.join(filter(None, (scope, item.get('figure') or '', item.get('section_heading') or '' if not quote_text else '')))
    lines = [f'【{place}】{item.get("body", "")}' if place else item.get('body', '')]
    lines += [f'关联：“{point.get("quote", "")[:80]}”' for point in points[1:]]
    if item.get('intent'):
        lines.append(f'意图：{item["intent"]}')
    return dict(quote=quote_text, text='\n'.join(lines), date=item.get('created_at') or '')


def create(library: Library, port: int = 0, token: str | None = None, hosts: set[str] = frozenset(), trust: bool = False):
    engine.use_katex()
    handler = type('BoundDesk', (Desk,), dict(site=Site(library, token, hosts, trust)))
    server = http.server.ThreadingHTTPServer(('127.0.0.1', port), handler)
    server.daemon_threads = True
    return server
