"""写出新的 .docx：段内文字修订、加入 Word 原生批注。

用 minidom 改写，保留 Word 需要的命名空间前缀；未改动的部件逐字节复制。
"""
from __future__ import annotations

import re
from io import BytesIO
from xml.dom.minidom import parseString
from zipfile import ZIP_DEFLATED, ZipFile

from .ooxml import DocxError, read_xml

PART = 'word/document.xml'
WNS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
AUTHOR = 'Paper Review Desk'


def _write(source, replaced: dict[str, bytes]) -> bytes:
    output = BytesIO()
    with ZipFile(output, 'w', ZIP_DEFLATED) as target:
        for entry in source.infolist():
            target.writestr(entry, replaced.pop(entry.filename, None) or source.read(entry), compress_type=entry.compress_type)
        for name, data in replaced.items():
            target.writestr(name, data)
    return output.getvalue()


def _paragraphs(tree):
    """依次给出 (段落, 片段)；片段为 [位置键或 None, 文字, 文字节点]，公式、图片、域和制表符没有位置键。"""
    fields = number = 0
    for paragraph in tree.getElementsByTagName('w:p'):
        parts = []
        for node in paragraph.getElementsByTagName('*'):
            if node.tagName == 'w:fldChar':
                kind = node.getAttribute('w:fldCharType')
                fields += (kind == 'begin') - (kind == 'end')
            if node.tagName in ('m:oMath', 'w:drawing', 'w:br', 'w:tab'):
                parts.append([None, {'m:oMath': '〔公式〕', 'w:drawing': '〔图〕', 'w:br': '\n', 'w:tab': '\t'}[node.tagName], None])
            if node.tagName != 'w:t' or not node.firstChild:
                continue
            key = f'{number}:{len(parts)}' if not fields and node.parentNode.parentNode is paragraph else None
            parts.append([key, node.firstChild.data, node])
        if parts:
            number += 1
            yield paragraph, parts


def _put(node, text):
    if not isinstance(text, str) or any(ord(char) < 32 for char in text):
        raise ValueError('仅支持段内纯文本')
    if not node.firstChild:
        node.appendChild(node.ownerDocument.createTextNode(''))
    node.firstChild.data = text
    node.setAttribute('xml:space', 'preserve')


def document(data: bytes, edits=None):
    """返回 (可编辑段落, 新文件字节)。edits 为 {位置键: 新文字}。"""
    edits = dict(edits or {})
    rows = []
    with ZipFile(BytesIO(data)) as source:
        tree = parseString(read_xml(source, PART))
        for _, parts in _paragraphs(tree):
            for part in parts:
                if part[0] in edits:
                    part[1] = edits.pop(part[0])
                    _put(part[2], part[1])
            rows.append([part[:2] for part in parts])
        if edits:
            raise ValueError('文本位置已变化')
        if not rows:
            raise ValueError('未找到正文')
        xml = tree.toxml(encoding='UTF-8', standalone=True)
        tree.unlink()
        return rows, _write(source, {PART: xml})


def _squash(text):
    return re.sub(r'\s+', '', text)


def _leaves(paragraph):
    """段落中可标注的文字节点；不进入文本框、已删除内容。"""
    found = []

    def walk(node):
        for child in node.childNodes:
            name = getattr(child, 'tagName', '')
            if name in ('w:del', 'w:moveFrom', 'w:drawing', 'w:pict', 'mc:AlternateContent', 'w:pPr', 'm:oMath', 'm:oMathPara'):
                continue
            if name == 'w:t' and child.firstChild:
                found.append(child)
            elif child.nodeType == 1:
                walk(child)

    walk(paragraph)
    return found


def _split(leaf, offset):
    """在 offset 处把所在 run 分成两段，返回后一段的文字节点；不能分时返回 None。"""
    run, text = leaf.parentNode, leaf.firstChild.data
    if not 0 < offset < len(text):
        return None
    content = [node for node in run.childNodes if getattr(node, 'tagName', '') not in ('', 'w:rPr')]
    if run.tagName != 'w:r' or content != [leaf]:
        return None
    tail = run.cloneNode(True)
    second = next(node for node in tail.childNodes if getattr(node, 'tagName', '') == 'w:t')
    leaf.firstChild.data, second.firstChild.data = text[:offset], text[offset:]
    for node in (leaf, second):
        node.setAttribute('xml:space', 'preserve')
    run.parentNode.insertBefore(tail, run.nextSibling)
    return second


def _locate(leaves, quote):
    """在忽略空白的文字中找引文，返回 (起始节点, 起始偏移, 末节点, 末偏移)。"""
    places = [(leaf, index) for leaf in leaves for index, char in enumerate(leaf.firstChild.data) if not char.isspace()]
    text = ''.join(leaf.firstChild.data[index] for leaf, index in places)
    start = text.find(quote)
    if start < 0 or not quote:
        return None
    first, last = places[start], places[start + len(quote) - 1]
    return first[0], first[1], last[0], last[1] + 1


