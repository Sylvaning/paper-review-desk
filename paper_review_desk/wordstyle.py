"""读取 Word 段落的样式、标题级别与编号、字符格式。

标题识别不依赖样式 ID（中文版 Word 常把“标题 1”存成 "1" 或 "2"），
依次看大纲级别、样式名称；全文没有标题样式时，再按“加粗的编号短段落”推断。
"""
from __future__ import annotations

import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from .ooxml import MATH, W, blocks, parse, plain, stamp

# 样式名 -> 页面排版类别；键一律小写
KINDS = {
    'title': 'title', '标题': 'title', '论文题名': 'title', 'subtitle': 'subtitle', '副标题': 'subtitle',
    'author': 'author', 'authors': 'author', 'affiliation': 'author', '作者与单位': 'author',
    '摘要与关键词标题': 'section-label', 'abstract': 'abstract', '摘要': 'abstract', '摘要正文': 'abstract',
    '论文声明正文': 'abstract', '论文公式': 'equation', 'equation': 'equation', 'mtdisplayequation': 'equation',
    'caption': 'caption', '题注': 'caption', '论文图题': 'caption', '论文表题': 'caption', '论文表注': 'note',
    'bibliography': 'reference', '书目': 'reference', 'endnote bibliography': 'reference',
}
KNOWN = re.compile(
    r'(?:摘\s*要|引\s*言|绪\s*论|前\s*言|材料与方法|方\s*法|结\s*果|讨\s*论|结\s*论|结果与讨论|致\s*谢|参考文献|附\s*录|'
    r'abstract|introduction|related works?|background|(?:materials and )?methods?|methodology|results?|'
    r'results and discussion|discussion|conclusions?|acknowledge?ments?|references|appendix)\s*[:：]?', re.I)
NUMBERED = re.compile(r'(?:第\s*[一二三四五六七八九十\d]+\s*[章节]|[一二三四五六七八九十]+、|S?(\d+(?:\.\d+){0,3})[.、]?\s+)\s*\S')


def value(node, path):
    found = node.find('/'.join(W + part for part in path.split('/'))) if node is not None else None
    return None if found is None else found.get(W + 'val', '1')


def on(flag):
    return flag is not None and flag not in ('0', 'false', 'none')


class Styles:
    """一份文档的样式表、编号定义，以及逐段标题级别。"""

    def __init__(self, archive: ZipFile):
        self.table = {}
        if 'word/styles.xml' in archive.NameToInfo:
            for node in parse(archive, 'word/styles.xml').findall(W + 'style'):
                self.table[node.get(W + 'styleId')] = node
        self.default = next((key for key, node in self.table.items()
                             if node.get(W + 'type') == 'paragraph' and node.get(W + 'default') == '1'), None)
        self.numbers = {}
        if 'word/numbering.xml' in archive.NameToInfo:
            root = parse(archive, 'word/numbering.xml')
            levels = {node.get(W + 'abstractNumId'): {int(level.get(W + 'ilvl')): value(level, 'lvlText') or ''
                      for level in node.findall(W + 'lvl')} for node in root.findall(W + 'abstractNum')}
            self.numbers = {node.get(W + 'numId'): levels.get(value(node, 'abstractNumId'), {})
                            for node in root.findall(W + 'num')}

    def inherited(self, identifier, path):
        for _ in range(12):
            node = self.table.get(identifier)
            if node is None:
                return None
            found = value(node, path)
            if found is not None:
                return found
            identifier = value(node, 'basedOn')
        return None

    def style(self, paragraph):
        return value(paragraph.find(W + 'pPr'), 'pStyle') or self.default

    def setting(self, paragraph, name):
        direct = value(paragraph.find(W + 'pPr'), name)
        return direct if direct is not None else self.inherited(self.style(paragraph), 'pPr/' + name)

    def name(self, identifier):
        return (value(self.table.get(identifier), 'name') or '').strip()

    def level(self, paragraph):
        """样式或大纲给出的标题级别（1 起），没有则为 None。"""
        name = self.name(self.style(paragraph)).lower()
        if name in KINDS or name.startswith('toc'):
            return None
        outline = self.setting(paragraph, 'outlineLvl')
        if outline is not None and outline.isdigit():
            return int(outline) + 1 if int(outline) < 9 else None
        match = re.fullmatch(r'(?:heading|标题)\s*(\d)', name)
        return int(match[1]) if match else None

    def bold(self, paragraph):
        runs = [run for run in paragraph.iter(W + 'r') if any((leaf.text or '').strip() for leaf in run.findall(W + 't'))]
        base = self.inherited(self.style(paragraph), 'rPr/b')
        return bool(runs) and all(on(value(run.find(W + 'rPr'), 'b') if value(run.find(W + 'rPr'), 'b') is not None else base)
                                  for run in runs)

    def headings(self, body) -> dict[int, int]:
        """正文块序号 -> 标题级别。"""
        found, guesses = {}, {}
        for index, block in enumerate(blocks(body)):
            if block.tag != W + 'p':
                continue
            text = plain(block)
            if not text:
                continue
            level = self.level(block)
            if level:
                found[index] = level
            elif len(text) <= 80 and not re.search(r'[。；，;,]$', text) and not found:
                match = NUMBERED.match(text)
                if KNOWN.fullmatch(text) or (match and self.bold(block)):
                    guesses[index] = match[1].count('.') + 1 if match and match[1] else 1
        return found or guesses


