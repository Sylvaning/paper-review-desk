"""命令行入口：python -m paper_review_desk [命令]；不带命令时启动网站并打开浏览器"""
from __future__ import annotations

import argparse
import os
import socket
import sys
from pathlib import Path
from urllib.parse import unquote

from . import __version__


PORT = 18765


def pictures(path) -> dict[str, bytes]:
    """Markdown 引用的本地图片，按相对位置读取。"""
    from . import markdown
    from .library import is_markdown
    from .ooxml import MAX_IMAGE
    found = {}
    if is_markdown(path.name):
        for src in markdown.sources(markdown.decode(path.read_bytes())):
            place = path.parent / unquote(src.split('?')[0].split('#')[0])
            if '://' not in src and place.is_file() and place.stat().st_size <= MAX_IMAGE:
                found[src] = place.read_bytes()
            else:
                print(f'{path.name}：找不到图片 {src}', file=sys.stderr)
    return found


def busy(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(('127.0.0.1', port)) == 0


def start(library, args) -> int:
    """启动网站。不带命令时尽量省事：已在运行就直接打开，端口被占用就换一个。"""
    from . import desktop
    simple = not args.command
    port = PORT if simple else args.port
    if simple:
        # 优先沿用上次的端口，浏览器里存的书签才一直有效
        last = library.setting('port')
        places = list(dict.fromkeys([int(last) if last.isdigit() else PORT, *range(PORT, PORT + 50)]))
        for place in places[:2]:
            if desktop.running(library, place):
                url = f'http://127.0.0.1:{place}/'
                print(f'网站已经在运行：{url}')
                desktop.browse(url)
                return 0
        port = next((place for place in places if not busy(place)), 0)
    if not args.library:
        desktop.settle(library)

    from .server import create
    token = None if getattr(args, 'no_token', False) else library.token()
    hosts = {name.lower() for name in getattr(args, 'allow_host', [])}
    # 用了其他域名就可能有别人经代理访问，此时不按账户放行
    trust = not getattr(args, 'token', False) and not hosts
    with create(library, port, token, hosts, trust) as server:
        library.remember(port=str(server.server_port))
        url = f'http://127.0.0.1:{server.server_port}/' + (f'login?token={token}' if token and not trust else '')
        print(f'论文审稿台 {__version__}\n打开：{url}\n论文存放在：{library.workdir or library.papers}', flush=True)
        if simple:
            print('使用时请不要关闭这个窗口；关闭窗口或按 Ctrl+C 即可停止。', flush=True)
        if simple or args.open:
            desktop.browse(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='paper-review-desk', description='论文审稿台')
    parser.add_argument('--version', action='version', version=__version__)
    parser.add_argument('--library', type=Path, default=os.environ.get('PAPER_REVIEW_DESK') or None,
                        help='稿件库目录（默认 ~/.paper-review-desk）')
    commands = parser.add_subparsers(dest='command')
    serve = commands.add_parser('serve', help='启动网站，可指定端口和访问方式')
    serve.add_argument('--port', type=int, default=PORT)
    serve.add_argument('--open', action='store_true', help='启动后打开浏览器')
    access = serve.add_mutually_exclusive_group()
    access.add_argument('--token', action='store_true', help='总是要求口令；默认只对其他系统账户和经代理的访问要求')
    access.add_argument('--no-token', action='store_true', help='从不要求口令；仅限只有你使用的电脑')
    serve.add_argument('--allow-host', action='append', default=[], metavar='域名', help='经隧道或反向代理访问时使用的域名，可重复')
    take = commands.add_parser('import', help='导入 Word 或 Markdown：第一份为正文，其余为补充文件')
    take.add_argument('files', nargs='+', type=Path)
    take.add_argument('--title', default='')
    link = commands.add_parser('link', help='登记已有的版本目录，文件留在原处')
    link.add_argument('--title', required=True)
    link.add_argument('--main', nargs=2, type=Path, required=True, metavar=('目录', '批注文件'))
    link.add_argument('--supplement', nargs=3, action='append', default=[], metavar=('名称', '目录', '批注文件'))
    workdir = commands.add_parser('workdir', help='查看或设置工作路径；新增的文件会存到那里')
    workdir.add_argument('folder', nargs='?', help='文件夹的路径，不存在时新建')
    workdir.add_argument('--reset', action='store_true', help='恢复为稿件库目录')
    commands.add_parser('list', help='列出论文')
    comments = commands.add_parser('comments', help='输出交给 AI 的改稿说明和待处理批注')
    comments.add_argument('paper', help='论文编号，见 list')
    comments.add_argument('--all', action='store_true', help='包括已处理的')
    args = parser.parse_args(argv)
    os.umask(0o077)

    from .library import Library, NotFound
    library = Library(args.library or Path('~/.paper-review-desk'))
    try:
        if args.command == 'import':
            paper = None
            for number, path in enumerate(args.files):
                role = 'supplement' if number else 'main'
                paper, item, version = library.store(path.read_bytes(), role, path.name, paper.id if paper else '', title=args.title,
                                                     name=path.stem if number else '', images=pictures(path))
                print(f'{paper.id}  {item.name}  {version}')
        elif args.command == 'link':
            paper = library.link(args.title, tuple(args.main), [(name, Path(root), Path(inbox)) for name, root, inbox in args.supplement])
            print(paper.id)
        elif args.command == 'workdir':
            if args.reset or args.folder:
                library.set_workdir('' if args.reset else str(Path(args.folder).expanduser().absolute()), create=True)
            print(library.workdir or f'未设置，文件存放在 {library.papers}')
        elif args.command == 'list':
            for paper in library.all():
                print(paper.id, paper.title, '，'.join(item.name for item in paper.documents), sep='\t')
        elif args.command == 'comments':
            from .brief import text
            print(text(library.paper(args.paper), args.all)[0])
        else:
            return start(library, args)
    except NotFound:
        print('没有找到该论文', file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f'失败：{error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
