"""生成单文件离线网页。独立进程运行：公式用引擎自带的 HTML 排版，不依赖网络和脚本文件。"""
import sys
from pathlib import Path

from .engine import offline
from .library import Library


def main() -> None:
    home, paper, document, version, output = sys.argv[1:]
    owner = Library(Path(home)).paper(paper)
    item = owner.document(document)
    path = next(entry for entry in item.versions() if entry.name == version)
    Path(output).write_text(offline(item, owner.title, path), encoding='utf-8')


if __name__ == '__main__':
    main()