def is_contents(styles: Styles, paragraph) -> bool:
    """目录行：只是标题的重复，不参与审阅。"""
    name = styles.name(styles.style(paragraph)).lower()
    return bool(re.match(r'(?:toc|目录)\s*\d', name)) or name == 'table of figures'


@lru_cache(maxsize=128)
def _formats(key):
    with ZipFile(key[0]) as archive:
        styles = Styles(archive)
        body = parse(archive, 'word/document.xml').find(W + 'body')
    headings = styles.headings(body)
    counters = [0] * 9
    result = {}
    for index, paragraph in enumerate(blocks(body)):
        if paragraph.tag != W + 'p':
            continue
        style = styles.style(paragraph)
        kind = KINDS.get(styles.name(style).lower())
        item = {}
        if index in headings:
            kind = 'heading'
            level = headings[index] - 1
            item['level'] = level + 1
            levels = styles.numbers.get(styles.setting(paragraph, 'numPr/numId'), {})
            if level in levels:
                counters[level] += 1
                counters[level + 1:] = [0] * (8 - level)
                label = levels[level]
                for depth in range(level + 1):
                    label = label.replace(f'%{depth + 1}', str(counters[depth]))
                item['number'] = label
        if kind is None:
            indent = None
            node = styles.table.get(style)
            for holder in (paragraph.find(W + 'pPr'), node.find(W + 'pPr') if node is not None else None):
                found = holder.find(W + 'ind') if holder is not None else None
                if found is not None:
                    indent = found.get(W + 'firstLineChars') or found.get(W + 'firstLine')
                    break
            kind = 'prose' if indent not in (None, '0') else 'flush'
        item['kind'] = kind
        text, runs = '', []

        def walk(node):
            nonlocal text
            if node.tag in (MATH + 'oMath', MATH + 'oMathPara', W + 'del', W + 'moveFrom', W + 'pPr'):
                return
            if node.tag != W + 'r':
                for child in node:
                    walk(child)
                return
            part = ''.join(''.join((leaf.text or '').split()) for leaf in node.findall(W + 't'))
            if not part:
                return
            marks = node.find(W + 'rPr')
            character = value(marks, 'rStyle')

            def mark(name, base):
                direct = value(marks, name)
                if direct is None:
                    direct = styles.inherited(character, 'rPr/' + name)
                if direct is None and base:
                    direct = styles.inherited(style, 'rPr/' + name)
                return direct

            flags = ('b' if on(mark('b', kind in ('caption', 'note'))) else '') + ('i' if on(mark('i', False)) else '')
            if value(marks, 'vertAlign') is None and styles.inherited(character, 'rPr/vertAlign') == 'superscript':
                flags += 's'
            if flags and kind not in ('heading', 'title', 'section-label'):
                if runs and runs[-1][1] == len(text) and runs[-1][2] == flags:
                    runs[-1][1] += len(part)
                else:
                    runs.append([len(text), len(text) + len(part), flags])
            text += part

        walk(paragraph)
        if text:
            if runs:
                item['runs'] = runs
            result.setdefault(text, item)
    return result


def formats(paths: list[Path]) -> dict:
    """按段落文字（去空白、不含公式）索引；同一文字以较新版本的格式为准。"""
    merged = {}
    for path in paths:
        merged.update(_formats(stamp(path)))
    return merged


@lru_cache(maxsize=32)
def _outline(key):
    with ZipFile(key[0]) as archive:
        styles = Styles(archive)
        body = parse(archive, 'word/document.xml').find(W + 'body')
    headings = styles.headings(body)
    return [(headings[index], plain(block)) for index, block in enumerate(blocks(body)) if index in headings]


def headline(data: bytes) -> str:
    """稿件里的论文题目：使用标题样式的段落，或文首居中、加粗的一行；认不准时为空。"""
    with ZipFile(BytesIO(data)) as archive:
        styles = Styles(archive)
        body = parse(archive, 'word/document.xml').find(W + 'body')
    first = [block for block in blocks(body) if block.tag == W + 'p' and plain(block)][:10]
    for block in first:
        if KINDS.get(styles.name(styles.style(block)).lower()) == 'title':
            return plain(block)
    if first:
        text = plain(first[0])
        if 5 < len(text) <= 160 and not KNOWN.fullmatch(text) and not re.search(r'[:：。；;，,]', text[-1]) \
                and (styles.bold(first[0]) or styles.setting(first[0], 'jc') == 'center'):
            return text
    return ''


def outline(path: Path) -> list[tuple[int, str]]:
    return _outline(stamp(path))
