"""有界读取 .docx：校验、取 XML、取图片关系。只用标准库。"""
from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
MATH = '{http://schemas.openxmlformats.org/officeDocument/2006/math}'

MAX_FILE = 100 * 1024 * 1024
MAX_UNPACKED = 600 * 1024 * 1024
MAX_XML = 40 * 1024 * 1024
MAX_IMAGE = 30 * 1024 * 1024


class DocxError(ValueError):
    """文件不能作为 Word 稿件使用；消息可直接显示给用户。"""


def read_xml(archive: ZipFile, name: str) -> bytes:
    """读取包内 XML；拒绝过大的部件和带 DTD 的内容（防止实体展开）。"""
    info = archive.getinfo(name)
    if info.file_size > MAX_XML:
        raise DocxError(f'{name} 过大，无法读取')
    data = archive.read(info)
    if b'<!DOCTYPE' in data or b'<!ENTITY' in data:
        raise DocxError('文件含有不允许的 XML 声明')
    return data


def parse(archive: ZipFile, name: str):
    return ElementTree.fromstring(read_xml(archive, name))


def validate(data: bytes) -> None:
    """确认是可读的 .docx；不可用时抛出说明原因的 DocxError。"""
    if len(data) > MAX_FILE:
        raise DocxError(f'文件超过 {MAX_FILE // 1048576} MB')
    if data[:8] == b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
        raise DocxError('这是旧版 .doc 或加密文件，请在 Word 中取消密码并另存为 .docx')
    try:
        with ZipFile(BytesIO(data)) as archive:
            names = archive.namelist()
            if 'word/document.xml' not in names:
                raise DocxError('不是 Word 文档（缺少正文部件）')
            if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED:
                raise DocxError('文件解压后过大')
            if any(item.flag_bits & 1 for item in archive.infolist()):
                raise DocxError('文件已加密，请先取消密码')
            body = parse(archive, 'word/document.xml').find(W + 'body')
            if body is None or not any((node.text or '').strip() for node in body.iter(W + 't')):
                raise DocxError('文档没有可读的正文文字')
    except (BadZipFile, ElementTree.ParseError, KeyError, RuntimeError, OSError) as error:
        raise DocxError('文件已损坏或不是 .docx 格式') from error


def blocks(parent, depth: int = 0):
    """依次给出正文块（段落、表格），展开内容控件。"""
    for node in parent:
        if node.tag == W + 'sdt':
            content = node.find(W + 'sdtContent')
            if content is not None and depth < 16:
                yield from blocks(content, depth + 1)
        else:
            yield node


def plain(node) -> str:
    """段落或单元格的最终文字；不含修订中已删除的内容，公式取其文字。"""
    parts = []

    def walk(item, depth=0):
        if item.tag in (W + 'del', W + 'moveFrom', W + 'pPr', W + 'rPr') or depth > 64:
            return
        if item.tag in (W + 't', MATH + 't'):
            parts.append(item.text or '')
        elif item.tag in (W + 'tab', W + 'br'):
            parts.append(' ')
        for child in item:
            walk(child, depth + 1)

    walk(node)
    return ''.join(parts).strip()


def image_targets(archive: ZipFile) -> dict[str, str]:
    """关系 id -> 包内图片路径，仅限浏览器可显示的 PNG/JPEG/GIF/WebP。"""
    name = 'word/_rels/document.xml.rels'
    if name not in archive.NameToInfo:
        return {}
    found = {}
    for item in parse(archive, name):
        target = item.get('Target', '')
        if item.get('TargetMode', 'Internal') != 'Internal' or not item.get('Type', '').endswith('/image'):
            continue
        member = target.lstrip('/') if target.startswith('/') else 'word/' + target
        if re.fullmatch(r'word/media/[^/\\]+\.(?:png|jpe?g|gif|webp)', member, re.I) and member in archive.NameToInfo:
            found[item.get('Id', '')] = member
    return found


def image(archive: ZipFile, member: str) -> tuple[bytes, str] | None:
    """返回图片字节与 MIME；按文件头判断类型，不信任扩展名。"""
    if archive.getinfo(member).file_size > MAX_IMAGE:
        return None
    data = archive.read(member)
    for magic, mime in ((b'\x89PNG\r\n\x1a\n', 'png'), (b'\xff\xd8\xff', 'jpeg'), (b'GIF8', 'gif')):
        if data.startswith(magic):
            return data, f'image/{mime}'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return data, 'image/webp'
    return None


def stamp(path: Path) -> tuple[str, int, int]:
    info = path.stat()
    return str(path), info.st_mtime_ns, info.st_size
