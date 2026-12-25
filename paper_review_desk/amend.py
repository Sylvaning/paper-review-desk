"""作者在审阅页上直接修改：逐段给出可改的内容，把若干处改动一次写成新版。

“块”是正文中依次排列的段落和表格，与审阅页显示的次序一致。Word 稿可改段内文字、单元格，可增删段落；
公式、图片、交叉引用保持原样。Markdown 稿改的是源文件中对应的几行。
"""
from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher
from io import BytesIO
from xml.dom.minidom import parseString
from zipfile import ZipFile

from . import engine, markdown, wordedit
from .ooxml import MATH, W, blocks, plain, read_xml, validate
from .wordread import body_of, caption_key
from .wordstyle import Styles, is_contents

NS = {'w': W[1:-1]}
FORMATS = {'superscript': 'sup', 'subscript': 'sub'}


def _children(parent, depth=0):
    """与 ooxml.blocks 次序相同的 minidom 节点。"""
    for node in parent.childNodes:
        if node.nodeType != 1:
            continue
        if node.tagName == 'w:sdt':
            content = next((child for child in node.childNodes if getattr(child, 'tagName', '') == 'w:sdtContent'), None)
            if content is not None and depth < 16:
                yield from _children(content, depth + 1)
        else:
            yield node


def _named(node, *names):
    return [child for child in node.childNodes if getattr(child, 'tagName', '') in names]


def _format(node) -> str:
    """片段的显示格式，只用于在编辑框里看起来与正文一致。"""
    found = []
    for properties in _named(node.parentNode, 'w:rPr'):
        for item in _named(properties, 'w:vertAlign', 'w:b', 'w:i'):
            value = item.getAttribute('w:val')
            found.append(FORMATS.get(value, '') if item.tagName == 'w:vertAlign' else item.tagName[2:] if value not in ('0', 'false', 'off') else '')
    return ' '.join(filter(None, found))


def _fields(parts):
    """相邻的可改片段合为一栏，栏与栏之间是固定内容。返回 [[片段…] 或 固定文字]。"""
    result = []
    for part in parts:
        if part[0] is None:
            result.append(part[1])
        elif result and isinstance(result[-1], list):
            result[-1].append(part)
        else:
            result.append([part])
    return result


def _show(parts) -> list:
    return [item if isinstance(item, str) else [[part[1], _format(part[2])] for part in item] for item in _fields(parts)]


def _rewrite(parts, new) -> None:
    """只动改了的字，其余保持原来的格式片段。

    new 为整栏文字；编辑框里各格式片段完好时为逐片段的文字，这样新加的字沿用输入处的格式。
    """
    if isinstance(new, list) and len(new) == len(parts) and all(isinstance(text, str) for text in new):
        for part, text in zip(parts, new):
            if text != part[1]:
                wordedit._put(part[2], text)
        return
    if not isinstance(new, str) or re.search(r'[\x00-\x1f]', new):
        raise ValueError('段内不能换行')
    texts, scripts = [part[1] for part in parts], [bool(re.search('su[bp]', _format(part[2]))) for part in parts]
    old, starts, offset = ''.join(texts), [], 0
    for text in texts:
        starts.append(offset)
        offset += len(text)
    for kind, i, j, p, q in reversed(SequenceMatcher(None, old, new, autojunk=False).get_opcodes()):
        if kind == 'equal':
            continue
        if i == j:
            near = [k for k, text in enumerate(texts) if starts[k] <= i <= starts[k] + len(parts[k][1])]
            chosen = next((k for k in near if not scripts[k]), near[0])
        else:
            chosen = next(k for k in range(len(parts)) if starts[k] <= i < starts[k] + len(parts[k][1]))
        for k in range(len(parts)):
            left, right = max(i, starts[k]) - starts[k], min(j, starts[k] + len(parts[k][1])) - starts[k]
            if k == chosen:
                texts[k] = texts[k][:left] + new[p:q] + texts[k][max(left, right):]
            elif right > left:
                texts[k] = texts[k][:left] + texts[k][right:]
    for part, text in zip(parts, texts):
        if text != part[1]:
            wordedit._put(part[2], text)


