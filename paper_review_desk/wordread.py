"""从 .docx 取出审阅所需内容：带标记的正文、图、表、预览、原生批注。"""
from __future__ import annotations

import base64
import re
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

from .ooxml import A, MATH, R, W, blocks, image, image_targets, parse, plain, stamp
from .wordstyle import Styles, is_contents

CAPTION = re.compile(r'^(图|表|Fig(?:ure)?\.?|Table)\s*(S?\d+(?:[.\-–]\d+)*[a-z]?)(?=\s|[：:。.|]|$)', re.I)
REFERENCES = re.compile(r'(?:references?|bibliography|参考文献)\s*[:：]?', re.I)


def body_of(archive):
    return parse(archive, 'word/document.xml').find(W + 'body')


def caption_key(text: str) -> str:
    """题注归一化：'Fig. S1 …'、'图S1 …' 都得到 '图S1'。"""
    match = CAPTION.match(text)
    if not match:
        return ''
    return ('表' if match[1].lower() in ('表', 'table') else '图') + match[2].upper()


def markup(path: Path, engine) -> str | None:
    """正文转为引擎使用的 Markdown；一、二级标题分节，更深的标题留作段落。"""
    with ZipFile(path) as archive:
        styles = Styles(archive)
        body = body_of(archive)
    if body is None:
        return None
    ns = {'w': W[1:-1]}
    headings = styles.headings(body)
    lines = []
    for index, block in enumerate(blocks(body)):
        if block.tag == MATH + 'oMathPara':
            text = engine._extract_docx_para_text(block, ns)
            if text:
                lines.append(f'$${text[1:-1]}$$')
        elif block.tag == W + 'p':
            if is_contents(styles, block):
                continue
            text = engine._extract_docx_para_text(block, ns)
            if not text:
                continue
            level = headings.get(index)
            # 井号数量进入内容校验值，改动会使已有批注的位置失配
            if REFERENCES.fullmatch(text):
                text = '## ' + text
            elif level in (1, 2):
                text = '##' + '#' * level + ' ' + text
            elif re.match(r'#|```', text):
                text = '\u200b' + text  # 正文中的井号或反引号不是标记
            lines.append(text)
        elif block.tag == W + 'tbl':
            table = engine._extract_docx_table_md(block, ns)
            if table:
                lines.append(table)
    return '\n\n'.join(lines) or None


def figures(path: Path) -> list[tuple[str, str, bytes, str]]:
    """(编号, 包内路径, 图片字节, MIME)。只取题注上方或同段的单张图片，重复编号不取。"""
    found, repeated = {}, set()
    with ZipFile(path) as archive:
        targets = image_targets(archive)
        items = [block for block in blocks(body_of(archive)) if block.tag == W + 'p']
        items = [(block, plain(block), [node.get(R + 'embed') for node in block.iter(A + 'blip')]) for block in items]
        items = [item for item in items if item[1] or item[2]]
        for index, (_, text, own) in enumerate(items):
            key = caption_key(text)
            if not key.startswith('图'):
                continue
            pictures = own or (items[index - 1][2] if index and not items[index - 1][1] else [])
            if len(pictures) != 1 or pictures[0] not in targets:
                continue
            if key in found:
                repeated.add(key)
                continue
            member = targets[pictures[0]]
            content = image(archive, member)
            if content:
                found[key] = (key[1:], member, *content)
    return [item for key, item in found.items() if key not in repeated]


def rows(table) -> list[list[str]]:
    return [[' '.join(filter(None, (plain(part) for part in cell.iter(W + 'p')))) for cell in row.findall(W + 'tc')]
            for row in table.findall(W + 'tr')]


def spans(table) -> list[list[int]]:
    """每个单元格横跨的列数。"""
    found = []
    for row in table.findall(W + 'tr'):
        marks = [cell.find(f'{W}tcPr/{W}gridSpan') for cell in row.findall(W + 'tc')]
        values = ['1' if mark is None else mark.get(W + 'val', '1') for mark in marks]
        found.append([int(value) if value.isdecimal() else 1 for value in values])
    return found