def with_comments(data: bytes, comments: list[dict]) -> tuple[bytes, int]:
    """把批注写成 Word 原生批注。

    每项含 quote（可空）、text、date、author。找不到引文的批注挂在首段，并在正文中附上原引文。
    返回 (文件字节, 未能定位的条数)。
    """
    with ZipFile(BytesIO(data)) as source:
        tree = parseString(read_xml(source, PART))
        root = tree.documentElement
        if root.tagName != 'w:document' or root.getAttribute('xmlns:w') != WNS:
            raise DocxError('文档使用了少见的 XML 前缀，无法写入批注；请在 Word 中另存一次后重试')
        names = source.namelist()
        existing = 'word/comments.xml' in names
        notes = parseString(read_xml(source, 'word/comments.xml') if existing else
                            f'<w:comments xmlns:w="{WNS}"/>'.encode())
        if notes.documentElement.tagName != 'w:comments':
            raise DocxError('原有 Word 批注的格式无法识别')
        used = [int(node.getAttribute('w:id')) for node in notes.getElementsByTagName('w:comment')
                if node.getAttribute('w:id').isdigit()]
        number = max(used, default=-1) + 1
        paragraphs = [node for node in tree.getElementsByTagName('w:p') if _leaves(node)]
        if not paragraphs:
            raise DocxError('未找到可批注的正文')
        lost = 0

        def element(owner, tag, **attributes):
            node = owner.createElement(tag)
            for key, content in attributes.items():
                node.setAttribute('w:' + key, content)
            return node

        for item in comments:
            quote = _squash(item.get('quote') or '')
            home = place = None
            for paragraph in paragraphs if quote else ():
                place = _locate(_leaves(paragraph), quote)
                if place:
                    home = paragraph
                    break
            text = item['text']
            if not home:
                home = paragraphs[0]
                leaves = _leaves(home)
                place = (leaves[0], 0, leaves[-1], len(leaves[-1].firstChild.data))
                if quote:
                    lost += 1
                    text += f'\n（未在当前稿中找到原文：“{item["quote"][:200]}”）'
            first, start, last, end = place
            _split(last, end)
            tail = _split(first, start)
            if tail is not None:
                if last is first:
                    last = tail
                first = tail

            def anchor(leaf):
                node = leaf.parentNode
                while node.parentNode is not home:
                    node = node.parentNode
                return node

            begin, finish = anchor(first), anchor(last)
            home.insertBefore(element(tree, 'w:commentRangeStart', id=str(number)), begin)
            close = element(tree, 'w:commentRangeEnd', id=str(number))
            home.insertBefore(close, finish.nextSibling)
            mark = tree.createElement('w:r')
            mark.appendChild(element(tree, 'w:commentReference', id=str(number)))
            home.insertBefore(mark, close.nextSibling)

            attributes = dict(id=str(number), author=item.get('author') or AUTHOR, initials='PRD')
            if re.match(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', item.get('date') or ''):
                attributes['date'] = item['date'][:19] + 'Z'
            note = element(notes, 'w:comment', **attributes)
            for line in text.split('\n'):
                paragraph = notes.createElement('w:p')
                run = notes.createElement('w:r')
                leaf = notes.createElement('w:t')
                leaf.setAttribute('xml:space', 'preserve')
                leaf.appendChild(notes.createTextNode(''.join(char for char in line if char == '\t' or ord(char) >= 32)))
                run.appendChild(leaf)
                paragraph.appendChild(run)
                note.appendChild(paragraph)
            notes.documentElement.appendChild(note)
            number += 1

        replaced = {PART: tree.toxml(encoding='UTF-8', standalone=True),
                    'word/comments.xml': notes.toxml(encoding='UTF-8', standalone=True)}
        if not existing:
            rels = parseString(read_xml(source, 'word/_rels/document.xml.rels'))
            ids = {node.getAttribute('Id') for node in rels.getElementsByTagName('Relationship')}
            link = rels.createElement('Relationship')
            link.setAttribute('Id', next(f'rIdDesk{n}' for n in range(len(ids) + 1) if f'rIdDesk{n}' not in ids))
            link.setAttribute('Type', 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments')
            link.setAttribute('Target', 'comments.xml')
            rels.documentElement.appendChild(link)
            replaced['word/_rels/document.xml.rels'] = rels.toxml(encoding='UTF-8', standalone=True)
            types = parseString(read_xml(source, '[Content_Types].xml'))
            override = types.createElement('Override')
            override.setAttribute('PartName', '/word/comments.xml')
            override.setAttribute('ContentType', 'application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml')
            types.documentElement.appendChild(override)
            replaced['[Content_Types].xml'] = types.toxml(encoding='UTF-8', standalone=True)
        return _write(source, replaced), lost