class Word:
    form = 'word'

    def __init__(self, data: bytes):
        self.data = data
        with ZipFile(BytesIO(data)) as archive:
            self.styles = Styles(archive)
            body = body_of(archive)
            self.tree = parseString(read_xml(archive, wordedit.PART))
        self.parts = {id(node): parts for node, parts in wordedit._paragraphs(self.tree)}
        self.elements = list(blocks(body))
        self.headings = self.styles.headings(body)
        root = next(iter(self.tree.getElementsByTagName('w:body')), None)
        self.nodes = list(_children(root)) if root is not None else []
        if len(self.nodes) != len(self.elements):
            raise ValueError('文档使用了少见的结构，不能在网页中直接修改')

    def cell(self, index: int, row: int, column: int):
        cells = _named(_named(self.nodes[index], 'w:tr')[row], 'w:tc')
        return cells[column]

    def _cell(self, node):
        """单元格内容；有多段文字时不能在网页中改，返回 None。"""
        found = [self.parts[id(item)] for item in node.getElementsByTagName('w:p') if id(item) in self.parts]
        return None if len(found) > 1 else _show(found[0]) if found else []

    def list(self) -> list[dict]:
        found = []
        for index, element in enumerate(self.elements):
            if element.tag == W + 'tbl':
                rows = [(number, _named(row, 'w:tc')) for number, row in enumerate(_named(self.nodes[index], 'w:tr'))]
                texts = [[plain(cell) for cell in row.findall(W + 'tc')] for row in element.findall(W + 'tr')]
                cells = [dict(row=number, cells=[self._cell(cell) for cell in row]) for number, row in rows if any(texts[number])]
                if cells:
                    found.append(dict(id=str(index), text=''.join(map(''.join, texts)), table=cells, fixed=['delete']))
            elif element.tag in (W + 'p', MATH + 'oMathPara'):
                text = engine.scan_project._extract_docx_para_text(element, NS)
                if not text or element.tag == W + 'p' and is_contents(self.styles, element):
                    continue
                found.append(dict(id=str(index), text=text, parts=_show(self.parts.get(id(self.nodes[index]), [])),
                                  fixed=['delete'] if self.kept(self.nodes[index]) else []))
        return found

    def kept(self, node) -> str:
        """删除这一段会损坏文档时，说明原因。"""
        inside = [item for item in node.getElementsByTagName('*')]
        names = {item.tagName for item in inside}
        if node.tagName != 'w:p' or names & {'w:drawing', 'w:pict', 'w:object', 'w:sectPr'}:
            return '这里含有图片、对象或分节，请在 Word 中删除'
        kinds = [item.getAttribute('w:fldCharType') for item in inside if item.tagName == 'w:fldChar']
        if kinds.count('begin') != kinds.count('end'):
            return '这里是一组自动生成内容的一部分，请在 Word 中删除'
        for name in ('bookmark', 'commentRange', 'permission'):
            pairs = [sorted(item.getAttribute('w:id') for item in inside if item.tagName == f'w:{name}{end}') for end in ('Start', 'End')]
            if pairs[0] != pairs[1]:
                return '这里有跨段的书签或批注，请在 Word 中删除'
        marks = {item.getAttribute('w:name') for item in inside if item.tagName == 'w:bookmarkStart'}
        codes = ' '.join(item.firstChild.data for item in self.tree.getElementsByTagName('w:instrText') if item.firstChild)
        if marks & set(codes.split()):
            return '别处的交叉引用指向这一段，请在 Word 中删除'
        return ''

    def model(self, index: int):
        """新段落沿用哪一段的格式：先看本段，再往后、往前找一段普通正文。"""
        def usable(k):
            element = self.elements[k]
            return element.tag == W + 'p' and k not in self.headings and self.parts.get(id(self.nodes[k])) and not caption_key(plain(element)) \
                and len(plain(element)) >= 20 and element.find(f'.//{MATH}oMathPara') is None and not is_contents(self.styles, element)
        order = [index, *range(index + 1, len(self.nodes)), *range(index - 1, -1, -1)]
        return self.nodes[next((k for k in order if usable(k)), index)]

    def paragraph(self, text: str, model):
        fresh = self.tree.createElement('w:p')
        for properties in _named(model, 'w:pPr')[:1]:
            copy = properties.cloneNode(True)
            for child in _named(copy, 'w:sectPr', 'w:rPr', 'w:pPrChange'):
                copy.removeChild(child)
            fresh.appendChild(copy)
        runs = [part[2].parentNode for part in sorted(self.parts.get(id(model), []), key=lambda part: -len(part[1])) if part[0]]
        self.write(fresh, text, runs[0] if runs else None)
        return fresh

    def write(self, paragraph, text: str, like=None) -> None:
        run = self.tree.createElement('w:r')
        for properties in _named(like, 'w:rPr')[:1] if like is not None else []:
            copy = properties.cloneNode(True)
            for child in _named(copy, 'w:vertAlign', 'w:rPrChange'):
                copy.removeChild(child)
            run.appendChild(copy)
        leaf = self.tree.createElement('w:t')
        run.appendChild(leaf)
        wordedit._put(leaf, text)
        paragraph.appendChild(run)

    def fill(self, parts, values) -> None:
        fields = [item for item in _fields(parts) if isinstance(item, list)]
        if not isinstance(values, list) or len(values) != len(fields):
            raise ValueError('修改的位置对不上，请刷新后重试')
        for field, value in zip(fields, values):
            _rewrite(field, value)

    def apply(self, edits: dict) -> bytes:
        inserted, removed = [], []
        for key, edit in edits.items():
            index = int(key)
            node = self.nodes[index]
            if 'text' in edit:
                self.fill(self.parts.get(id(node), []), edit['text'])
            for place, value in (edit.get('cells') or {}).items():
                cell = self.cell(index, *map(int, place.split(',')))
                texts = [item for item in cell.getElementsByTagName('w:p') if id(item) in self.parts]
                if len(texts) > 1:
                    raise ValueError('这个单元格里有多段文字，请在 Word 中修改')
                if texts:
                    self.fill(self.parts[id(texts[0])], value)
                elif isinstance(value, list) and len(value) == 1 and _named(cell, 'w:p'):
                    like = next((part[2].parentNode for item in self.nodes[index].getElementsByTagName('w:p') for part in reversed(self.parts.get(id(item), [])) if part[0]), None)
                    self.write(_named(cell, 'w:p')[0], ''.join(value[0]), like)
            if edit.get('after'):
                lines = [line.strip() for line in str(edit['after']).split('\n') if line.strip()]
                inserted.append((node, [self.paragraph(line, self.model(index)) for line in lines]))
            if edit.get('gone'):
                if reason := self.kept(node):
                    raise ValueError(reason)
                removed.append(node)
        for node, fresh in inserted:
            for item in reversed(fresh):
                node.parentNode.insertBefore(item, node.nextSibling)
        for node in removed:
            node.parentNode.removeChild(node)
        with ZipFile(BytesIO(self.data)) as source:
            return wordedit._write(source, {wordedit.PART: self.tree.toxml(encoding='UTF-8', standalone=True)})