@lru_cache(maxsize=64)
def _tables(key):
    with ZipFile(key[0]) as archive:
        body = body_of(archive)
    result, caption = {}, ''
    for block in blocks(body):
        if block.tag == W + 'p':
            caption = plain(block) or caption
        elif block.tag == W + 'tbl':
            name = caption_key(caption)
            name = name if name.startswith('表') else f'未编号表 {len(result) + 1}'
            title = caption if name.startswith('表') else name
            if name in result:
                name += f' ({len(result) + 1})'
            result[name] = dict(title=title, rows=rows(block))
            wide = spans(block)
            if any(count > 1 for row in wide for count in row):
                result[name]['spans'] = wide
            caption = ''
    return result


def tables(path: Path) -> dict:
    return _tables(stamp(path))


@lru_cache(maxsize=512)
def _preview(key, wanted):
    path = Path(key[0])
    with ZipFile(path) as archive:
        items = list(blocks(body_of(archive)))
        for index, block in enumerate(items):
            if block.tag != W + 'p':
                continue
            title = plain(block)
            section = re.match(r'^(S\d+(?:\.\d+)*)(?=\s|[：:。]|$)', title)
            if (caption_key(title) or (section[1] if section else '')) != wanted:
                continue
            item = dict(title=title, version=path.stem[-5:])
            following = items[index + 1:]
            if wanted.startswith('表'):
                table = next((node for node in following if plain(node)), None)
                if table is not None and table.tag == W + 'tbl':
                    item['rows'] = rows(table)
            elif wanted.startswith('图'):
                targets = image_targets(archive)
                for node in [block, *items[max(0, index - 1):index], *following[:1]]:
                    blip = next(node.iter(A + 'blip'), None)
                    if blip is None:
                        continue
                    member = targets.get(blip.get(R + 'embed'))
                    content = image(archive, member) if member else None
                    if content:
                        item['image'] = f'data:{content[1]};base64,' + base64.b64encode(content[0]).decode()
                    break
            else:
                lines = []
                for node in following:
                    line = plain(node) if node.tag == W + 'p' else ''
                    if not line:
                        continue
                    heading = re.match(r'^(S\d+(?:\.\d+)*)\s', line)
                    if heading and not heading[1].startswith(wanted + '.'):
                        break
                    lines.append(line)
                    if len(lines) == 4:
                        break
                item['excerpt'] = '\n'.join(lines)[:600]
            return item
    return None


def preview(path: Path, wanted: str) -> dict | None:
    """按编号（图S1、表S2、S3.1）取一段预览。"""
    return _preview(stamp(path), wanted)


def native_comments(path: Path) -> list[dict]:
    """Word 原生批注：作者、时间、意见、所批原文及其所在段落。"""
    with ZipFile(path) as archive:
        if 'word/comments.xml' not in archive.NameToInfo:
            return []
        notes = parse(archive, 'word/comments.xml')
        body = body_of(archive)
    quotes: dict[str, str] = {}
    context: dict[str, str] = {}
    active: list[str] = []
    for paragraph in body.iter(W + 'p'):
        whole = plain(paragraph)

        def walk(node):
            if node.tag == W + 'commentRangeStart':
                key = node.get(W + 'id')
                active.append(key)
                quotes.setdefault(key, '')
            elif node.tag == W + 'commentRangeEnd':
                if node.get(W + 'id') in active:
                    active.remove(node.get(W + 'id'))
            elif node.tag == W + 'commentReference':
                context.setdefault(node.get(W + 'id'), whole)
            elif node.tag == W + 't':
                for key in active:
                    # 跨段批注只取第一段的部分作为定位原文
                    if context.setdefault(key, whole) == whole:
                        quotes[key] += node.text or ''
            elif node.tag not in (W + 'del', W + 'moveFrom'):
                for child in node:
                    walk(child)

        for child in paragraph:
            walk(child)
    result = []
    for node in notes.iter(W + 'comment'):
        text = '\n'.join(filter(None, (plain(item) for item in node.iter(W + 'p'))))
        if text:
            key = node.get(W + 'id')
            result.append(dict(author=(node.get(W + 'author') or 'Word').strip(), date=node.get(W + 'date') or '',
                               text=text, quote=quotes.get(key, '').strip(), paragraph=context.get(key, '')))
    return result
