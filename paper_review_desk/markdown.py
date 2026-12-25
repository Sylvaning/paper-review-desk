"""Markdown 论文 -> Word 稿件与网页预览。两种输出共用同一次解析，所以预览与保存结果一致。

支持标题、段落、列表、表格、图片与题注、行内与独立公式、代码、引用、脚注和文首信息。
"""
from __future__ import annotations

import html
import re
import struct
from io import BytesIO
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from . import texmath
from .ooxml import MAX_IMAGE

MAX_TEXT = 4 * 1024 * 1024
TEX = 'urn:paper-review-desk:tex'
IMAGE = re.compile(r'!\[((?:\\.|[^\]\\])*)\]\(\s*(<[^>]+>|(?:[^()\s]|\([^()\s]*\))+)(?:\s+["\'](.*?)["\'])?\s*\)(?:\{[^}]*\})?')
CAPTION = re.compile(r'^(图|表|Fig(?:ure)?\.?|Table)\s*S?\d+(?:[.\-–]\d+)*[a-z]?(?=\s|[：:。.|]|$)', re.I)
FILENAME = re.compile(r'(?:image|img|figure|图片|截图)?[\s\d_-]*|[^\s]+\.(?:png|jpe?g|gif|webp|svg|bmp|tiff?|pdf|eps)', re.I)
ITEM = re.compile(r'^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$')
RULE = re.compile(r'^\s{0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$')
DIVIDER = re.compile(r'^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$')
NUMBER = re.compile(r'\\tag\*?\{([^{}]+)\}|\\label\{[^{}]*\}')
CJK = re.compile(r'[\u3000-\u30ff\u3400-\u9fff\uff00-\uffef]')


class MarkdownError(ValueError):
    pass