class Source:
    form = 'markdown'

    def __init__(self, text: str, word: bytes):
        self.lines = text.split('\n')
        self.items = []
        for item in markdown.parse(text):
            self.items += [item] * (sum(bool(line.strip()) for line in item['text'].split('\n')) if item['kind'] == 'code' else 1)
        with ZipFile(BytesIO(word)) as archive:
            self.elements = [block for block in blocks(body_of(archive)) if block.tag in (W + 'p', W + 'tbl')]
        if len(self.items) != len(self.elements):
            raise ValueError('这一版的 Word 不是由当前的 Markdown 生成的，请改用“继续写作”')

    @staticmethod
    def key(item) -> str:
        return f'{item["line"]}-{item["end"]}'

    def list(self) -> list[dict]:
        found = []
        for item, element in zip(self.items, self.elements):
            source = '\n'.join(self.lines[item['line']:item['end']])
            block = dict(id=self.key(item), source=source, fixed=['after'] if item.get('front') else [])
            if element.tag == W + 'tbl':
                block['text'] = ''.join(plain(cell) for cell in element.iter(W + 'tc'))
                block['table'] = [dict(row=number, cells=[[[[cell, '']]] for cell in row]) for number, row in enumerate(item['rows']) if any(row)]
            else:
                block['text'] = engine.scan_project._extract_docx_para_text(element, NS)
            if block['text']:
                found.append(block)
        return found

    def apply(self, edits: dict) -> str:
        items = {self.key(item): item for item in self.items}
        changes = []
        for key, edit in edits.items():
            item = items[key]
            for place, value in (edit.get('cells') or {}).items():
                row, column = map(int, place.split(','))
                if not isinstance(value, list) or len(value) != 1 or '\n' in str(value[0]) or item['kind'] != 'table':
                    raise ValueError('单元格中不能换行')
                line = item['line'] + (row + 1 if row else 0)
                cells = markdown.cells(self.lines[line])
                cells += [''] * (column + 1 - len(cells))
                cells[column] = str(value[0]).strip()
                self.lines[line] = '| ' + ' | '.join(map(self.escape, cells)) + ' |'
            changes.append((item['line'], item['end'], edit))
        for line, end, edit in sorted(changes, key=lambda change: change[0], reverse=True):
            kept = [] if edit.get('gone') else str(edit['text']).split('\n') if 'text' in edit else self.lines[line:end]
            after = ['', *str(edit['after']).strip('\n').split('\n')] if str(edit.get('after') or '').strip() else []
            # 后面紧跟着其他内容时补空行，免得连成一段
            if after and end < len(self.lines) and self.lines[end].strip():
                after.append('')
            self.lines[line:end] = kept + after
        return '\n'.join(self.lines)

    @staticmethod
    def escape(cell: str) -> str:
        parts = re.split(r'(\$[^$]*\$)', cell)
        return ''.join(part if number % 2 else re.sub(r'(?<!\\)\|', r'\\|', part) for number, part in enumerate(parts))


