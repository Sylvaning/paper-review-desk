import base64
import contextlib
import hashlib
import http.client
import http.server
import json
import os
import re
import shlex
import socket
import sys
import tempfile
import threading
import time
import unittest
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlencode
from unittest import mock
from xml.dom.minidom import parseString
from xml.etree import ElementTree
from zipfile import ZipFile

from paper_review_desk import __main__ as command
from paper_review_desk import amend, brief, checks, desktop, engine, markdown, ooxml, peer, project, revise, services, texmath, wordedit, wordread, wordstyle
from paper_review_desk.library import Library, NotFound
from paper_review_desk.ooxml import validate
from paper_review_desk.server import create

from . import sample

STATIC = Path(engine.__file__).parent / 'static'


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.library = Library(self.folder / 'library')

    def file(self, data, name='a.docx'):
        path = self.folder / name
        path.write_bytes(data)
        return path


class WordTest(Folder):
    def test_headings_follow_styles_not_identifiers(self):
        path = self.file(sample.main_paper())
        self.assertEqual([item for item in wordstyle.outline(path) if item[0] > 1], [(2, '网络结构'), (3, '更深一级')])
        text = wordread.markup(path, engine.scan_project)
        self.assertIn('### 引言', text)
        self.assertIn('#### 网络结构', text)
        self.assertIn('\n更深一级\n', text)

    def test_headings_are_inferred_without_styles(self):
        path = self.file(sample.docx([sample.paragraph('题目'), sample.paragraph('1 引言', bold=True), sample.paragraph('正文第一句。'),
                                      sample.paragraph('1.1 背景', bold=True), sample.paragraph('2 个样本未加粗，不是标题'), sample.paragraph('结论')], styles=False))
        self.assertEqual(wordstyle.outline(path), [(1, '1 引言'), (2, '1.1 背景'), (1, '结论')])

    def test_contents_lines_are_skipped(self):
        path = self.file(sample.docx([sample.paragraph('引言 1', 'TOC1'), sample.paragraph('引言', '2'), sample.paragraph('正文')]))
        self.assertEqual(wordread.markup(path, engine.scan_project), '### 引言\n\n正文')

    def test_rejects_unusable_files(self):
        for data in (b'', b'plain', b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest', sample.docx([])):
            with self.assertRaises(ooxml.DocxError):
                ooxml.validate(data)
        output = BytesIO()
        with ZipFile(output, 'w') as archive:
            archive.writestr('word/document.xml', '<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>')
        with self.assertRaises(ooxml.DocxError):
            ooxml.validate(output.getvalue())

    def test_figures_tables_and_previews(self):
        path = self.file(sample.supplement('材料'))
        self.assertEqual([item[0] for item in wordread.figures(path)], ['S1'])
        self.assertEqual(wordread.tables(path)['表S1']['rows'][1], ['数量', '5'])
        self.assertTrue(wordread.preview(path, '图S1')['image'].startswith('data:image/png;base64,'))
        self.assertIn('说明见', wordread.preview(path, 'S1')['excerpt'])
        self.assertIsNone(wordread.preview(path, '图S9'))

    def test_merged_cells_keep_their_width(self):
        table = sample.table([['误差', '说明'], ['1', '2']]).replace('<w:tc>', '<w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>', 1)
        found = wordread.tables(self.file(sample.docx([sample.paragraph('表1 误差'), table])))['表1']
        self.assertEqual(found['spans'], [[2, 1], [1, 1]])
        plain = wordread.tables(self.file(sample.supplement('材料'), 'b.docx'))['表S1']
        self.assertNotIn('spans', plain)

    def test_brief_names_the_table_and_cell(self):
        rows = [['方法', '误差'], ['甲', '0.2'], ['乙', '0.3']]
        path = self.file(sample.docx([sample.paragraph('表1 误差'), sample.table(rows), sample.paragraph('表2 误差'), sample.table(rows),
                                      sample.paragraph('表3 参数'), sample.table([['名称', '值'], ['层数', '4']])]))
        item = SimpleNamespace(versions=lambda: [path])
        say = lambda **values: brief.table_place(dict(file=path.name, **values), item)
        self.assertEqual(say(target_type='cell', row=1, column=1, quote='4'), '表3 参数，第 2 行第 2 列（含表头），“层数”行，“值”列')
        # 两张表内容相同时，靠批注中记下的题注区分；没有记下就只写行列
        self.assertEqual(say(target_type='cell', row=1, column=1, quote='0.2', prefix='表2 误差'), '表2 误差，第 2 行第 2 列（含表头），“甲”行，“误差”列')
        self.assertEqual(say(target_type='cell', row=1, column=1, quote='0.2'), '第 2 行第 2 列（含表头）')
        self.assertEqual(say(target_type='table', quote='| 名称 | 值 |'), '表3 参数')
        self.assertEqual(say(target_type='paragraph', quote='[表行] 层数 | 值: 4'), '表3 参数')
        self.assertEqual(say(target_type='paragraph', quote='层数'), '')

    def test_edit_changes_only_selected_text(self):
        data = sample.main_paper()
        rows, same = wordedit.document(data)
        key = next(key for row in rows for key, text in row if text.startswith('误差由'))
        _, changed = wordedit.document(data, {key: '误差 <0.3 & 稳定。'})
        self.assertIn('误差 <0.3 & 稳定。', wordread.markup(self.file(changed), engine.scan_project))
        with ZipFile(BytesIO(data)) as before, ZipFile(BytesIO(changed)) as after:
            self.assertEqual(before.namelist(), after.namelist())
            self.assertEqual(before.read('word/media/image1.png'), after.read('word/media/image1.png'))
        for edits in ({'99:0': 'x'}, {key: 'a\nb'}):
            with self.assertRaises(ValueError):
                wordedit.document(data, edits)

    def test_comments_round_trip_through_word(self):
        data = sample.main_paper(comments=sample.comment(4, '导师', '旧批注'))
        notes = [dict(quote='误差由0.42降至 0.31', text='给出 <置信区间>\n第二行', date='2026-02-03T04:05:06.7Z'),
                 dict(quote='0.42', text='重叠的批注'), dict(quote='原稿已删的句子', text='找不到'), dict(quote='', text='全文意见')]
        result, lost = wordedit.with_comments(data, notes)
        self.assertEqual(lost, 1)
        path = self.file(result)
        found = {item['text']: item for item in wordread.native_comments(path)}
        self.assertEqual(found['给出 <置信区间>\n第二行']['quote'], '误差由0.42降至0.31')
        self.assertEqual(found['重叠的批注']['quote'], '0.42')
        self.assertIn('旧批注', found)
        self.assertEqual(wordread.markup(path, engine.scan_project), wordread.markup(self.file(data, 'b.docx'), engine.scan_project))
        with ZipFile(path) as archive:
            identifiers = re.findall(r'<w:comment [^>]*w:id="(\d+)"', archive.read('word/comments.xml').decode())
            self.assertEqual(len(identifiers), len(set(identifiers)))
            document = archive.read('word/document.xml').decode()
            self.assertIn('mc:Ignorable="w14"', document)
            for name in ('[Content_Types].xml', 'word/_rels/document.xml.rels'):
                self.assertEqual(archive.read(name).decode().count('comments'), 2 if name.startswith('[') else 2)
                parseString(archive.read(name))

    def test_comments_part_is_created_when_missing(self):
        result, _ = wordedit.with_comments(sample.main_paper(), [dict(quote='网络结构', text='x')])
        with ZipFile(BytesIO(result)) as archive:
            self.assertIn('/word/comments.xml', archive.read('[Content_Types].xml').decode())
            self.assertIn('comments.xml', archive.read('word/_rels/document.xml.rels').decode())


class LibraryTest(Folder):
    def setUp(self):
        super().setUp()
        self.paper, self.main, _ = self.library.store(sample.main_paper(), 'main', '初稿 v3.docx', title='测试')

    def test_versions_and_many_supplements(self):
        with self.assertRaisesRegex(ValueError, '完全相同'):
            self.library.store(sample.main_paper(), 'version', 'x.docx', self.paper.id, 'main')
        _, _, second = self.library.store(sample.main_paper(sentence='误差降至0.30。'), 'version', '改.docx', self.paper.id, 'main')
        self.assertEqual(second.name, '初稿_v0002.docx')
        for number in range(1, 13):
            self.library.store(sample.supplement(f'材料{number}'), 'supplement', f'补充{number}.docx', self.paper.id, name=f'补充文件 {number}')
        paper = self.library.paper(self.paper.id)
        self.assertEqual([item.id for item in paper.supplements], [f'supp-{number}' for number in range(1, 13)])
        paper.move_document('supp-3', -1)
        paper = self.library.paper(self.paper.id)
        self.assertEqual([item.id for item in paper.documents][:4], ['main', 'supp-1', 'supp-3', 'supp-2'])
        paper.remove_document('supp-3')
        self.assertTrue(list((self.library.home / '.trash').rglob('*.docx')))
        _, added, _ = self.library.store(sample.supplement('新'), 'supplement', 'n.docx', self.paper.id)
        self.assertEqual(added.id, 'supp-3')
        self.assertEqual(added.name, '补充文件 12')
        with self.assertRaises(ValueError):
            paper.remove_document('main')
        with self.assertRaises(ValueError):
            self.library.store(sample.main_paper(), 'main', 'again.docx', self.paper.id)

    def test_never_overwrites(self):
        with self.assertRaises(ValueError):
            self.main.edit('初稿_v0009.docx', {'0:0': 'x'})
        path = self.main.versions()[0]
        before = path.read_bytes()
        self.main.edit(path.name, {'0:0': '新题目'})
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(len(self.main.versions()), 2)

    def test_resolution_is_append_only(self):
        self.main.inbox.parent.mkdir(exist_ok=True)
        self.main.inbox.write_text(json.dumps(dict(comments=[dict(comment_id='c1', body='x')])))
        ledger = self.main.root / 'outputs/revision_ledger.jsonl'
        self.main.resolve('c1', 'applied')
        self.assertEqual(self.main.pending(), [])
        for state, left in (('partial', 1), ('needs_confirm', 1), ('rejected', 0)):
            self.main.resolve('c1', state)
            self.assertEqual(len(self.main.pending()), left, state)
        first = ledger.read_text()
        self.main.resolve('c1', 'open')
        self.assertEqual(len(self.main.pending()), 1)
        self.assertTrue(ledger.read_text().startswith(first))
        with self.assertRaises(NotFound):
            self.main.resolve('nope', 'applied')
        with self.assertRaises(ValueError):
            self.main.resolve('c1', 'whatever')

    def test_link_keeps_files_in_place(self):
        root = self.folder / 'drafts'
        root.mkdir()
        for number in (1, 2):
            (root / f'P_v000{number}.docx').write_bytes(sample.main_paper(sentence=f'第{number}稿。'))
        linked = self.library.link('链接', (root, self.folder / 'in.json'), [])
        self.assertEqual(linked.main.versions()[-1].name, 'P_v0002.docx')
        linked.main.add(sample.main_paper(sentence='第3稿。'))
        self.assertTrue((root / 'P_v0003.docx').exists())
        with self.assertRaises(ValueError):
            self.library.link('x', (root, root / 'in.json'), [])
        with ZipFile(BytesIO(linked.backup())) as archive:
            self.assertIn(f'{linked.id}/documents/main/P_v0003.docx', archive.namelist())
            self.assertNotIn(str(self.folder), archive.read(f'{linked.id}/paper.json').decode())
            archive.extractall(self.folder / 'other/papers')
        restored = Library(self.folder / 'other').paper(linked.id)
        self.assertEqual(len(restored.main.versions()), 3)
        self.library.remove(linked.id)
        self.assertTrue((root / 'P_v0001.docx').exists())

    def test_workdir(self):
        old, _, _ = self.library.store(sample.main_paper(), 'main', '旧稿.docx')
        for raw in ('相对路径', '/', str(self.library.home / 'papers'), str(self.folder / 'none')):
            with self.assertRaises(ValueError):
                self.library.set_workdir(raw)
        work = self.library.set_workdir(str(self.folder / 'none'), create=True)
        self.assertEqual(Library(self.library.home).workdir, work)
        paper, main, version = self.library.store(sample.main_paper(), 'main', '稿件.docx', title='管道: 流动/预测')
        self.assertEqual(version, work / '管道 流动 预测' / '正文' / '稿件_v0001.docx')
        _, extra, version = self.library.store(sample.supplement('甲'), 'supplement', 's.docx', paper.id, name='批注')
        self.assertEqual(version.parent.name, '批注 (2)')
        self.assertFalse(extra.linked)
        extra.keep_draft('草稿')
        self.assertEqual(sorted(path.name for path in (work / '管道 流动 预测/批注').iterdir()), ['批注 (2).writing.json'])
        # 同名论文另建目录；旧论文的已有文件不动，新增的补充文件进入工作路径
        self.assertEqual(self.library.store(sample.main_paper(), 'main', '稿件.docx', title='管道: 流动/预测')[2].parent.parent.name, '管道 流动 预测 (2)')
        _, _, added = self.library.store(sample.supplement('乙'), 'supplement', 's.docx', old.id)
        self.assertIn(work, added.parents)
        self.assertIn(self.library.home, self.library.paper(old.id).main.versions()[0].parents)
        # 导出不覆盖
        paper = self.library.paper(paper.id)
        first = paper.export('a.html', b'1')
        self.assertEqual((paper.export('a.html', b'1'), paper.export('a.html', b'2').name), (first, 'a (2).html'))
        # 备份可独立恢复
        with ZipFile(BytesIO(paper.backup())) as archive:
            record = json.loads(archive.read(f'{paper.id}/paper.json'))
        self.assertNotIn(str(work), json.dumps(record, ensure_ascii=False))
        self.assertNotIn('managed', record['documents'][0])
        # 移除只改清单；工作路径丢失时明确报错，不悄悄另建
        paper.remove_document(extra.id)
        self.library.remove(paper.id)
        self.assertTrue(version.is_file())
        work.rename(self.folder / 'moved')
        count = len(self.library.all())
        with self.assertRaisesRegex(ValueError, '工作路径不存在'):
            self.library.store(sample.main_paper(), 'main', '稿件.docx')
        self.assertEqual(len(self.library.all()), count)
        self.assertIsNone(self.library.set_workdir(''))
        self.assertIn(self.library.home, self.library.store(sample.main_paper(), 'main', '稿件.docx')[2].parents)

    def test_paths_cannot_escape(self):
        for name in ('../x', '..', 'A', '', 'a/b'):
            with self.assertRaises(NotFound):
                self.library.paper(name)
        with self.assertRaises(ValueError):
            self.paper.locate('../../etc')


class CheckTest(Folder):
    def issues(self, body, others=None, main=True):
        content = checks.Content(self.file(sample.docx(body)))
        return [item['title'] for item in checks.examine(content, others or {}, main)]

    def test_clean_paper(self):
        content = checks.Content(self.file(sample.main_paper()))
        other = checks.Content(self.file(sample.supplement('材料'), 's.docx'))
        self.assertEqual(checks.examine(content, {'s': other}, True), [])
        self.assertEqual(len(content.references), 2)

    def test_finds_numbering_and_leftovers(self):
        p = sample.paragraph
        found = self.issues([p('引言', '2'), p('见图1、图2和表2，另见[1,4]。待补充数据。'), p('图1 甲', 'C'), p('图3 乙', 'C'), p('参考文献', '2'), p('[1] A'), p('[2] B')])
        self.assertEqual(found, ['遗留标记“待补充”', '引用了 图2，但找不到对应题注', '引用了 表2，但找不到对应题注', '图编号不连续', '引用编号超出参考文献数量',
                                 '图3 没有在文中引用', '1 条参考文献没有在文中引用'])

    def test_ranges(self):
        self.assertEqual(checks.expand('S1', '–S3、S5'), {'S1', 'S2', 'S3', 'S5'})
        self.assertEqual(checks.expand('2', '和图4'), {'2', '4'})


class Served(Folder):
    token = 'secret-token'

    def setUp(self):
        super().setUp()
        self.server = create(self.library, 0, self.token)
        threading.Thread(target=self.server.serve_forever, kwargs=dict(poll_interval=.02), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.host = f'127.0.0.1:{self.server.server_port}'
        self.cookie = f'{self.server.RequestHandlerClass.site.cookie}={self.server.RequestHandlerClass.site.session()}'

    def call(self, path, data=None, status=200, **headers):
        client = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        sent = {'Host': self.host, 'Cookie': self.cookie}
        if data is not None:
            sent.update({'Origin': f'http://{self.host}', 'Content-Type': 'application/json'})
        sent.update({key.replace('_', '-'): value for key, value in headers.items()})
        body = data if isinstance(data, (bytes, type(None))) else json.dumps(data).encode()
        client.request('GET' if data is None else 'POST', path, body, {key: value for key, value in sent.items() if value is not None})
        response = client.getresponse()
        content = response.read()
        client.close()
        self.assertEqual(response.status, status, content[:300])
        self.headers = response.headers
        return json.loads(content) if 'json' in (response.headers.get('Content-Type') or '') else content

    def load(self, data, role, filename, **values):
        return self.call('/api/import?' + urlencode(dict(filename=filename, role=role, **values)), data, Content_Type='application/octet-stream')


class ServerTest(Served):
    def test_access_control(self):
        self.call('/api/library', status=401, Cookie='')
        self.call('/', status=303, Cookie='', Accept='text/html')
        self.assertEqual(self.headers['Location'], '/login')
        self.assertIn('口令不正确', self.call('/login?token=wrong', Cookie='').decode())
        self.call('/login?token=' + self.token, status=303, Cookie='')
        # no-referrer 会让浏览器把同站表单的 Origin 发成 null，从而无法登录
        self.assertEqual(self.headers['Referrer-Policy'], 'same-origin')
        self.assertIn('HttpOnly', self.headers['Set-Cookie'])
        self.assertNotIn(self.token, self.headers['Set-Cookie'])
        self.call('/api/library', status=403, Host='evil.example:80')
        self.call('/api/import?role=main&filename=a.docx', b'x', status=403, Origin='http://evil.example')
        self.call('/api/import?role=main&filename=a.docx', b'x', status=403, Origin=None)
        self.call('/static/../server.py', status=404)
        self.call('/static/%2e%2e/server.py', status=404)

    def test_owner_needs_no_token(self):
        site = self.server.RequestHandlerClass.site
        site.trust = True
        self.call('/api/library', Cookie=None)
        self.call('/login?token=old', status=303, Cookie=None)  # 旧书签仍可用
        self.assertEqual(self.headers['Location'], '/')
        # 经代理转来的请求和其他账户仍要口令
        self.call('/api/library', status=401, Cookie=None, X_Forwarded_For='10.0.0.2')
        with mock.patch.object(peer, 'owner', return_value=False):
            self.call('/api/library', status=401, Cookie=None)
            self.call('/', status=303, Cookie=None, Accept='text/html')
            self.assertEqual(self.headers['Location'], '/login')
            self.call('/api/library')
        # 其他网页不能读写，从链接点进来可以
        self.call('/api/library', status=403, Cookie=None, Sec_Fetch_Site='cross-site', Sec_Fetch_Mode='no-cors', Sec_Fetch_Dest='script')
        self.call('/api/workdir', dict(path=''), status=403, Cookie=None, Sec_Fetch_Site='same-site')
        self.call('/papers', Cookie=None, Sec_Fetch_Site='cross-site', Sec_Fetch_Mode='navigate', Sec_Fetch_Dest='document')
        self.call('/api/library', status=403, Cookie=None, Host='evil.example:80')

    @unittest.skipUnless(sys.platform.startswith('linux'), '只有 Linux 能查到连接所属的账户')
    def test_account_of_a_connection(self):
        with socket.create_connection(('127.0.0.1', self.server.server_port)) as client:
            port = client.getsockname()[1]
            self.assertEqual(peer.account(port, self.server.server_port), os.getuid())
            self.assertIsNone(peer.account(port, 1))
            with mock.patch.object(peer, '_wsl', return_value=False), mock.patch.object(os, 'getuid', return_value=os.getuid() + 1):
                self.assertFalse(peer.owner(port, self.server.server_port))

    def test_what_opens_first(self):
        def opens():
            self.call('/', status=303)
            return self.headers['Location']
        one = self.load(sample.main_paper(), 'main', 'a.docx', title='甲')['paper']
        two = self.load(sample.main_paper(), 'main', 'b.docx', title='乙')['paper']
        self.call(f'/p/{two}/main/')
        self.assertEqual(opens(), f'/p/{two}/main/')
        self.assertEqual(self.call('/api/entrance', dict(value=f'{one}/main')), dict(value=f'{one}/main'))
        self.call(f'/p/{two}/main/')
        self.assertEqual(opens(), f'/p/{one}/main/')
        self.call('/api/entrance', dict(value='p-00000000/main'), status=404)
        self.call('/api/entrance', dict(value=1), status=409)
        self.assertEqual(self.call('/api/entrance')['value'], f'{one}/main')
        # 指定的那份移除后，回到上次打开的
        self.call(f'/p/{one}/manage', dict(action='remove'))
        self.assertEqual(opens(), f'/p/{two}/main/')
        self.call('/api/entrance', dict(value='list'))
        self.assertEqual(opens(), '/papers')

    def test_import_review_and_export(self):
        notes, _ = wordedit.with_comments(sample.main_paper(), [dict(quote='误差由0.42降至0.31', text='请补充样本量', author='导师')])
        first = self.load(notes, 'main', '论文.docx', title='<b>标题</b>', comments='1')
        self.assertEqual((first['version'], first['comments']), ('v0001', 1))
        paper = first['paper']
        for number in (1, 2, 3):
            self.load(sample.supplement(f'材料{number}', (number * 60, 90, 90)), 'supplement', f's{number}.docx', paper=paper, name=f'补充文件 {number}')
        page = self.call(f'/p/{paper}/main/').decode()
        self.assertIn('window.deskContext=', page)
        self.assertNotIn('<b>标题</b>', page)
        self.assertNotIn('data:image/png;base64', page)
        for address in set(re.findall(r'/p/[^"\\]+/figure/[0-9a-f]{64}', page)):
            self.assertTrue(self.call(address).startswith(b'\x89PNG'))
        self.assertEqual([item['name'] for item in self.call(f'/p/{paper}/preview/' + quote('图S1'))], [f'补充文件 {number}' for number in (1, 2, 3)])
        state = self.call(f'/p/{paper}/main/api/state')
        self.assertEqual([item['heading'] for item in state['manuscripts'][0]['sections']], ['题头', '摘要', '引言', '方法', '网络结构', '结果', '参考文献'])
        self.assertEqual(state['figures'][0]['label'], 'Fig. 1')

        inbox = self.call(f'/p/{paper}/main/api/comments')
        saved = inbox['comments'][0]
        self.assertEqual((saved['quote'], saved['body'], saved['section_heading']), ('误差由0.42降至0.31', '【导师】请补充样本量', '结果'))
        extra = dict(saved, comment_id='cmt-2', body='第二条')
        self.call(f'/p/{paper}/main/api/comments', dict(comments=[saved, extra], base_revision=inbox['revision']), status=403)
        self.call(f'/p/{paper}/main/api/comments', dict(comments=[saved, extra], base_revision=inbox['revision']), X_SPV_Token=state['live']['csrf_token'])

        again = self.load(wordedit.with_comments(sample.main_paper(sentence='误差由0.42降至0.31，n=20。'), [dict(quote='误差由0.42降至0.31', text='请补充样本量', author='导师')])[0],
                          'version', '论文.docx', paper=paper, document='main', comments='1')
        self.assertEqual((again['version'], again['comments']), ('v0002', 0))
        state = self.call(f'/p/{paper}/main/api/state')
        self.assertEqual(state['manuscripts'][0]['prev_rel'][-10:], 'v0001.docx')
        self.assertTrue(state['manuscripts'][0]['total_added'])

        self.call(f'/p/{paper}/main/resolve', dict(comment='cmt-2', resolution='applied'))
        listed = self.call(f'/p/{paper}/comments')
        self.assertEqual(len(listed), 4)
        self.assertEqual(listed[0]['results']['cmt-2']['resolution'], 'applied')
        library = self.call('/api/library')
        self.assertEqual([item['pending'] for item in library[0]['documents']], [1, 0, 0, 0])

        word = self.call(f'/p/{paper}/main/commented')
        self.assertEqual(self.headers['X-Desk-Unplaced'], '0')
        exported = [item for item in wordread.native_comments(self.file(word)) if item['author'] == wordedit.AUTHOR]
        self.assertEqual([item['text'] for item in exported], ['【导师】请补充样本量'])
        back = self.load(word, 'version', '返回.docx', paper=paper, document='main', comments='1')
        self.assertEqual(back['comments'], 0)

        reports = self.call(f'/p/{paper}/check')
        self.assertEqual(len(reports), 4)
        self.assertEqual(self.call(f'/p/{paper}/backup.zip')[:2], b'PK')
        name = self.call(f'/p/{paper}/main/paper')['files'][-1]
        offline = self.call(f'/p/{paper}/main/offline/' + quote(name)).decode()
        self.assertNotIn(str(self.folder), offline)
        self.assertNotIn('请补充样本量', offline.split('workbench-data', 1)[1])

    def test_writing(self):
        made = self.call('/api/new', dict(title='新稿', starter='zh'))
        base = made['url'][:-5]
        self.assertIn('写作', self.call(made['url']).decode())
        source = self.call(base + 'source')
        picture = self.call(base + 'media', sample.png(), Content_Type='application/octet-stream')['src']
        self.assertEqual(self.call(base + picture), sample.png())
        text = source['text'] + f'\n![]({picture})\n图1 结构\n'
        self.assertIn('<img src="media/', self.call(base + 'render', dict(text=text))['html'])
        draft = self.call(base + 'draft', dict(text=text, base=source['base'], was=''))['id']
        self.call(base + 'draft', dict(text='别的', base=source['base'], was=''), status=409)
        self.assertEqual(self.call(base + 'source')['draft']['id'], draft)
        reply = self.call(base + 'publish', dict(text=text, base=source['base']))
        self.assertTrue(reply['base'].endswith('_v0002.docx'))
        self.assertIsNone(self.call(base + 'source')['draft'])
        self.call(base + 'publish', dict(text='旧', base=source['base']), status=409)
        with ZipFile(BytesIO(self.call(base + 'markdown/v0002'))) as archive:
            self.assertEqual(len(archive.namelist()), 2)
        self.assertIn('图1 结构', self.call(base).decode())
        self.call(base + 'edit', status=303)
        self.call(base + 'media/../../paper.json', status=404)

    def test_import_markdown_with_pictures(self):
        encode = lambda data: base64.b64encode(data).decode()
        body = json.dumps(dict(content=encode(PAPER.encode()), images={'fig/a.png': encode(sample.png())})).encode()
        made = self.load(body, 'main', '稿.md')
        self.assertIn('缺少 1 张图片', made['note'])
        known = self.call(f'/p/{made["paper"]}/known')
        self.assertIn(hashlib.sha256(PAPER.encode()).hexdigest(), known['main'])
        self.call('/api/import?filename=a.md&role=main', b'{"content": "!"}', status=400)

    def test_simple_start(self):
        """不带命令启动：默认文件夹只在第一次使用时建立；已在运行时直接打开，不再启动一个。"""
        home = self.folder / 'home'
        home.mkdir()
        fresh = Library(home / '.paper-review-desk')
        with mock.patch.object(Path, 'home', return_value=home):
            desktop.settle(fresh)
            self.assertEqual(fresh.workdir, (home / desktop.FOLDER).resolve())
            fresh.set_workdir('')
            desktop.settle(fresh)
            self.assertIsNone(fresh.workdir)
        server = create(self.library, 0, self.token, trust=True)
        threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=.02), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_port
        self.assertTrue(desktop.running(self.library, port))
        self.assertFalse(desktop.running(fresh, port))
        self.library.remember(port=str(port))
        with mock.patch.object(desktop, 'browse') as browse, mock.patch('paper_review_desk.server.create') as create_, contextlib.redirect_stdout(StringIO()):
            self.assertEqual(command.main(['--library', str(self.library.home)]), 0)
        browse.assert_called_once_with(f'http://127.0.0.1:{port}/')
        create_.assert_not_called()

    def test_vague_file_name(self):
        """文件名看不出是哪篇论文时，用稿件里的题目。"""
        text = '# 一种新的预测方法\n\n## 引言\n\n正文。\n'.encode()
        for filename, title in (('论文终稿_v3.docx', '一种新的预测方法'), ('管道流动.docx', '管道流动')):
            paper = self.library.store(markdown.to_docx(text.decode()), 'main', filename)[0]
            self.assertEqual(paper.title, title)
        self.assertEqual(self.library.store(text, 'main', '正文.md', title='正文')[0].title, '一种新的预测方法')

    def test_reveal(self):
        work = self.folder / '工作'
        self.call('/api/workdir', dict(path=str(work), create=True))
        made = self.call('/api/new', dict(title='新稿', starter='zh'))
        with mock.patch.object(desktop, 'reveal') as reveal:
            self.call('/api/reveal', dict(paper=made['paper']))
            self.call('/api/reveal', dict(paper=''))
            self.call('/api/reveal', dict(paper='../..'), status=404)
        self.assertEqual([call.args[0] for call in reveal.call_args_list], [work / '新稿', work])

    def test_workdir_and_exports(self):
        work = self.folder / '工作'
        self.assertEqual(self.call('/api/workdir')['path'], '')
        self.assertIn('不存在', self.call('/api/workdir', dict(path=str(work)), status=409)['error'])
        self.assertEqual(self.call('/api/workdir', dict(path=str(work), create=True))['path'], str(work))
        listed = self.call('/api/folders?' + urlencode(dict(path=str(self.folder))))
        self.assertIn('工作', listed['folders'])
        self.call('/api/folders?path=relative', status=400)
        self.call('/api/folders?' + urlencode(dict(path=str(work / 'none'))), status=404)
        made = self.call('/api/new', dict(title='新稿', starter='zh'))
        self.assertEqual(made['path'], str(work / '新稿/正文/新稿_v0001.docx'))
        base = f'/p/{made["paper"]}/main'
        source = self.call(base + '/source')
        saved = self.call(base + '/publish', dict(text=source['text'] + '\n\n'.join(['', r'再写一段 $u_{\max}\in\mathbb{R}$。', '$$', r'\begin{aligned}a&=\sin b\\c&=\mathcal{L}\end{aligned}', '$$']), base=source['base']))
        self.assertEqual(saved['path'], str(work / '新稿/正文/新稿_v0002.docx'))
        self.assertEqual(self.call(base + '/keep', dict(kind='commented'))['path'], str(work / '新稿/导出/新稿_v0002_批注.docx'))
        page = Path(self.call(base + '/keep', dict(kind='offline', version='v0002'))['path'])
        payload = re.search(r'id="workbench-data"[^>]*>(.*?)</script>', page.read_text(encoding='utf-8'), re.S)[1]
        shown = [re.sub('<[^>]+>', '', part['clean_html']) for section in json.loads(payload)['manuscripts'][0]['sections'] for part in section['paragraphs']]
        self.assertTrue(any('sin' in text for text in shown))
        self.assertNotIn('\\', ''.join(shown))
        self.assertEqual(Path(self.call(f'/p/{made["paper"]}/keep', dict(kind='backup'))['path']).read_bytes()[:2], b'PK')
        self.call(base + '/keep', dict(kind='other'), status=400)

    def test_brief_for_ai(self):
        work = self.folder / '工作'
        self.call('/api/workdir', dict(path=str(work), create=True))
        paper = self.call('/api/new', dict(title='新稿', starter='zh'))['paper']
        extra = self.load(sample.supplement('甲'), 'supplement', 's.docx', paper=paper, name='材料')['document']
        home = work / '新稿'
        self.assertIn('不需要改稿', (home / '待处理批注.md').read_text(encoding='utf-8'))
        self.assertIn('待处理批注.md', (home / 'AGENTS.md').read_text(encoding='utf-8'))
        page = f'/p/{paper}/main'
        now = self.call(page + '/api/comments')
        note = dict(comment_id='cmt-1', target_type='document', body='摘要写短一些', quote='', created_at='2026-01-01T00:00:00+08:00')
        self.call(page + '/api/comments', dict(comments=[note], base_revision=now['revision']),
                  X_SPV_Token=self.call(page + '/api/state')['live']['csrf_token'])
        # 批注一保存，说明文件就更新；与网页复制的内容相同
        for _ in range(100):
            saved = (home / '待处理批注.md').read_text(encoding='utf-8')
            if '摘要写短一些' in saved:
                break
            time.sleep(.02)
        found = self.call(f'/p/{paper}/brief')
        self.assertTrue(saved.endswith(found['text']))
        self.assertEqual((found['count'], found['folder'], found['file']), (1, str(home), str(home / '待处理批注.md')))
        for text in ('摘要写短一些', str(home / '正文/新稿_v0002.md'), str(home / '正文/outputs/revision_ledger.jsonl'), str(home / '材料/s_v0002.docx')):
            self.assertIn(text, saved)
        # 照说明写入新版和处理记录后，批注不再列出，新版自动生成 Word
        target = home / '正文/新稿_v0002.md'
        target.write_text((home / '正文/新稿_v0001.md').read_text(encoding='utf-8') + '\n\n补一句。', encoding='utf-8')
        os.utime(target, (time.time() - 5,) * 2)
        event = json.loads(re.search(r'```json\n(.*?)\n```', saved, re.S)[1])
        ledger = home / '正文/outputs/revision_ledger.jsonl'
        ledger.parent.mkdir(exist_ok=True)
        ledger.write_text(json.dumps(event | dict(comment_id='cmt-1'), ensure_ascii=False) + '\n', encoding='utf-8')
        self.call(f'/p/{paper}/comments')
        self.assertTrue(target.with_suffix('.docx').is_file())
        self.assertIn('不需要改稿', (home / '待处理批注.md').read_text(encoding='utf-8'))
        self.assertIn('摘要写短一些', self.call(f'/p/{paper}/brief?all=1')['text'])
        # 作者自己写的同名文件保持原样
        (home / 'AGENTS.md').write_text('我的规则', encoding='utf-8')
        self.call(f'/p/{paper}/manage', dict(action='rename-document', document=extra, name='材料二'))
        self.assertEqual((home / 'AGENTS.md').read_text(encoding='utf-8'), '我的规则')
        self.assertIn('材料二', self.call(f'/p/{paper}/brief?all=1')['text'])

    def test_edit_manage_and_errors(self):
        paper = self.load(sample.main_paper(), 'main', 'a.docx')['paper']
        self.call('/api/import?role=main&filename=a.doc', b'x', status=415)
        self.assertIn('旧版', self.call('/api/import?role=main&filename=a.docx', b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1', status=409)['error'])
        self.assertEqual(len(self.call('/api/library')), 1)
        content = self.call(f'/p/{paper}/main/paper')
        self.assertEqual(self.call(f'/p/{paper}/main/save', dict(base=content['files'][-1], edits={'0:0': '新题目'}))['base'], 'a_v0002.docx')
        self.call(f'/p/{paper}/main/save', dict(base=content['files'][-1], edits={'0:0': '再改'}), status=409)
        self.assertEqual(self.call(f'/p/{paper}/manage', dict(action='rename', title='新名称'))['title'], '新名称')
        self.assertIn('新名称', self.call(f'/p/{paper}/main/').decode())
        self.call(f'/p/{paper}/none/', status=404)
        self.call('/p/p-00000000/main/', status=404)
        self.call(f'/p/{paper}/manage', dict(action='explode'), status=400)
        self.call(f'/p/{paper}/manage', dict(action='remove'))
        self.assertEqual(self.call('/api/library'), [])


PAPER = '''---
title: 管道流动
---

## 摘要

由**三维**模型得到$\\alpha_i^2$，见图1和表1[1]。
第二行接在后面。

## 方法

### 网络

$$
\\mathcal{L} = \\frac{1}{N}\\sum_{i=1}^{N} |x_i| \\tag{3}
$$

![](fig/a.png)
图1 结构

![缺图](none.png)

表1 参数

| 名称 | 值 |
|---|---|
| $a\\|b$ | 10^3^ |

- 一项
  1. 子项

```
## 不是标题
```

## 参考文献

[1] 甲. 题名. 2020.
[2] 乙. 题名. 2021.
'''.replace('\\\\', '\\')


class ReviseTest(Served):
    """用一个假命令代替 AI：它读提示词，按 answer.py 中的规则回答。"""

    def setUp(self):
        super().setUp()
        self.script = self.folder / 'answer.py'
        command = [sys.executable, str(self.script)]
        value = shlex.join(command) if os.name != 'nt' else ' '.join(f'"{part}"' for part in command)
        patch = mock.patch.dict(os.environ, {revise.CUSTOM: value})
        patch.start()
        self.addCleanup(patch.stop)

    def answer(self, edits, results, before=''):
        """edits 和 results 中的编号写作 0、1……，运行时换成提示词里的批注编号。"""
        self.script.write_text(f"""import json, re, sys, time
text = sys.stdin.buffer.read().decode('utf-8')
ids = re.findall(r'^## (cmt-\\S+)', text, re.M)
{before}
edits = [dict(comment_id=ids[n], document=d, old=a, new=b) for n, d, a, b in {edits!r}]
results = [dict(comment_id=ids[n], resolution=r, why=w) for n, r, w in {results!r}]
sys.stdout.buffer.write(('说明\\n```json\\n' + json.dumps(dict(edits=edits, results=results), ensure_ascii=False) + '\\n```').encode('utf-8'))
""", encoding='utf-8')

    def example(self):
        url = self.call('/api/example', {})['url']
        paper = url.split('/')[2]
        return paper, [comment['comment_id'] for comment in self.library.paper(paper).main.pending()]

    def begin(self, paper, comments, **values):
        return self.call(f'/p/{paper}/revise', dict(tool='custom', comments=comments, **values))

    def finish(self, paper):
        for _ in range(1000):
            job = self.call(f'/p/{paper}/revise')['job']
            if job['state'] != 'running':
                return job
            time.sleep(.02)
        self.fail('改稿没有结束')

    def test_opens_on_the_paper(self):
        self.call('/', status=303)
        self.assertEqual(self.headers['Location'], '/papers')
        paper, _ = self.example()
        self.call(f'/p/{paper}/supp-1/')
        # 页面先发出，随后才记下上次打开的文件
        for _ in range(200):
            if self.library.setting('last').endswith('/supp-1'):
                break
            time.sleep(.01)
        self.call('/', status=303)
        self.assertEqual(self.headers['Location'], f'/p/{paper}/supp-1/')
        self.call('/papers')

    def test_markdown(self):
        paper, notes = self.example()
        self.assertEqual(len(notes), 4)
        old = '本文方法在高峰时段的效果显著'
        self.answer([(0, 'main', old, '误差降低 26%'), (1, 'main', '不存在的原文', 'x')],
                    [(0, 'applied', '改为数字'), (1, 'applied', '已改'), (2, 'applied', '已改'), (3, 'rejected', '与表1矛盾')],
                    "assert '只改第一处' in text")
        self.begin(paper, notes, note='只改第一处')
        job = self.finish(paper)
        self.assertEqual((job['state'], job['counts']), ('done', dict(applied=1, needs_confirm=2, rejected=1)), job)
        main = self.library.paper(paper).main
        first, second = main.versions()
        self.assertIn(old, main.source(first).read_text(encoding='utf-8'))
        self.assertIn('误差降低 26%', main.source(second).read_text(encoding='utf-8'))
        self.assertEqual(len(main.pending()), 2)
        self.assertIn('没有找到', ''.join(result['why'] for result in main.results().values()))

    def test_word(self):
        made = self.load(sample.main_paper(), 'main', 'a.docx', title='稿')
        paper, page = made['paper'], f'/p/{made["paper"]}/main'
        now = self.call(page + '/api/comments')
        note = dict(comment_id='cmt-1', target_type='document', body='改一处', quote='', created_at='2026-01-01T00:00:00+08:00')
        self.call(page + '/api/comments', dict(comments=[note], base_revision=now['revision']), X_SPV_Token=self.call(page + '/api/state')['live']['csrf_token'])
        main = self.library.paper(paper).main
        draft = revise.WordText(main.versions()[0].read_bytes())
        old = max((''.join(text for _, text in row) for row in draft.rows if all(key for key, _ in row)), key=len)
        self.assertEqual(draft.text.count(old), 1)
        self.answer([(0, 'main', old, old[:2] + '（改后）' + old[2:])], [(0, 'applied', '已改')])
        self.begin(paper, ['cmt-1'])
        self.assertEqual(self.finish(paper)['counts'], dict(applied=1))
        validate(main.versions()[-1].read_bytes())
        self.assertIn('（改后）', revise.WordText(main.versions()[-1].read_bytes()).text)
        self.assertNotIn('（改后）', revise.WordText(main.versions()[0].read_bytes()).text)

    def test_command_line_tools_cannot_reach_the_disk(self):
        codex = ' '.join(revise._invocation(dict(id='codex', command=['codex']), self.folder, True))
        for name in ('features.shell_tool=false', 'features.unified_exec=false', 'mcp_servers={}', '--sandbox read-only'):
            self.assertIn(name, codex)
        claude = revise._invocation(dict(id='claude', command=['claude']), self.folder, True)
        self.assertEqual(claude[claude.index('--tools') + 1], '')
        self.assertIn('--strict-mcp-config', claude)

    def test_nothing_is_saved_when_it_fails(self):
        paper, notes = self.example()
        main = self.library.paper(paper).main
        self.call(f'/p/{paper}/revise', dict(tool='none', comments=notes), status=409)
        self.script.write_text('print("没有 JSON")', encoding='utf-8')
        self.begin(paper, notes)
        self.assertIn('格式', self.finish(paper)['message'])
        # 取消
        self.script.write_text('import time; time.sleep(60)', encoding='utf-8')
        self.begin(paper, notes)
        self.call(f'/p/{paper}/revise', dict(tool='custom', comments=notes), status=409)
        self.call(f'/p/{paper}/revise', dict(action='cancel'))
        self.assertIn('已取消', self.finish(paper)['message'])
        # 改稿期间作者自己存了新版
        flag = self.folder / 'go'
        self.answer([(0, 'main', '本文方法在高峰时段的效果显著', 'x')], [(0, 'applied', '')],
                    f"import os\nwhile not os.path.exists({str(flag)!r}): time.sleep(.02)")
        self.begin(paper, notes)
        main.add_markdown(main.source(main.versions()[-1]).read_text(encoding='utf-8') + '\n\n作者补一句。', main.versions()[-1].name)
        flag.touch()
        self.assertIn('更新的版本', self.finish(paper)['message'])
        self.assertEqual((len(main.versions()), len(main.pending())), (2, 4))


class FakeService(http.server.BaseHTTPRequestHandler):
    """代替联网的 AI 服务，行为由测试通过 server 上的属性指定。"""

    def log_message(self, *args):
        pass

    def reply(self, status, value, mime='application/json', **headers):
        body = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        for name, content in {'Content-Type': mime, 'Content-Length': str(len(body)), **headers}.items():
            self.send_header(name, content)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(200, dict(data=[dict(id='big'), dict(id='small')]))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append((self.path, dict(self.headers), body))
        if self.headers.get('Authorization') != 'Bearer sk-right-0001':
            return self.reply(401, dict(error=dict(message='bad key ' + self.headers.get('Authorization', ''))))
        if self.server.redirect:
            return self.reply(302, b'', Location=self.server.redirect)
        if self.server.plain and 'response_format' in body:
            return self.reply(400, dict(error=dict(message='response_format is not supported')))
        if '连接测试' in body['messages'][0]['content']:
            return self.reply(200, dict(choices=[dict(message=dict(content='{"ok": true}'), finish_reason='stop')]))
        if self.server.wait.wait(30) and self.server.answers:
            text = self.server.answers.pop(0)(body['messages'])
            parts = [dict(choices=[dict(delta=dict(content=text[at:at + 7]))]) for at in range(0, len(text), 7)] + [dict(choices=[dict(delta={}, finish_reason=self.server.end)])]
            self.reply(200, b': keep-alive\n\n' + b''.join(b'data: ' + json.dumps(part).encode() + b'\n\n' for part in parts) + b'data: [DONE]\n\n', 'text/event-stream')


class AmendTest(Served):
    """作者在审阅页上直接修改。"""

    def blocks(self, page):
        found = self.call(f'{page}/passages')
        return found, {block['text']: block for block in found['blocks']}

    def test_word(self):
        body = (sample.paragraph('结果', '1') + sample.paragraph('第一段正文，讲述实验的设置与数据来源。') + sample.paragraph('第二段正文，讲述实验的结果与主要误差。')
                + sample.paragraph('表1 误差') + sample.table([['方法', '误差'], ['甲', '0.2']]) + sample.paragraph('第三段正文，讲述结论与今后的工作安排。'))
        paper = self.load(sample.docx([body]), 'main', 'a.docx', title='稿')['paper']
        page = f'/p/{paper}/main'
        found, by = self.blocks(page)
        self.assertEqual(found['form'], 'word')
        first, second, third = (next(block for text, block in by.items() if text.startswith(name)) for name in ('第一段', '第二段', '第三段'))
        table = next(block for block in found['blocks'] if 'table' in block)
        self.assertEqual(table['table'][1]['cells'][1], [[['0.2', '']]])
        space = self.server.RequestHandlerClass.site.workspace(self.library.paper(paper), self.library.paper(paper).main)
        engine.add_comments(space.state, self.library.paper(paper).main.versions()[-1],
                            [dict(author='', date='', text=text, quote=quote, paragraph='') for text, quote in (('改', '实验的设置'), ('留', '今后的工作'), ('删去的', '主要误差'))])
        ids = {item['body']: item['comment_id'] for item in self.library.paper(paper).main.comments()}
        edits = {first['id']: {'text': ['第一段正文，说明实验的设置与数据来源。'], 'after': '新的一段。\n又一段。'}, second['id']: {'gone': True},
                 table['id']: {'cells': {'1,1': ['0.1']}}}
        reply = self.call(f'{page}/amend', dict(seal=found['seal'], edits=edits, done=[ids['改']]))
        main = self.library.paper(paper).main
        text = wordread.markup(main.versions()[-1], engine.scan_project)
        self.assertEqual((reply['version'], reply['moved']), ('v0002', 1))
        self.assertIn('说明实验的设置与数据来源。\n\n新的一段。\n\n又一段。\n\n表1 误差', text)
        self.assertIn('| 甲 | 0.1 |', text)
        self.assertNotIn('第二段', text)
        # 没处理的批注跟到新版，所在段落已删的留在原版本
        files = {item['body']: item['file'][-10:-5] for item in main.comments()}
        self.assertEqual(files, {'改': 'v0001', '留': 'v0002', '删去的': 'v0001'})
        self.assertEqual({item['body'] for item in main.pending()}, {'留', '删去的'})
        # 旧页面上的改动不会写到新版上
        self.assertIn('刷新', self.call(f'{page}/amend', dict(seal=found['seal'], edits=edits), status=409)['error'])
        now, by = self.blocks(page)
        for wrong in ({'999': {'gone': True}}, {next(iter(by.values()))['id']: {'text': ['a\nb']}}, {}):
            self.call(f'{page}/amend', dict(seal=now['seal'], edits=wrong), status=409)
        self.assertEqual(len(main.versions()), 2)

    def test_word_keeps_formats_and_references(self):
        run = lambda text, extra='': f'<w:r><w:rPr>{extra}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'
        body = ('<w:p>' + run('误差为') + run('0.2', '<w:b/>') + run('。') + run('[1]', '<w:vertAlign w:val="superscript"/>') + '</w:p>'
                '<w:p><w:bookmarkStart w:id="1" w:name="_Ref1"/>' + run('被引用的一段') + '<w:bookmarkEnd w:id="1"/></w:p>'
                '<w:p>' + run('见') + '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> REF _Ref1 </w:instrText></w:r>'
                '<w:r><w:fldChar w:fldCharType="separate"/></w:r>' + run('图1') + '<w:r><w:fldChar w:fldCharType="end"/></w:r>' + run('。') + '</w:p>')
        word = amend.Word(sample.docx([body]))
        first, marked, field = word.list()
        self.assertEqual(first['parts'], [[['误差为', ''], ['0.2', 'b'], ['。', ''], ['[1]', 'sup']]])
        self.assertEqual((marked['fixed'], field['fixed'], field['parts']), (['delete'], [], [[['见', '']], '图1', [['。', '']]]))
        with self.assertRaisesRegex(ValueError, '交叉引用'):
            amend.Word(word.data).apply({marked['id']: {'gone': True}})
        made = amend.Word(word.apply({first['id']: {'text': [['平均误差为', '0.15', '。已核对。', '[1]']]}, field['id']: {'text': ['参见', '，下同。']}})).list()
        self.assertEqual(made[0]['parts'], [[['平均误差为', ''], ['0.15', 'b'], ['。已核对。', ''], ['[1]', 'sup']]])
        # 只有整栏文字时，按前后文字比对，没改的片段保持原样
        plain = amend.Word(amend.Word(word.data).apply({first['id']: {'text': ['误差约为0.2。[2]']}})).list()
        self.assertEqual(plain[0]['parts'], [[['误差约为', ''], ['0.2', 'b'], ['。', ''], ['[2]', 'sup']]])
        self.assertEqual(made[2]['parts'], [[['参见', '']], '图1', [['，下同。', '']]])

    def test_markdown(self):
        text = '---\ntitle: 稿\n---\n\n# 一\n\n第一段 $a|b$ 与**重点**。\n第二行。\n\n- 项一\n- 项二\n\n表1 误差\n\n| 方法 | 误差 |\n|---|---|\n| $|x|$ | 0.2 |\n| 乙 \\| 丙 | 0.3 |\n\n## 二\n\n末段。\n'
        paper = self.load(json.dumps(dict(content=base64.b64encode(text.encode()).decode())).encode(), 'main', 'a.md', title='稿')['paper']
        page = f'/p/{paper}/main'
        found, _ = self.blocks(page)
        self.assertEqual([block['source'] for block in found['blocks'] if 'table' not in block],
                         ['title: 稿', '# 一', '第一段 $a|b$ 与**重点**。\n第二行。', '- 项一', '- 项二', '表1 误差', '## 二', '末段。'])
        ids = {block['source']: block['id'] for block in found['blocks']}
        table = next(block['id'] for block in found['blocks'] if 'table' in block)
        self.call(f'{page}/amend', dict(seal=found['seal'], edits={
            ids['# 一']: {'text': '# 壹'}, ids['- 项一']: {'after': '- 新项'}, ids['- 项二']: {'gone': True}, ids['末段。']: {'after': '再一段。'},
            table: {'cells': {'1,1': ['0.1'], '2,1': ['a|b']}}}))
        main = self.library.paper(paper).main
        made = main.source(main.versions()[-1]).read_text(encoding='utf-8')
        self.assertIn('# 壹\n\n第一段 $a|b$ 与**重点**。\n第二行。\n\n- 项一\n\n- 新项\n\n表1 误差\n\n| 方法 | 误差 |\n|---|---|\n| $|x|$ | 0.1 |\n| 乙 \\| 丙 | a\\|b |\n\n## 二\n\n末段。\n\n再一段。', made)
        main.keep_draft(made + '草稿')
        self.assertTrue(self.call(f'{page}/passages')['draft'])


class ServiceTest(ReviseTest):
    def setUp(self):
        super().setUp()
        self.ai = http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakeService)
        self.ai.calls, self.ai.answers, self.ai.end, self.ai.redirect, self.ai.plain, self.ai.wait = [], [], 'stop', '', False, threading.Event()
        self.ai.wait.set()
        self.ai.daemon_threads = True
        threading.Thread(target=self.ai.serve_forever, kwargs=dict(poll_interval=.02), daemon=True).start()
        self.addCleanup(self.ai.server_close)
        self.addCleanup(self.ai.shutdown)
        self.form = dict(action='save', name='假服务', url=f'http://127.0.0.1:{self.ai.server_port}/v1/chat/completions', key='sk-right-0001', model='big')

    # 父类的测试不重复运行
    test_command_line_tools_cannot_reach_the_disk = test_opens_on_the_paper = test_markdown = test_word = test_nothing_is_saved_when_it_fails = None

    def add(self):
        return self.call('/api/services', self.form)['services'][0]['id']

    def ask(self, paper, notes, service):
        self.call(f'/p/{paper}/revise', dict(tool=service, comments=notes))
        return self.finish(paper)

    def test_key_is_checked_and_kept_private(self):
        self.assertEqual(self.call('/api/services')['services'], [])
        self.assertIn('密钥不正确', self.call('/api/services', self.form | dict(key='sk-wrong-9999'), status=409)['error'])
        self.assertNotIn('sk-wrong', self.call('/api/services', self.form | dict(key='sk-wrong-9999'), status=409)['error'])
        self.assertEqual(self.call('/api/services')['services'], [])
        for url in ('http://example.com/v1', 'ftp://127.0.0.1/', 'example.com', ''):
            self.call('/api/services', self.form | dict(url=url), status=409)
        self.assertEqual(self.call('/api/services', self.form | dict(action='models'))['models'], ['big', 'small'])
        identifier = self.add()
        shown = json.dumps(self.call('/api/services'), ensure_ascii=False)
        self.assertNotIn('sk-right', shown)
        self.assertIn('0001', shown)
        path = self.library.home / 'services.json'
        if os.name != 'nt':
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        paper, _ = self.example()
        self.assertNotIn(b'sk-right', self.library.paper(paper).backup())
        self.assertEqual(self.call(f'/p/{paper}/revise')['chosen'], identifier)
        # 换了地址就要重填密钥，避免把密钥发到别处
        self.call('/api/services', dict(self.form, id=identifier, key='', url='https://example.com/v1'), status=409)
        self.call('/api/services', dict(action='remove', id=identifier))
        self.assertEqual(self.call('/api/services')['services'], [])

    def test_key_is_not_sent_after_a_redirect(self):
        service = services._records(self.library)[0] if self.add() else None
        self.ai.redirect = f'http://127.0.0.1:{self.ai.server_port}/elsewhere'
        with self.assertRaises(services.Failed):
            services.chat(service, [dict(role='user', content='x')])
        self.assertFalse(any('elsewhere' in path for path, *_ in self.ai.calls))

    def test_revise(self):
        self.ai.plain = True  # 不支持指定 JSON 格式的服务
        paper, notes = self.example()
        old = '本文方法在高峰时段的效果显著'
        final = lambda messages: json.dumps(dict(edits=[dict(comment_id=notes[1], document='main', old=old, new='误差降低 26%')],
                                                 results=[dict(comment_id=notes[1], resolution='applied', why='已改')]), ensure_ascii=False)
        service = self.add()
        self.ai.answers = [final]
        self.assertEqual(self.ask(paper, [notes[1]], service)['counts'], dict(applied=1))
        self.assertEqual(len(self.library.paper(paper).main.versions()), 2)
        self.ai.answers, self.ai.end = [final], 'length'
        self.assertIn('截断', self.ask(paper, [notes[0]], service)['message'])
        # 服务迟迟不回答时也能立即取消
        self.ai.wait.clear()
        self.call(f'/p/{paper}/revise', dict(tool=service, comments=[notes[0]]))
        begin = time.time()
        self.call(f'/p/{paper}/revise', dict(action='cancel'))
        self.assertIn('已取消', self.finish(paper)['message'])
        self.assertLess(time.time() - begin, 5)
        self.ai.wait.set()

    def make_project(self):
        root = self.folder / 'project'
        for name, text in {'README.md': '# 训练代码', 'configs/train.json': '{"lr": 0.003}', 'results/test.csv': 'mae\n12.1', 'data/names.csv': '某患者',
                           '.env': 'KEY=1', 'my_password.txt': 'x', 'src/a.py': 'lr = 1'}.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding='utf-8')
        return root

    def test_revise_with_project(self):
        root, (paper, notes) = self.make_project(), self.example()
        found = self.call(f'/p/{paper}/project', dict(path=str(root), exclude='data，*.key'))
        self.assertEqual((found['files'], found['whole']), (4, True))
        self.call(f'/p/{paper}/project', dict(path=str(root / 'none')), status=409)
        self.call(f'/p/{paper}/project', dict(path=os.path.abspath(os.sep)), status=409)
        self.assertIn(str(root.resolve()), self.call(f'/p/{paper}/brief')['text'])
        look = lambda messages: json.dumps(dict(edits=[], results=[], requests=[
            dict(action='search', path='', query='lr', start=1), dict(action='read', path='configs/train.json', query='', start=1), dict(action='read', path='data/names.csv', query='', start=1)]))
        def final(messages):
            self.assertIn('results/', messages[0]['content'])
            self.assertNotIn('names.csv', messages[0]['content'])
            self.assertEqual([message['role'] for message in messages], ['user', 'assistant', 'user'])
            self.assertIn('0.003', messages[2]['content'])
            self.assertNotIn('某患者', messages[2]['content'])
            return json.dumps(dict(edits=[], results=[dict(comment_id=notes[0], resolution='rejected', why='见 configs/train.json')], requests=[]))
        self.ai.answers = [look, final]
        job = self.ask(paper, [notes[0]], self.add())
        self.assertEqual((job['state'], job['round'], job['seen']), ('done', 1, ['configs/train.json']), job)
        # 一直只看不改时停下
        self.ai.answers = [look] * 20
        self.assertIn('多轮', self.ask(paper, [notes[1]], self.call('/api/services')['services'][0]['id'])['message'])
        # 命令行工具用同样的方式查看
        self.script.write_text("""import json, re, sys
text = sys.stdin.buffer.read().decode('utf-8')
note = re.findall(r'^## (cmt-\\S+)', text, re.M)[0]
if '"lr": 0.003' in text:
    print(json.dumps(dict(edits=[], results=[dict(comment_id=note, resolution='rejected', why='x')], requests=[])))
else:
    print(json.dumps(dict(edits=[], results=[], requests=[dict(action='read', path='configs/train.json', query='', start=1)])))
""", encoding='utf-8')
        self.begin(paper, [notes[1]])
        self.assertEqual(self.finish(paper)['counts'], dict(rejected=1))
        self.assertNotIn(str(root).encode(), ZipFile(BytesIO(self.library.paper(paper).backup())).read(f'{paper}/paper.json'))
        self.call(f'/p/{paper}/project', dict(path=''))
        self.assertIsNone(self.library.paper(paper).project())

    def test_project_boundaries(self):
        root = self.make_project()
        (self.folder / 'outside.txt').write_text('机密', encoding='utf-8')
        (root / 'big.txt').write_text('\n'.join(f'第 {number} 行' for number in range(1000)), encoding='utf-8')
        found = project.Project(root, 'data', root / 'src')
        for name in ('../outside.txt', str(self.folder / 'outside.txt'), '.env', 'my_password.txt', 'data/names.csv', 'data', 'src/a.py', 'none'):
            with self.assertRaises(ValueError, msg=name):
                found.read(name)
        if os.name != 'nt':
            (root / 'link.txt').symlink_to(self.folder / 'outside.txt')
            (root / 'names.txt').symlink_to(root / 'data/names.csv')
            for name in ('link.txt', 'names.txt'):
                with self.assertRaises(ValueError):
                    found.read(name)
        self.assertEqual(re.sub('（.*?）', '', found.list()), 'configs/\nresults/\nbig.txt\nREADME.md')
        for word in ('机密', '某患者', 'KEY', 'lr = 1'):
            self.assertEqual(found.search(word), '没有找到')
        self.assertIn('configs/train.json:1:', found.search('LR'))
        self.assertIn('文件名匹配：results/test.csv', found.search(r'test\.csv'))
        self.assertIn('第 401–800 行，共 1000 行', found.read('big.txt', 401))
        # 要隐去的词不分大小写；文件名含有时整个文件都不提供
        (root / 'zhangsan.csv').write_text('1', encoding='utf-8')
        (root / 'cases.txt').write_text('ZhangSan 0.9\n李四 0.8\ncase3 0.7', encoding='utf-8')
        masked = project.Project(root, '', None, 'zhangsan，李四')
        shown = masked.answer(dict(action='read', path='cases.txt', start=1)) + masked.answer(dict(action='search', query='0.9')) + masked.answer(dict(action='search', query='zhangsan')) \
            + masked.answer(dict(action='list', path='')) + masked.overview()
        self.assertNotRegex(shown.lower(), 'zhangsan|李四')
        self.assertIn('case3 0.7', shown)
        with self.assertRaises(ValueError):
            masked.read('zhangsan.csv')
        (root / 'long.txt').write_text('a' * 50000, encoding='utf-8')
        begin = time.time()
        for query in ('(a+)+b', '(a|a)*b', 'a*a*a*b', '[', '.*.*b'):
            found.search(query)
        self.assertLess(time.time() - begin, 4)


class MarkdownTest(Folder):
    def setUp(self):
        super().setUp()
        self.library = Library(self.folder / 'library')
        self.paper, self.main, self.version = self.library.store(PAPER.encode(), 'main', '流动_v2.md', images={'fig/a.png': sample.png()})

    def test_structure(self):
        kinds = [block['kind'] for block in markdown.parse(PAPER)]
        self.assertEqual(kinds, ['title', 'heading', 'text', 'heading', 'heading', 'math', 'image', 'caption', 'image', 'caption', 'caption', 'table',
                                 'item', 'item', 'code', 'heading', 'text', 'text'])
        text = wordread.markup(self.version, engine.scan_project)
        self.assertIn('### 摘要', text)
        self.assertIn('#### 网络', text)
        self.assertIn(r'$\alpha_i^2$', text)
        self.assertIn(r'\displaystyle \mathcal{L} = \frac{1}{N}\sum_{i=1}^{N} |x_i|', text)
        self.assertIn('第二行接在后面', text)
        self.assertNotIn('\n## 不是标题', text)
        self.assertEqual([item[0] for item in wordread.figures(self.version)], ['1'])
        self.assertEqual(wordread.tables(self.version)['表1']['rows'][0], ['名称', '值'])
        report = checks.report(self.paper)[0]
        self.assertEqual((report['figures'], report['tables'], report['references']), (1, 1, 2))

    def test_word_file_is_valid_and_repeatable(self):
        self.assertEqual(markdown.to_docx(PAPER), markdown.to_docx(PAPER))
        with ZipFile(self.version) as archive:
            for name in archive.namelist():
                if name.endswith(('.xml', '.rels')):
                    ElementTree.fromstring(archive.read(name))
        data, lost = wordedit.with_comments(self.version.read_bytes(), [dict(quote='三维', text='说明')])
        self.assertEqual(lost, 0)
        validate(data)

    def test_source_and_pictures_are_kept(self):
        source = self.main.source(self.version).read_text()
        self.assertRegex(source, r'!\[\]\(media/img-[0-9a-f]{16}\.png\)')
        self.assertIn('![缺图](none.png)', source)
        self.assertIsNone(self.main.picture('../../paper.json'))
        self.assertIsNone(self.main.picture('media/../../../paper.json'))
        with ZipFile(BytesIO(self.paper.backup())) as archive:
            names = archive.namelist()
        self.assertTrue(any(name.endswith('_v0001.md') for name in names) and any('/media/img-' in name for name in names))
        with self.assertRaises(ValueError):
            self.main.keep_picture(b'<svg onload="alert(1)"/>')

    def test_known_files(self):
        self.assertEqual(self.main.known()[hashlib.sha256(PAPER.encode()).hexdigest()], 'v0001')

    def test_drafts_and_versions(self):
        first = self.main.keep_draft('甲', self.version.name)
        with self.assertRaises(ValueError):
            self.main.keep_draft('乙', self.version.name, 'other')
        self.main.keep_draft(None, was=first)
        self.assertIsNone(self.main.draft())
        second = self.main.add_markdown('## 引言\n\n新内容。', self.version.name)
        self.assertEqual(second.stem[-5:], 'v0002')
        with self.assertRaises(ValueError):
            self.main.add_markdown('## 引言\n\n又改。', self.version.name)
        with self.assertRaises(ValueError):
            self.main.add_markdown('\n\n', second.name)

    def test_external_markdown_becomes_a_version(self):
        path = self.main.root / self.version.name.replace('v0001.docx', 'v0002.md')
        path.write_text('## 引言\n\n外部写入。')
        self.assertEqual(len(self.main.versions()), 1)
        os.utime(path, (time.time() - 10,) * 2)
        self.assertEqual(len(self.main.versions()), 2)

    def test_start_writing(self):
        paper, item = self.library.start('A*B_研究', 'zh', '某人')
        self.assertIn('A*B_研究', wordread.markup(item.versions()[0], engine.scan_project))
        _, extra = self.library.start('补充方法', 'supplement', paper=paper.id)
        self.assertEqual(extra.kind, 'supplement')
        for starter in ('en', 'blank'):
            self.library.start('T', starter)
        with self.assertRaises(ValueError):
            self.library.start('T', '../zh')

    def test_formulas(self):
        for source in (r'\frac{\partial u}{\partial t}', r'\begin{cases}1,&x>0\\0&\text{else}\end{cases}', r'\left\|x\right\|_2^2', r"f'(x)", r'L_{\rm in}+x', r'\sqrt[3]{x}'):
            ElementTree.fromstring(f'<r xmlns:m="m" xmlns:w="w">{texmath.omml(source)}</r>')
        for source in (r'\unknown{x}', 'x_{', r'\frac{a}', '}', r'\left(x', '{' * 200):
            with self.assertRaises(texmath.Unsupported):
                texmath.omml(source)
            self.assertIn('m:oMath', markdown.formula(source))

    def test_preview_escapes_html(self):
        page = markdown.to_html('<script>alert(1)</script> [x](javascript:alert(1)) ![a](x" onerror="y)\n\n![](x"y)')
        self.assertNotIn('<script', page)
        self.assertNotIn('javascript', page)
        self.assertNotIn('onerror="', page)

    def test_encodings(self):
        self.assertEqual(markdown.decode('中文\r\n稿'.encode('gb18030')), '中文\n稿')
        with self.assertRaises(ValueError):
            markdown.decode(b'\0\1\2')

    def test_awkward_input_is_quick(self):
        for text in ('*' * 20000, '[' * 5000, '$' * 5001, '|' * 3000 + '\n|-|', '`' * 9999, '<!--' * 2000, '_a' * 5000, '![' * 4000):
            begin = time.time()
            markdown.to_html(text)
            self.assertLess(time.time() - begin, 2, text[:4])


class ThemeTest(unittest.TestCase):
    def test_contrast(self):
        """每个主题的正文、次要文字和提示色都满足 WCAG AA（4.5:1）。"""
        def light(code):
            parts = [int(code[index:index + 2], 16) / 255 for index in (1, 3, 5)]
            parts = [part / 12.92 if part <= .04045 else ((part + .055) / 1.055) ** 2.4 for part in parts]
            return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]
        css = (STATIC / 'themes.css').read_text(encoding='utf-8')
        shared = dict(re.findall(r'--([\w-]+): (#[0-9a-f]{6})', css.split('html[', 1)[0]))
        names = re.findall(r'html\[data-theme="(\w+)"\] \{(.*?)\}', css, re.S)
        registered = set(re.findall(r"\['(\w+)', '", (STATIC / 'theme.js').read_text(encoding='utf-8'))) - {'auto'}
        self.assertEqual({name for name, _ in names}, registered)
        for name, block in names:
            values = {**shared, **dict(re.findall(r'--([\w-]+): (#[0-9a-f]{6})', block))}
            values.setdefault('accent-fill', values['accent'])
            pairs = [(ink, back) for ink in ('ink', 'ink-2', 'ink-3', 'accent') for back in ('bg-app', 'bg-rail', 'bg-paper', 'bg-subtle')]
            pairs += [('accent', 'accent-soft'), ('ink', 'accent-soft'), ('amber', 'amber-bg'), ('del-ink', 'del-bg'), ('ins-ink', 'ins-bg'), ('ink', 'mark'),
                      ('on-accent', 'accent-fill'), ('ref-figure', 'bg-paper'), ('ref-table', 'bg-paper'), ('ref-cite', 'bg-paper'), ('del-ink', 'bg-paper'), ('amber', 'bg-paper')]
            for ink, back in pairs:
                high, low = sorted((light(values[ink]), light(values[back])), reverse=True)
                self.assertGreaterEqual((high + .05) / (low + .05), 4.5, f'{name}: {ink} / {back}')


if __name__ == '__main__':
    unittest.main()