def decode(data: bytes) -> str:
    if len(data) > MAX_TEXT:
        raise MarkdownError('Markdown 文件过大')
    for encoding in ('utf-8-sig', 'utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'gb18030'):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise MarkdownError('无法识别文件编码，请另存为 UTF-8')
    if '\0' in text:
        raise MarkdownError('这不是文本文件')
    return text.replace('\r\n', '\n').replace('\r', '\n')


def cells(line: str) -> list[str]:
    line = line.strip()
    line = line[1:] if line.startswith('|') else line
    line = line[:-1] if line.endswith('|') and not line.endswith(r'\|') else line
    found, current, math = [], '', False
    for part in re.findall(r'\\.|.', line):
        math ^= part == '$'
        if part == '|' and not math:
            found.append(current.strip())
            current = ''
        else:
            current += '|' if part == r'\|' and not math else part
    return found + [current.strip()]


def join(lines: list[str]) -> str:
    """合并硬换行；中文之间不留空格，行末两个空格或反斜杠表示换行。"""
    text = ''
    for line in lines:
        hard = line.endswith('  ') or line.endswith('\\')
        line = line.rstrip('\\').strip() if hard else line.strip()
        gap = ' ' if text and not text.endswith('\n') and not (CJK.match(text[-1]) and CJK.match(line[:1] or ' ')) else ''
        text += gap + line + ('\n' if hard else '')
    return text.strip()


def display(source: str, trailing: str, line: int) -> dict:
    number = trailing.strip().strip('()（）') if re.fullmatch(r'\s*[(（][\w.\-]+[)）]\s*', trailing) else ''
    for match in NUMBER.finditer(source):
        number = number or (match[1] or '').strip('()')
    return dict(kind='math', text=NUMBER.sub('', source).strip(), number=number, line=line)


def parse(text: str) -> list[dict]:
    """块列表；line 与 end 为源文件中的起止行（0 起，不含 end），供编辑页同步滚动和单独修改一块。"""
    lines = text.split('\n')
    result, notes = [], {}
    index = 0
    if lines and lines[0].strip() == '---':
        end = next((number for number in range(1, min(len(lines), 200)) if lines[number].strip() in ('---', '...')), 0)
        if end:
            for number in range(1, end):
                match = re.match(r'^(title|subtitle|author)\s*:\s*(.+)$', lines[number], re.I)
                if match and match[2].strip().strip('"\'') not in ('', '|', '>'):
                    result.append(dict(kind=match[1].lower(), text=match[2].strip().strip('"\''), line=number, end=number + 1, front=True))
            index = end + 1
    comment = False
    paragraph: list[str] = []
    start = last = 0

    def flush():
        if paragraph:
            block = dict(kind='text', text=join(paragraph), line=start, end=last)
            if block['text']:
                result.append(block)
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        if comment or '<!--' in line:
            if not comment:
                before, _, after = line.partition('<!--')
            else:
                before, after = '', line
            comment = '-->' not in after
            line = before + ('' if comment else after.partition('-->')[2])
            if not line.strip():
                index += 1
                continue
        bare = line.strip()
        if not bare:
            flush()
            index += 1
            continue
        fence = re.match(r'^\s{0,3}(`{3,}|~{3,})\s*(\S*)', line)
        if fence:
            flush()
            begin, content = index, []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith(fence[1]):
                content.append(lines[index])
                index += 1
            result.append(dict(kind='code', text='\n'.join(content), line=begin, end=min(index + 1, len(lines))))
            index += 1
            continue
        opening = next((pair for pair in (('$$', '$$'), (r'\[', r'\]')) if bare.startswith(pair[0])), None)
        environment = re.match(r'^\\begin\{(equation\*?|align\*?)\}', bare)
        if opening or environment:
            begin, close = index, opening[1] if opening else f'\\end{{{environment[1]}}}'
            content = bare[2:] if opening else bare[environment.end():]
            while close not in content and index + 1 < len(lines) and index - begin < 200:
                index += 1
                content += '\n' + lines[index]
            if close in content:
                flush()
                source, _, trailing = content.partition(close)
                if environment and environment[1].startswith('align'):
                    source = r'\begin{aligned}' + source + r'\end{aligned}'
                result.append(dict(display(source, trailing, begin), end=index + 1))
                index += 1
                continue
            index = begin
        heading = re.match(r'^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$', line)
        if heading:
            flush()
            result.append(dict(kind='heading', level=len(heading[1]), text=re.sub(r'\s*\{[#.][^}]*\}$', '', heading[2]), line=index, end=index + 1))
            index += 1
            continue
        if len(paragraph) == 1 and re.fullmatch(r'=+|-{2,}', bare) and '|' not in paragraph[0]:
            result.append(dict(kind='heading', level=1 if bare[0] == '=' else 2, text=paragraph.pop().strip(), line=start, end=index + 1))
            index += 1
            continue
        if RULE.match(line):
            flush()
            index += 1
            continue
        if '|' in line and index + 1 < len(lines) and '-' in lines[index + 1] and '|' in lines[index + 1] and DIVIDER.match(lines[index + 1]):
            flush()
            begin, rows = index, [cells(line)]
            index += 2
            while index < len(lines) and '|' in lines[index] and lines[index].strip():
                rows.append(cells(lines[index]))
                index += 1
            width = len(rows[0])
            result.append(dict(kind='table', rows=[(row + [''] * width)[:width] for row in rows], line=begin, end=index))
            continue
        note = re.match(r'^\[\^([^\]]+)\]:\s*(.*)$', bare)
        if note:
            flush()
            notes[note[1]] = dict(text=note[2], line=index, end=index + 1)
            index += 1
            continue
        if bare.startswith('>'):
            flush()
            begin, content = index, []
            while index < len(lines) and lines[index].strip().startswith('>'):
                content.append(re.sub(r'^\s*>\s?', '', lines[index]))
                index += 1
            result += [dict(kind='quote', text=join(part.split('\n')), line=begin, end=index) for part in re.split(r'\n\s*\n', '\n'.join(content)) if part.strip()]
            continue
        item = ITEM.match(line)
        if item and not (paragraph and item[2] not in '-*+' and not item[2].startswith('1')):
            flush()
            begin, content = index, [item[3]]
            index += 1
            while index < len(lines) and lines[index].strip() and not ITEM.match(lines[index]) and not re.match(r'^\s{0,3}(?:#{1,6}\s|```|>|\$\$)', lines[index]):
                content.append(lines[index])
                index += 1
            result.append(dict(kind='item', depth=min(len(item[1].expandtabs(4)) // 2, 5), mark='•' if item[2] in '-*+' else item[2], text=join(content), line=begin, end=index))
            continue
        tag = re.fullmatch(r'<img\s[^>]*?src=["\']([^"\']+)["\'][^>]*>', bare, re.I)
        picture = IMAGE.fullmatch(bare)
        if tag or picture:
            flush()
            alt = re.search(r'alt=["\']([^"\']*)["\']', bare)
            result.append(dict(kind='image', src=tag[1] if tag else picture[2].strip('<>'), alt=(alt[1] if alt else '') if tag else picture[1], line=index, end=index + 1))
            index += 1
            continue
        if paragraph and re.match(r'^\[\d{1,3}\]\s', bare):
            flush()
        if not paragraph:
            start = index
        paragraph.append(line)
        index += 1
        last = index
    flush()

    order = []
    for block in result:
        for key in re.findall(r'\[\^([^\]]+)\]', block.get('text', '')):
            if key in notes and key not in order:
                order.append(key)
        if block.get('text') and block['kind'] != 'code':
            block['text'] = re.sub(r'\[\^([^\]]+)\]', lambda match: f'<sup>注{order.index(match[1]) + 1}</sup>' if match[1] in order else match[0], block['text'])
    result += [dict(kind='note', text=f'注{number}　{notes[key]["text"]}', line=notes[key]['line'], end=notes[key]['end']) for number, key in enumerate(order, 1)]
    return arrange(result)


def arrange(items: list[dict]) -> list[dict]:
    """识别题名和题注，并把图片说明文字变成题注。"""
    tops = [block for block in items if block['kind'] == 'heading' and block['level'] == 1]
    if len(tops) == 1 and not any(block['kind'] == 'title' for block in items) and items.index(tops[0]) == 0 \
            and any(block['kind'] == 'heading' and block['level'] > 1 for block in items):
        tops[0]['kind'] = 'title'
    least = min((block['level'] for block in items if block['kind'] == 'heading'), default=1)
    if items and items[0]['kind'] == 'title':
        for block in items[1:4]:
            if block['kind'] != 'text' or len(block['text']) > 160 or re.search(r'[。；]|\.\s*$', block['text']):
                break
            block['kind'] = 'author'
    result = []
    for index, block in enumerate(items):
        after = items[index + 1] if index + 1 < len(items) else {}
        before = items[index - 1] if index else {}
        if block['kind'] == 'heading':
            block['level'] = min(block['level'] - least + 1, 6)
        elif block['kind'] == 'text':
            pandoc = re.match(r'^(?:Table)?:\s+(?=\S)', block['text'])
            if pandoc and 'table' in (before.get('kind'), after.get('kind')):
                block.update(kind='caption', text=block['text'][pandoc.end():])
            elif CAPTION.match(re.sub(r'^[*_]+', '', block['text'])) and (before.get('kind') == 'image' or after.get('kind') in ('table', 'image') or before.get('kind') == 'table'):
                block['kind'] = 'caption'
        result.append(block)
        if block['kind'] == 'image' and block['alt'].strip():
            name = re.sub(r'^[*_]+', '', after.get('text', ''))
            captioned = after.get('kind') == 'text' and re.match(r'(?:图|Fig)', name) and CAPTION.match(name)
            if not captioned and not FILENAME.fullmatch(block['alt'].strip()):
                result.append(dict(kind='caption', text=block['alt'], line=block['line'], end=block['end']))
    return result


INLINE = re.compile(
    r'(?P<escape>\\[\\`*_{}\[\]()#+\-.!|$~^<>])|(?P<ticks>`+)(?P<code>.+?)(?P=ticks)|'
    r'(?<!\\)\$(?!\s)(?P<math>(?:\\.|[^$\\\n])+?)(?<!\s)\$(?!\d)|\\\((?P<paren>.+?)\\\)|(?P<image>!\[[^\]]*\]\([^)\s]+[^)]*\))|'
    r'\[(?P<link>(?:\\.|[^\[\]\\])+)\]\((?:[^()\s]|\([^()\s]*\))+(?:\s+"[^"]*")?\)|<(?P<auto>https?://[^>\s]+)>|'
    r'<(?P<tag>sup|sub)>(?P<script>.+?)</(?P=tag)>|(?P<drop></?(?:span|div|p|center|font|u|b|i|em|strong)(?:\s[^>]*)?>)|(?P<br><br\s*/?>|\n)|'
    r'(?P<strong>\*\*\*|___|\*\*|__)(?=\S)(?P<bold>.+?)(?<=\S)(?P=strong)|~~(?P<strike>.+?)~~|'
    r'\*(?=[^\s*])(?P<star>.+?)(?<=[^\s*])\*(?!\*)|(?<![A-Za-z0-9_])_(?=\S)(?P<under>.+?)(?<=\S)_(?![A-Za-z0-9_])|'
    r'(?<=\S)\^(?P<above>[^\s^]{1,40})\^|(?<=\S)~(?P<below>[^\s~]{1,40})~', re.S)


def inline(text: str, flags: str = '', depth: int = 0) -> list[tuple[str, str]]:
    """行内元素：(文字, 标记)。标记由 b i s u d c 组成（粗、斜、上标、下标、删除线、代码），另有 math 和 br。"""
    found, position = [], 0
    for match in INLINE.finditer(text) if depth < 12 else ():
        if match.start() > position:
            found.append((text[position:match.start()], flags))
        position = match.end()
        kind = match.lastgroup
        if match['escape']:
            found.append((match['escape'][1:], flags))
        elif match['code'] is not None:
            found.append((match['code'].strip(), flags + 'c'))
        elif match['math'] or match['paren']:
            found.append(((match['math'] or match['paren']).strip(), 'math'))
        elif match['image']:
            found.append(('〔图〕', flags))
        elif match['auto']:
            found.append((match['auto'], flags))
        elif match['br']:
            found.append(('', 'br'))
        elif match['drop']:
            pass
        else:
            both = match['strong'] in ('***', '___')
            for name, extra in dict(link='', script='s' if match['tag'] == 'sup' else 'u', bold='bi' if both else 'b', strike='d',
                                    star='i', under='i', above='s', below='u').items():
                if match[name] is not None:
                    found += inline(match[name], flags + ''.join(flag for flag in extra if flag not in flags), depth + 1)
                    break
            else:
                found.append((match[0], kind and flags))
    if position < len(text):
        found.append((text[position:], flags))
    return found


def sources(text: str) -> list[str]:
    """文中引用的图片地址，按出现次序，不重复。"""
    return list(dict.fromkeys(block['src'] for block in parse(text) if block['kind'] == 'image'))


def relocate(text: str, places: dict[str, str]) -> str:
    """把图片地址换成 places 中的新地址；其余文字不变。"""
    def swap(match):
        new = places.get(match[2].strip('<>'))
        return match[0][:match.start(2) - match.start()] + new + match[0][match.end(2) - match.start():] if new else match[0]

    def swap_tag(match):
        return match[1] + places.get(match[2], match[2]) + match[3]
    return re.sub(r'(<img\s[^>]*?src=["\'])([^"\']+)(["\'])', swap_tag, IMAGE.sub(swap, text), flags=re.I) if places else text


def quote(text: str) -> str:
    """转义，使文字原样出现。"""
    return re.sub(r'([\\`*_\[\]$~^<>])', r'\\\1', text)


def measure(data: bytes) -> tuple[str, int, int] | None:
    """(扩展名, 宽, 高)；只认 PNG、JPEG、GIF、WebP。"""
    try:
        if data[:8] == b'\x89PNG\r\n\x1a\n':
            return 'png', *struct.unpack('>II', data[16:24])
        if data[:4] == b'GIF8':
            return 'gif', *struct.unpack('<HH', data[6:10])
        if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
            if data[12:16] == b'VP8X':
                return 'webp', 1 + int.from_bytes(data[24:27], 'little'), 1 + int.from_bytes(data[27:30], 'little')
            if data[12:16] == b'VP8L':
                bits = int.from_bytes(data[21:25], 'little')
                return 'webp', 1 + (bits & 0x3fff), 1 + (bits >> 14 & 0x3fff)
            width, height = struct.unpack('<HH', data[26:30])
            return 'webp', width & 0x3fff, height & 0x3fff
        if data[:3] == b'\xff\xd8\xff':
            place = 2
            while place < len(data) - 9:
                if data[place] != 0xff:
                    place += 1
                    continue
                code = data[place + 1]
                if code in (0xff, 0x01) or 0xd0 <= code <= 0xd8:
                    place += 1 if code == 0xff else 2
                    continue
                if 0xc0 <= code <= 0xcf and code not in (0xc4, 0xc8, 0xcc):
                    height, width = struct.unpack('>HH', data[place + 5:place + 9])
                    return 'jpeg', width, height
                place += 2 + struct.unpack('>H', data[place + 2:place + 4])[0]
    except (struct.error, IndexError):
        pass
    return None


def usable(data: bytes | None) -> bool:
    size = measure(data) if data and len(data) <= MAX_IMAGE else None
    return bool(size and size[1] and size[2])


# 网页预览

def rich(text: str) -> str:
    result = []
    for part, flags in inline(text):
        if flags == 'br':
            result.append('<br>')
        elif flags == 'math':
            result.append(f'<span data-tex>{html.escape(part)}</span>')
        else:
            body = html.escape(part)
            for flag, tag in (('c', 'code'), ('b', 'strong'), ('i', 'em'), ('s', 'sup'), ('u', 'sub'), ('d', 'del')):
                body = f'<{tag}>{body}</{tag}>' if flag in (flags or '') else body
            result.append(body)
    return ''.join(result)


def to_html(text: str, available=lambda src: False) -> str:
    result = []
    for block in parse(text):
        kind, place = block['kind'], f' data-line="{block["line"]}"'
        if kind == 'heading':
            result.append(f'<h{min(block["level"] + 1, 6)}{place}>{rich(block["text"])}</h{min(block["level"] + 1, 6)}>')
        elif kind == 'title':
            result.append(f'<h1{place}>{rich(block["text"])}</h1>')
        elif kind == 'math':
            number = f'<span class="number">({html.escape(block["number"])})</span>' if block['number'] else ''
            result.append(f'<div class="math"{place}><span data-tex data-display>{html.escape(block["text"])}</span>{number}</div>')
        elif kind == 'image':
            result.append(f'<figure{place}><img src="{html.escape(block["src"])}" alt=""></figure>' if available(block['src']) else
                          f'<p class="missing"{place}>找不到图片：{html.escape(block["src"][:120])}</p>')
        elif kind == 'table':
            rows = [''.join(f'<{tag}>{rich(cell)}</{tag}>' for cell in row) for tag, row in zip(['th'] + ['td'] * len(block['rows']), block['rows'])]
            result.append(f'<table{place}><thead><tr>{rows[0]}</tr></thead><tbody>' + ''.join(f'<tr>{row}</tr>' for row in rows[1:]) + '</tbody></table>')
        elif kind == 'code':
            result.append(f'<pre{place}>{html.escape(block["text"])}</pre>')
        elif kind == 'item':
            result.append(f'<p class="item"{place} style="margin-left:{block["depth"] * 1.5 + 1.5}em"><i>{block["mark"]}</i>{rich(block["text"])}</p>')
        else:
            result.append(f'<p class="{kind}"{place}>{rich(block["text"])}</p>')
    return '\n'.join(result)


# Word

WNS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
OFFICE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
SPACES = (f'xmlns:w="{WNS}" xmlns:r="{OFFICE}" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
          'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
          'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
          f'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:prd="{TEX}" mc:Ignorable="prd"')
STYLE = {'title': 'Title', 'subtitle': 'Subtitle', 'author': 'Author', 'caption': 'Caption', 'quote': 'Quote', 'note': 'Note', 'text': 'BodyText'}
WIDTH = 5400000  # 正文宽 15 cm


def clean(text: str) -> str:
    return escape(''.join(char for char in text if char == '\t' or ord(char) >= 32 and not 0xd800 <= ord(char) < 0xe000 and ord(char) not in (0xfffe, 0xffff)))


def formula(source: str, shown: bool = False) -> str:
    """Word 公式。原始 LaTeX 存在可忽略的属性里，网页据此精确显示；不支持的写法在 Word 中保留源码。"""
    try:
        content = texmath.omml(source)
    except texmath.Unsupported:
        content = texmath.run(clean(source).replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&'), '<m:nor/>')
    exact = re.sub(r'\s+', ' ', ''.join(char for char in source if ord(char) >= 32 or char.isspace())).strip()
    return f'<m:oMath prd:tex={quoteattr((chr(92) + "displaystyle " if shown else "") + exact)}>{content}</m:oMath>'


def runs(text: str, extra: str = '') -> str:
    result = []
    for part, flags in inline(text):
        flags = flags or ''
        if flags == 'br':
            result.append('<w:r><w:br/></w:r>')
        elif flags == 'math':
            result.append(formula(part))
        elif part:
            marks = extra + ''.join(tag for flag, tag in (
                ('c', '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>'), ('b', '<w:b/>'), ('i', '<w:i/>'), ('d', '<w:strike/>'),
                ('s', '<w:vertAlign w:val="superscript"/>'), ('u', '<w:vertAlign w:val="subscript"/>')) if flag in flags)
            result.append(f'<w:r>{f"<w:rPr>{marks}</w:rPr>" if marks else ""}<w:t xml:space="preserve">{clean(part)}</w:t></w:r>')
    return ''.join(result)


def paragraph(style: str, content: str, properties: str = '') -> str:
    return f'<w:p><w:pPr><w:pStyle w:val="{style}"/>{properties}</w:pPr>{content}</w:p>'


def drawing(number: int, width: int, height: int) -> str:
    across = min(width * 9525, WIDTH)
    down = max(1, across * height // width)
    if down > 7200000:
        across, down = max(1, across * 7200000 // down), 7200000
    return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{across}" cy="{down}"/><wp:docPr id="{number}" name="图片 {number}"/>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
            f'<pic:nvPicPr><pic:cNvPr id="{number}" name="图片 {number}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="rIdImage{number}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{across}" cy="{down}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')


def table(rows: list[list[str]]) -> str:
    """三线表。"""
    width = 8504 // len(rows[0])
    grid = f'<w:gridCol w:w="{width}"/>' * len(rows[0])
    body = ''
    for index, row in enumerate(rows):
        line = '<w:tcBorders><w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/></w:tcBorders>' if not index else ''
        body += f'<w:tr>{"<w:trPr><w:tblHeader/></w:trPr>" if not index else ""}' + ''.join(
            f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{line}</w:tcPr>{paragraph("TableText", runs(cell, "" if index else "<w:b/>"))}</w:tc>' for cell in row) + '</w:tr>'
    edges = ''.join(f'<w:{side} w:val="single" w:sz="12" w:space="0" w:color="000000"/>' for side in ('top', 'bottom'))
    return (f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:jc w:val="center"/><w:tblBorders>{edges}</w:tblBorders></w:tblPr>'
            f'<w:tblGrid>{grid}</w:tblGrid>{body}</w:tbl>')


def stylesheet(chinese: bool) -> str:
    def style(identifier, name, paragraph='', run='', base='Normal'):
        return (f'<w:style w:type="paragraph" w:styleId="{identifier}"><w:name w:val="{name}"/>{f"<w:basedOn w:val={quoteattr(base)}/>" if base else ""}<w:qFormat/>'
                f'<w:pPr>{paragraph}</w:pPr><w:rPr>{run}</w:rPr></w:style>')
    head = '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="黑体"/><w:b/>'
    centre = '<w:jc w:val="center"/>'
    size = lambda half: f'<w:sz w:val="{half}"/><w:szCs w:val="{half}"/>'
    space = lambda before, after: f'<w:spacing w:before="{before}" w:after="{after}"/>'
    indent = '<w:ind w:firstLineChars="200" w:firstLine="480"/>' if chinese else ''
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="{WNS}"><w:docDefaults><w:rPrDefault><w:rPr>'
            f'<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman" w:eastAsia="宋体"/>{size(24)}<w:lang w:val="en-US" w:eastAsia="zh-CN"/>'
            '</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:line="360" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
            + ''.join(style(f'Heading{level}', f'heading {level}', f'<w:keepNext/>{space(240 if level < 3 else 120, 120)}<w:outlineLvl w:val="{level - 1}"/>', head + size(half))
                      for level, half in enumerate((32, 28, 26, 24, 24, 24), 1))
            + style('Title', 'Title', space(0, 240) + centre, head + size(36)) + style('Subtitle', 'Subtitle', space(0, 200) + centre, size(28))
            + style('Author', 'Author', space(0, 160) + centre) + style('BodyText', 'Body Text', indent + '<w:jc w:val="both"/>')
            + style('Equation', 'Equation', '<w:tabs><w:tab w:val="center" w:pos="4252"/><w:tab w:val="right" w:pos="8504"/></w:tabs>' + space(60, 60))
            + style('Figure', 'Figure', f'<w:keepNext/>{space(120, 0)}{centre}') + style('Caption', 'caption', space(60, 120) + centre, size(21))
            + style('TableText', 'Table Text', space(20, 20) + centre, size(21)) + style('ListText', 'List Text')
            + style('Quote', 'Quote', '<w:ind w:left="480" w:right="480"/>') + style('Note', 'Note', '', size(20))
            + style('Code', 'Code', '<w:spacing w:line="240" w:lineRule="auto"/>', '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>' + size(20)) + '</w:styles>')


def to_docx(text: str, load=lambda src: None) -> bytes:
    """load(图片地址) 返回图片字节或 None。相同输入得到相同文件。"""
    items = parse(text)
    chinese = len(re.findall(r'[\u3400-\u9fff]', text)) > len(re.findall(r'[A-Za-z]+', text)) / 2
    body, pictures = [], []
    reference = False
    for block in items:
        kind = block['kind']
        if kind == 'heading':
            reference = bool(re.fullmatch(r'(?:[\d.]+\s*)?(?:references?|bibliography|参考文献)\s*[:：]?', block['text'], re.I))
            body.append(paragraph(f'Heading{block["level"]}', runs(block['text'])))
        elif kind == 'math':
            number = f'<w:r><w:tab/><w:t>({clean(block["number"])})</w:t></w:r>' if block['number'] else ''
            body.append(paragraph('Equation', '<w:r><w:tab/></w:r>' + formula(block['text'], True) + number))
        elif kind == 'image':
            data = load(block['src'])
            if usable(data):
                extension, width, height = measure(data)
                pictures.append((extension, data))
                body.append(paragraph('Figure', drawing(len(pictures), width, height)))
            else:
                body.append(paragraph('Figure', runs('〔缺少图片〕')))
        elif kind == 'table':
            body.append(table(block['rows']))
        elif kind == 'code':
            body += [paragraph('Code', f'<w:r><w:t xml:space="preserve">{clean(line)}</w:t></w:r>') for line in block['text'].split('\n') if line.strip()]
        elif kind == 'item':
            left = 480 * (block['depth'] + 1)
            body.append(paragraph('ListText', runs(f'{block["mark"]} ') + runs(block['text']), f'<w:ind w:left="{left}" w:hanging="360"/>'))
        else:
            body.append(paragraph('ListText' if reference and kind == 'text' else STYLE[kind], runs(block['text'])))
    if not any(block.get('text', '').strip() or block.get('rows') for block in items):
        raise MarkdownError('还没有任何文字')
    page = '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1701" w:bottom="1440" w:left="1701" w:header="851" w:footer="992" w:gutter="0"/></w:sectPr>'
    declaration = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    package = 'http://schemas.openxmlformats.org/package/2006'
    kind = 'application/vnd.openxmlformats-officedocument.wordprocessingml'
    parts = {
        '[Content_Types].xml': f'{declaration}<Types xmlns="{package}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Default Extension="xml" ContentType="application/xml"/>'
                               + ''.join(f'<Default Extension="{name}" ContentType="image/{name}"/>' for name in sorted({item[0] for item in pictures}))
                               + f'<Override PartName="/word/document.xml" ContentType="{kind}.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="{kind}.styles+xml"/></Types>',
        '_rels/.rels': f'{declaration}<Relationships xmlns="{package}/relationships"><Relationship Id="rId1" Type="{OFFICE}/officeDocument" Target="word/document.xml"/></Relationships>',
        'word/_rels/document.xml.rels': f'{declaration}<Relationships xmlns="{package}/relationships"><Relationship Id="rIdStyles" Type="{OFFICE}/styles" Target="styles.xml"/>'
                                        + ''.join(f'<Relationship Id="rIdImage{number}" Type="{OFFICE}/image" Target="media/image{number}.{name}"/>'
                                                  for number, (name, _) in enumerate(pictures, 1)) + '</Relationships>',
        'word/styles.xml': stylesheet(chinese),
        'word/document.xml': f'{declaration}<w:document {SPACES}><w:body>{"".join(body)}{page}</w:body></w:document>',
    }
    output = BytesIO()
    with ZipFile(output, 'w') as archive:
        for name, content in parts.items():
            archive.writestr(ZipInfo(name), content.encode(), ZIP_DEFLATED)
        for number, (name, data) in enumerate(pictures, 1):
            archive.writestr(ZipInfo(f'word/media/image{number}.{name}'), data, ZIP_STORED)
    return output.getvalue()
