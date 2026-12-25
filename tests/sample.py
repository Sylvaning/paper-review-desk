"""用标准库生成测试用 Word 文件。"""
import struct
import zlib
from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZipFile

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
NS = (f'xmlns:w="{W}" xmlns:r="{R}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" mc:Ignorable="w14"')


def png(color=(40, 90, 160), size=(240, 120)):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    row = b'\0' + bytes(color) * size[0]
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', *size, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(row * size[1])) + chunk(b'IEND', b''))


def run(text, bold=False):
    return f'<w:r>{"<w:rPr><w:b/></w:rPr>" if bold else ""}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def paragraph(text='', style='', bold=False, inner=''):
    properties = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ''
    return f'<w:p>{properties}{inner or run(text, bold)}</w:p>'


def picture(identifier='rIdImage'):
    return paragraph(inner=f'<w:r><w:drawing><a:blip r:embed="{identifier}"/></w:drawing></w:r>')


def table(rows):
    cells = ''.join('<w:tr>' + ''.join(f'<w:tc>{paragraph(cell)}</w:tc>' for cell in row) + '</w:tr>' for row in rows)
    return f'<w:tbl>{cells}</w:tbl>'


def comment(identifier, author, text, date='2026-01-02T03:04:05Z'):
    return f'<w:comment w:id="{identifier}" w:author="{escape(author)}" w:date="{date}">{paragraph(text)}</w:comment>'


def docx(body, comments='', styles=True, image=None):
    """styles 中故意使用中文版 Word 常见的数字样式 ID。"""
    content = f'<?xml version="1.0" encoding="UTF-8"?><w:document {NS}><w:body>{"".join(body)}</w:body></w:document>'
    sheet = ('<w:style w:type="paragraph" w:default="1" w:styleId="1"><w:name w:val="Normal"/></w:style>'
             + ''.join(f'<w:style w:type="paragraph" w:styleId="{level + 1}"><w:name w:val="heading {level}"/><w:basedOn w:val="1"/>'
                       f'<w:pPr><w:outlineLvl w:val="{level - 1}"/></w:pPr></w:style>' for level in (1, 2, 3))
             + '<w:style w:type="paragraph" w:styleId="T"><w:name w:val="Title"/></w:style>'
             + '<w:style w:type="paragraph" w:styleId="C"><w:name w:val="caption"/></w:style>'
             + '<w:style w:type="paragraph" w:styleId="TOC1"><w:name w:val="toc 1"/></w:style>') if styles else ''
    kind = 'application/vnd.openxmlformats-officedocument.wordprocessingml'
    relation = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    output = BytesIO()
    with ZipFile(output, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
                         f'<Override PartName="/word/document.xml" ContentType="{kind}.document.main+xml"/>'
                         f'<Override PartName="/word/styles.xml" ContentType="{kind}.styles+xml"/>'
                         + (f'<Override PartName="/word/comments.xml" ContentType="{kind}.comments+xml"/>' if comments else '') + '</Types>')
        archive.writestr('_rels/.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         f'<Relationship Id="rId1" Type="{relation}/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr('word/_rels/document.xml.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         f'<Relationship Id="rIdStyles" Type="{relation}/styles" Target="styles.xml"/>'
                         f'<Relationship Id="rIdImage" Type="{relation}/image" Target="media/image1.png"/>'
                         + (f'<Relationship Id="rIdNotes" Type="{relation}/comments" Target="comments.xml"/>' if comments else '') + '</Relationships>')
        archive.writestr('word/document.xml', content)
        archive.writestr('word/styles.xml', f'<?xml version="1.0"?><w:styles xmlns:w="{W}">{sheet}</w:styles>')
        archive.writestr('word/media/image1.png', image or png())
        if comments:
            archive.writestr('word/comments.xml', f'<?xml version="1.0"?><w:comments xmlns:w="{W}">{comments}</w:comments>')
    return output.getvalue()


LONG = '本文提出一种用于管道流动预测的方法，并在公开算例上与两种已有方法比较，结果表明误差明显降低。'


def main_paper(extra='', sentence='误差由0.42降至0.31。', **options):
    return docx([
        paragraph('管道流动的快速预测方法', 'T'), paragraph('摘要', '2'), paragraph(LONG),
        paragraph('引言', '2'), paragraph('已有研究给出了多种方法[1,2]，细节见补充文件2 图S1和表S1。' + LONG),
        paragraph('方法', '2'), paragraph('网络结构', '3'), paragraph('结构如图1所示，参数见表1。' + LONG), paragraph('更深一级', '4'),
        picture(), paragraph('图1 网络结构', 'C'), paragraph('表1 参数', 'C'), table([['名称', '数值'], ['宽度', '128']]),
        paragraph('结果', '2'), paragraph(sentence + LONG + extra),
        paragraph('参考文献', '2'), paragraph('[1] Author A. First paper. 2020.'), paragraph('[2] Author B. Second paper. 2021.'),
    ], **options)


def supplement(name, color=(160, 80, 40)):
    return docx([paragraph(f'S1 {name}', '2'), paragraph('说明见图S1和表S1。' + LONG), picture(), paragraph(f'图S1 {name}的图', 'C'),
                 paragraph(f'表S1 {name}的表', 'C'), table([['项目', name], ['数量', '5']])], image=png(color))


if __name__ == '__main__':
    import sys
    from pathlib import Path

    folder = Path(sys.argv[1] if len(sys.argv) > 1 else 'sample')
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in {'正文_v1': main_paper(), '正文_v2': main_paper(sentence='误差由0.42降至0.30。'),
                       '补充文件1': supplement('材料1'), '补充文件2': supplement('材料2', (60, 130, 90))}.items():
        (folder / f'{name}.docx').write_bytes(data)
        print(folder / f'{name}.docx')
