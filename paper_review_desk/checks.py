"""投稿前检查：编号、引用、遗留标记等机械性问题。只报告，不改文件。"""
from __future__ import annotations

import re
from pathlib import Path
from zipfile import ZipFile

from . import wordread
from .ooxml import A, MATH, W, blocks, plain
from .wordstyle import Styles, is_contents

LEFTOVER = re.compile(r'待补充|待确认|TODO|TBD|XXX+|\?\?+|？？+|错误[!！]\s*未找到引用源|Error! Reference source not found|Lorem ipsum', re.I)
MENTION = re.compile(r'(图|表|Figs?\.?|Figures?|Tables?)\s*(S?\d+)(?:\s*[（(]?[a-z][）)]?(?![A-Za-z]))?((?:\s*(?:[、,，和及与]|and|&|[-–—~～至到])\s*(?:\1)?\s*S?\d+(?![\d.]*\s*(?:%|例|个|mm|cm|Pa|s\b)))*)', re.I)
CITATION = re.compile(r'\[(\d{1,3}(?:\s*[,，;；\-–—]\s*\d{1,3})*)\]')
ABBREVIATION = re.compile(r'[（(]\s*(?:[A-Za-z][A-Za-z\s\-/]{3,80}?[,，;；]\s*)?([A-Z][A-Za-z\-]*[A-Z][A-Za-z0-9\-]*)\s*[）)]')


def expand(first: str, rest: str) -> set[str]:
    """'S1' + '–S3、S5' -> {S1, S2, S3, S5}"""
    found, previous = {first.upper()}, first.upper()
    for joiner, number in re.findall(r'(、|,|，|和|及|与|and|&|-|–|—|~|～|至|到)\s*(?:图|表)?\s*(S?\d+)', rest, re.I):
        number = number.upper()
        if joiner in '-–—~～至到':
            low, high = int(previous.lstrip('S')), int(number.lstrip('S'))
            if 0 < high - low < 60:
                found |= {('S' if previous.startswith('S') else '') + str(value) for value in range(low, high + 1)}
        found.add(number)
        previous = number
    return found


class Content:
    """一份稿件的检查所需内容。"""

    def __init__(self, path: Path):
        self.path = path
        with ZipFile(path) as archive:
            styles = Styles(archive)
            body = wordread.body_of(archive)
            self.native = len(wordread.native_comments(path))
        items = list(blocks(body))
        headings = styles.headings(body)
        self.headings = len(headings)
        self.tracked = sum(1 for tag in ('ins', 'del', 'moveFrom') for node in body.iter(W + tag)
                           if any(True for _ in node.iter(W + 'r')))
        self.pictures = sum(1 for _ in body.iter(A + 'blip'))
        self.formulas = sum(1 for _ in body.iter(MATH + 'oMath'))
        self.captions: dict[str, list[str]] = {}
        self.paragraphs: list[str] = []
        self.references: list[str] = []
        self.words = ''
        listing = False
        for index, block in enumerate(items):
            if block.tag == W + 'p' and is_contents(styles, block):
                continue
            text = plain(block)
            if not text:
                continue
            if block.tag == W + 'tbl':
                self.paragraphs.extend(cell for row in wordread.rows(block) for cell in row if cell)
                continue
            if wordread.REFERENCES.fullmatch(text):
                listing = True
                continue
            if listing and index in headings:
                listing = False
            if listing:
                self.references.append(text)
                continue
            key = wordread.caption_key(text)
            if key:
                self.captions.setdefault(key, []).append(text)
            self.paragraphs.append(text)
            self.words += text + '\n'

    @property
    def mentions(self) -> dict[str, str]:
        found = {}
        for text in self.paragraphs:
            own = wordread.caption_key(text)
            for kind, first, rest in MENTION.findall(text):
                letter = '表' if kind.lower().startswith(('表', 'tab')) else '图'
                for number in expand(first, rest):
                    if letter + number != own:
                        found.setdefault(letter + number, text)
        return found

    def length(self) -> dict:
        return dict(chinese=len(re.findall(r'[\u3400-\u9fff]', self.words)),
                    words=len(re.findall(r"[A-Za-z][A-Za-z'\-]*", self.words)))


def snippet(text: str, around: str = '') -> str:
    place = max(0, text.find(around) - 20) if around else 0
    return ('…' if place else '') + text[place:place + 80] + ('…' if len(text) > place + 80 else '')