def _open(document):
    history = document.versions()
    if not history:
        raise ValueError('这份文件还没有任何版本')
    path, source = history[-1], document.source(history[-1])
    word = path.read_bytes()
    raw = source.read_bytes() if source else word
    return path, hashlib.sha256(word + (raw if source else b'')).hexdigest()[:24], Source(markdown.decode(raw), word) if source else Word(word)


def passages(document) -> dict:
    """审阅页上每一块的可改内容。draft 为真表示写作页还有没存为新版的草稿。"""
    path, seal, content = _open(document)
    draft = document.draft() if content.form == 'markdown' else None
    return dict(base=path.name, seal=seal, form=content.form, blocks=content.list(),
                draft=bool(draft and draft['text'] != '\n'.join(content.lines)))


def apply(document, seal: str, edits: dict):
    """把各处改动写成下一版。seal 是读取时的内容标识，稿件已变时拒绝。"""
    if not isinstance(edits, dict) or not edits or not all(isinstance(edit, dict) for edit in edits.values()):
        raise ValueError('没有修改内容')
    path, now, content = _open(document)
    if now != seal:
        raise ValueError('稿件已有更新的内容，请刷新后再改')
    try:
        made = content.apply(edits)
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise ValueError('修改的位置对不上，请刷新后重试') from error
    if content.form == 'markdown':
        return document.add_markdown(made, path.name)
    validate(made)
    return document.add(made, path.name)