def examine(content: Content, others: dict[str, Content], main: bool) -> list[dict]:
    """others：同一论文的其他文件（名称 -> 内容），用于核对跨文件引用。"""
    issues = []

    def add(level, title, detail='', quote=''):
        issues.append(dict(level=level, title=title, detail=detail, quote=quote[:200]))

    for text in content.paragraphs:
        match = LEFTOVER.search(text)
        if match:
            add('error', f'遗留标记“{match[0]}”', snippet(text, match[0]), text)
    if content.tracked:
        add('error', f'还有 {content.tracked} 处未接受的修订', '投稿前请在 Word 中接受或拒绝全部修订')
    if content.native:
        add('warning', f'文件中还有 {content.native} 条 Word 批注', '投稿前请删除')

    mentions = content.mentions
    elsewhere = {key for other in others.values() for key in other.captions}
    cited_elsewhere = {key for other in others.values() for key in other.mentions}
    for key, texts in content.captions.items():
        if len(texts) > 1:
            add('error', f'{key} 的题注出现 {len(texts)} 次', '；'.join(snippet(text) for text in texts[:3]), texts[1])
        if key not in mentions and key not in cited_elsewhere:
            add('warning', f'{key} 没有在文中引用', snippet(texts[0]), texts[0])
    for key, text in mentions.items():
        if key in content.captions or key in elsewhere:
            continue
        if key[1:].startswith('S') and main and not others:
            add('info', f'引用了 {key}，但还没有导入补充文件', snippet(text), text)
        else:
            add('error', f'引用了 {key}，但找不到对应题注', snippet(text), text)
    for letter in '图表':
        for prefix in ('', 'S'):
            numbers = sorted({int(match[1]) for key in content.captions if (match := re.fullmatch(letter + prefix + r'(\d+)', key))})
            if not numbers:
                continue
            start = numbers[0] if prefix else 1
            missing = sorted(set(range(start, numbers[-1] + 1)) - set(numbers))
            if missing:
                add('error', f'{letter}编号不连续', '缺少 ' + '、'.join(f'{letter}{prefix}{number}' for number in missing[:20]))

    cited, where = set(), {}
    for text in content.paragraphs:
        for group in CITATION.findall(text):
            numbers = re.split(r'\s*([,，;；\-–—])\s*', group)
            previous = None
            for index in range(0, len(numbers), 2):
                number = int(numbers[index])
                span = range(previous + 1, number + 1) if index and numbers[index - 1] in '-–—' and previous < number else (number,)
                for item in span:
                    cited.add(item)
                    where.setdefault(item, text)
                previous = number
    total = len(content.references)
    if cited and total:
        beyond = sorted(number for number in cited if number > total or number < 1)
        if beyond:
            add('error', '引用编号超出参考文献数量',
                f'文献共 {total} 条，文中引用了 ' + '、'.join(f'[{number}]' for number in beyond[:20]), where[beyond[0]])
        unused = sorted(set(range(1, total + 1)) - cited)
        if unused:
            add('warning', f'{len(unused)} 条参考文献没有在文中引用', '、'.join(f'[{number}]' for number in unused[:30]))

    defined: dict[str, list[str]] = {}
    for text in content.paragraphs:
        for name in ABBREVIATION.findall(text):
            if 2 <= len(name) <= 12:
                defined.setdefault(name, []).append(text)
    whole = '\n'.join(content.paragraphs)
    for name, texts in defined.items():
        uses = len(re.findall(rf'(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])', whole))
        if uses == 1:
            add('info', f'缩写 {name} 定义后没有再使用', snippet(texts[0], name), texts[0])
    if not content.headings:
        add('info', '没有识别到标题', '在 Word 中使用“标题 1”“标题 2”样式后，页面会按章节分开显示')
    order = {'error': 0, 'warning': 1, 'info': 2}
    return sorted(issues, key=lambda item: order[item['level']])


def report(paper) -> list[dict]:
    contents = {}
    for item in paper.documents:
        history = item.versions()
        if history:
            contents[item.id] = (item, history[-1], Content(history[-1]))
    result = []
    for identifier, (item, path, content) in contents.items():
        others = {key: value[2] for key, value in contents.items() if key != identifier}
        result.append(dict(id=identifier, name=item.name, version=path.stem[-5:], **content.length(),
                           figures=sum(key.startswith('图') for key in content.captions),
                           tables=sum(key.startswith('表') for key in content.captions),
                           references=len(content.references), pending=len(item.pending()),
                           issues=examine(content, others, item.kind == 'main')))
    return result
