"""把第三方审阅引擎（vendor/scientific_project_viewer，MIT）接到稿件库上。

引擎源文件保持原样，差异都集中在这里：版本次序由文件名决定而不靠相似度推断，
标题按 Word 样式识别，图片支持“图S1”等编号，页面颜色改用主题变量。
"""
from __future__ import annotations

import base64
import hashlib
import html
import re
import sys
from datetime import datetime
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from . import wordread
from .markdown import TEX
from .ooxml import MATH, DocxError, stamp

ENGINE = Path(__file__).resolve().parent / 'vendor' / 'scientific_project_viewer'
sys.path.insert(0, str(ENGINE / 'scripts'))
import history_extractor  # noqa: E402
import live_server  # noqa: E402
import paperdiff_omml  # noqa: E402
import rich_render  # noqa: E402
import scan_project  # noqa: E402
sys.path.pop(0)

# 公式文本里的花括号是集合符号，不转义会被 KaTeX 当作分组而消失
paperdiff_omml._UNICODE_TO_LATEX.update({'{': r'\{', '}': r'\}'})


def use_katex() -> None:
    """公式输出源码，由浏览器中的 KaTeX 排版；离线网页不调用，保留引擎自带的 HTML 公式。"""
    rich_render.render_latex_expr = lambda expression: f'<span data-tex>{html.escape(expression)}</span>'


@lru_cache(maxsize=256)
def _markup(key):
    try:
        return wordread.markup(Path(key[0]), scan_project)
    except (OSError, ValueError, KeyError, RuntimeError, SyntaxError, ImportError):
        return None


def _figures(entry):
    try:
        found = wordread.figures(entry.abs_path)
    except (OSError, ValueError, KeyError, RuntimeError, SyntaxError):
        return []
    items = []
    for number, member, data, mime in found:
        parsed = scan_project.parse_figure_label('Fig ' + number)
        if parsed:
            uri = f'data:{mime};base64,' + base64.b64encode(data).decode()
            items.append(scan_project.FigureItem(
                parsed[0], parsed[1], f'{entry.rel_path}!/{member}', entry.abs_path, len(data), entry.mtime, True,
                'Word · ' + mime.split('/')[1].upper(), uri, uri, embedded=True))
    return items


def _pick(root, entries, meta, manuscript_override=None, baseline_override=None):
    """版本次序完全由文件名中的编号决定。"""
    by_name = {entry.rel_path: entry for entry in entries}
    current = by_name[manuscript_override]
    family = re.sub(r'\d{4}\.docx$', '', current.rel_path)
    history = [entry for entry in entries if re.fullmatch(re.escape(family) + r'\d{4}\.docx', entry.rel_path)
               and entry.rel_path <= current.rel_path]
    history.sort(key=lambda entry: entry.rel_path, reverse=True)
    text = scan_project.read_manuscript_text(root, current.abs_path) or ''
    language, _ = scan_project.detect_lang_and_count(text, current.name)
    rows = []
    for entry in history:
        content = scan_project.read_manuscript_text(root, entry.abs_path) or ''
        entry.lang = language
        entry.word_count = scan_project.detect_lang_and_count(content, entry.name)[1]
        moment = datetime.fromtimestamp(entry.mtime)
        rows.append(dict(rel=entry.rel_path, sha256=hashlib.sha256(entry.abs_path.read_bytes()).hexdigest(), aliases=[],
                         date=moment.date().isoformat(), date_source='文件时间', file_time=moment.isoformat(timespec='seconds'),
                         word_time='', matched_with='', overlap=None, same_text_as_previous=False))
    meta['word_index'] = dict(counts=dict(docx=len(rows), duplicate_files=0), unreadable=[],
                              languages={language: dict(current=current.rel_path, source='版本号', versions=rows)}, alternatives=[])
    return ({language: current}, {language: history[1]} if len(history) > 1 else {}, {language: history[2:]},
            {language: dict(source='version-number', rel=current.rel_path)})


_serialize = scan_project._serialize_diff_sections


def _sections(sections, sec_reasons, para_reasons, available, *args, **kwargs):
    # 引擎只识别“图1”，补充材料的“图S1”题注上方因此缺图
    result = _serialize(sections, sec_reasons, para_reasons, available, *args, **kwargs)
    shown = {part['embed_fig'] for section in result for part in section['paragraphs'] if part['embed_fig']}
    for section in result:
        for part in section['paragraphs']:
            key = wordread.caption_key(part['plain'].strip())
            label = 'Fig. ' + key[1:] if key.startswith('图') else ''
            if label in available and label not in shown and part['kind'] != 'delete' and part['block_kind'] == 'text':
                part['embed_fig'] = label
                shown.add(label)
    return result


_omml = scan_project.omml_to_latex


def _latex(element):
    # 由 Markdown 生成的公式带有原始 LaTeX，直接使用，避免往返转换走样
    for node in element.iter(MATH + 'oMath'):
        exact = node.get(f'{{{TEX}}}tex')
        if exact:
            return exact
        break
    return _omml(element)


scan_project.omml_to_latex = _latex
scan_project.extract_docx_text_safe = lambda path: _markup(stamp(path))
scan_project.embedded_word_figures = _figures
scan_project.pick_manuscripts = _pick
scan_project._serialize_diff_sections = _sections

# 模板中写死的浅色 -> 主题变量（主题见 static/themes.css）
_PANEL = {'faf9f6': 'rail', 'fcfbf9': 'rail', 'f8f8f6': 'rail', 'f1efea': 'subtle', 'f0eee9': 'subtle', 'f3f4f6': 'subtle', 'eef2f6': 'subtle'}
_TINT = {**dict.fromkeys(('fef7f7', 'fdfbfb'), 'del'), **dict.fromkeys(('f4fbf7', 'f8fcfa'), 'ins'),
         **dict.fromkeys(('fffdf7', 'fffdf8', 'fef9ec', 'fffbf2', 'fffbe6', 'fff8e6', 'fffbeb'), 'amber')}
_INK = {'7a4f01': 'amber', '8a5300': 'amber', 'a64115': 'amber', '165b45': 'ins-ink', '166534': 'ins-ink', 'e8f3ee': 'ins-bg',
        'e8f5ee': 'ins-bg', '57534e': 'ink-2', '374151': 'ink-2', '1d4ed8': 'ref-figure', '0f766e': 'ref-table',
        '4338ca': 'ref-cite', 'fde68a': 'mark', 'b42318': 'del-ink'}


def _theme(match):
    code = match[0].lstrip('#').lower()
    if code in _PANEL:
        return f'var(--bg-{_PANEL[code]})'
    if code in _TINT:
        return f'color-mix(in srgb, var(--{_TINT[code]}-bg) 55%, var(--bg-paper))'
    return f'var(--{_INK[code]})' if code in _INK else match[0]


_TABLES = '''window.deskEngine = {state, currentMs, makeTarget, newComment, saveComments, staleAnchor, scopeLabel, switchView, goToAnchor, loadLiveComments,
        draftOf: key => drafts.get(key)?.body};
      '''


class Template:
    """引擎模板：主题变量、可变接口前缀。提供引擎所需的 read_text。"""

    def read_text(self, encoding='utf-8'):
        text = (ENGINE / 'templates' / 'workbench.html').read_text(encoding='utf-8')
        head, rest = text.split('</style>', 1)
        root_end = head.index('}', head.index(':root'))
        styles = re.sub(r'#[0-9a-fA-F]{6}\b', _theme, head[root_end:])
        styles = re.sub(r'(background(?:-color)?:\s*)#FFFFFF\b', r'\1var(--bg-paper)', styles, flags=re.I)
        rest = rest.replace('color:#b42318', 'color:var(--del-ink)')
        rest = rest.replace('fetch("/api/', 'fetch((window.deskBase || "") + "/api/')
        # 供页面左下角的字数统计读取当前稿
        rest = rest.replace('var DATA = JSON.parse(document.getElementById("workbench-data").textContent);',
                            'var DATA = window.deskData = JSON.parse(document.getElementById("workbench-data").textContent);')
        rest = rest.replace('DATA = fresh;', 'DATA = window.deskData = fresh; dispatchEvent(new Event("desk-data"));')
        rest = re.sub(r'esc\((res|fRes|figRes)\.resolution\)',
                      r'esc(({applied: "已处理", partial: "部分处理", rejected: "不采纳", needs_confirm: "待确认"})[\1.resolution] || \1.resolution)', rest)
        rest = rest.replace('跳过已 applied 回执', '跳过已处理和不采纳的')
        rest = rest.replace('DATA.comment_results?.[c.comment_id]?.resolution !== "applied")',
                            '!["applied", "rejected"].includes(DATA.comment_results?.[c.comment_id]?.resolution))')
        # 表格演进页（static/tables.js）与图件演进共用同一套切换、编辑和重绘时机
        for old, new in (('state.view === "figures"', '(state.view === "figures" || state.view === "tables")'),
                         ('viewName === "figures"', '(viewName === "figures" || viewName === "tables")'),
                         ('function renderFiguresView() {', _TABLES + 'function renderFiguresView() {\n        if (state.view === "tables") { window.deskTables.render(); return; }'),
                         ('document.getElementById("fig-detail-rail").classList.toggle("is-collapsed", !state.railOpen);',
                          'document.querySelectorAll(".fig-detail-rail").forEach(rail => rail.classList.toggle("is-collapsed", !state.railOpen));')):
            assert old in rest, old
            rest = rest.replace(old, new)
        return head[:root_end] + styles + '</style>' + rest


def make_state(document, title: str):
    """为一份文件建立审阅状态；论文名、标识和版本次序都由稿件库给出。"""

    def analyze(root, skip_image_embed=False):
        history = document.versions()
        if not history:
            raise DocxError('没有可读取的版本')
        model = scan_project.analyze_project(root, manuscript_override=history[-1].name, skip_image_embed=skip_image_embed)
        model['project_name'] = f'{title} · {document.name}'
        model['archives'], model['archive_cmd'], model['companions'] = [], '', []
        if not document.linked:
            # 库内文件用固定标识，移动或恢复备份后批注仍然对应
            model['project_id'] = hashlib.sha256(f'{document.paper.id}/{document.id}'.encode()).hexdigest()[:12]
        return model

    state = live_server.LiveWorkbenchState(
        root=document.root, inbox_path=document.inbox, skip_dirs=scan_project.SKIP_DIRS, analyze_fn=analyze,
        payload_fn=scan_project.build_workbench_payload, template_path=Template(),
        diff_fn=scan_project.compute_arbitrary_diff_payload)
    state.asset_fn = scan_project.render_asset_bytes
    if not document.linked:
        state.draft_path = document.inbox.with_name(document.inbox.stem + '.drafts.json')
    return state


def request_handler(state):
    """取引擎为该状态生成的请求处理类；端口只临时占用，立即释放。"""
    server = live_server.create_live_server(state, port=0)
    server.server_close()
    return server.RequestHandlerClass


def _simple_latex(element):
    """离线网页的公式：引擎自带的排版支持的写法较少，花体改为正体，多行公式依次排开。"""
    text = re.sub(r'\\math(?:cal|bb|frak|scr)\b', r'\\mathrm', _omml(element))
    return re.sub(r'\\(?:begin|end)\{(?:aligned|gathered)\}', '', text).replace('\\\\', r'\quad ').strip()


def offline(document, title: str, version: Path) -> str:
    """单文件离线网页；在独立进程中调用，见 offline.py。"""
    history = document.versions()
    scan_project.omml_to_latex = _simple_latex
    model = scan_project.analyze_project(document.root, manuscript_override=version.name)
    model['project_name'] = f'{title} · {document.name}'
    model['archives'], model['archive_cmd'], model['companions'] = [], '', []
    assert version in history
    return scan_project.render_html_document(model, template_path=Template(), share_mode=True)


def import_comments(state, document, version: Path) -> int:
    """把 Word 原生批注转成页面批注。"""
    from .wordedit import AUTHOR
    return add_comments(state, version, [note for note in wordread.native_comments(version) if note['author'] != AUTHOR])


def add_comments(state, version: Path, notes: list[dict]) -> int:
    """按引文找到位置后加入批注；每项含 author、date、text、quote、paragraph。重复的跳过。"""
    if not notes:
        return 0
    _, payload, _ = state.get_snapshot()
    manuscript = payload['manuscripts'][0]
    places = [(section, part, re.sub(r'\s+', '', part['plain'])) for section in manuscript['sections']
              for part in section['paragraphs'] if part['kind'] != 'delete']
    code, current = state.read_comments()
    if code != 200:
        raise ValueError('批注文件无法读取，未加入批注')
    known = {item['comment_id'] for item in current['comments']}
    added = []
    for note in notes:
        digest = hashlib.sha256('\0'.join((note['author'], note['date'], note['text'], note['quote'])).encode()).hexdigest()
        identifier = 'cmt-word-' + digest[:16]
        if identifier in known:
            continue
        known.add(identifier)
        item = dict(comment_id=identifier, target_type='document', body=(f'【{note["author"]}】' * bool(note['author']) + note['text'])[:16000], intent='',
                    file=version.name, content_hash=manuscript['content_hash'], quote=note['quote'][:512],
                    created_at=note['date'] or datetime.now().astimezone().isoformat(timespec='seconds'))
        quote, whole = (re.sub(r'\s+', '', note[name]) for name in ('quote', 'paragraph'))
        ranked = [place for place in places if whole and place[2] == whole] or [place for place in places if quote and quote in place[2]]
        if ranked:
            section, part, _ = ranked[0]
            plain = part['plain']
            pattern = r'\s*'.join(map(re.escape, quote[:400]))
            match = re.search(pattern, plain) if quote else None
            start, end = match.span() if match else (0, 0)
            item.update(target_type='paragraph', section_id=section['id'], section_key=section['key'],
                        section_heading=section['heading'][:256], para_index=part['target_idx'], char_start=start, char_end=end,
                        quote=plain[start:end][:512] if match else plain[:140],
                        prefix=plain[max(0, start - 24):start], suffix=plain[end:end + 24] if match else '')
        clean = live_server.sanitize_comment_item(item)
        if clean:
            added.append(clean)
    if added:
        meta = {key: str(payload.get(key, '')) for key in ('project_id', 'project_name', 'version_tag')}
        code, reply = state.write_comments(current['comments'] + added, current['revision'], meta)
        if code != 200:
            raise ValueError('批注保存失败：' + str(reply.get('error', '')))
    return len(added)


def carry(state, before: dict, pending: set[str]) -> int:
    """作者直接修改并存为新版后，让尚未处理的批注跟到新版的同一位置。

    before 为存新版之前的页面数据。所在段落没有改动、或改动后引文仍在的才移动；其余留在原来的版本上，
    页面会列为前几版的批注。返回移动的条数。
    """
    _, payload, _ = state.get_snapshot()
    old, new = before['manuscripts'][0], payload['manuscripts'][0]
    if old['curr_rel'] == new['curr_rel']:
        return 0

    def flat(manuscript):
        rows = []
        for section in manuscript['sections']:
            rows.append((section, None, '#' + section['heading']))
            rows += [(section, part, part['plain']) for part in section['paragraphs'] if part['kind'] != 'delete']
        return rows

    left, right = flat(old), flat(new)
    match = SequenceMatcher(None, [row[2] for row in left], [row[2] for row in right], autojunk=False)
    where = {}
    for kind, i, j, p, q in match.get_opcodes():
        if kind == 'equal' or kind == 'replace' and j - i == q - p:
            for offset in range(j - i):
                one, other = left[i + offset], right[p + offset]
                if (one[1] is None) == (other[1] is None):
                    where[one[0]['id'], None if one[1] is None else one[1]['target_idx']] = other

    def follow(point, kind):
        index = point.get('para_index') if kind not in ('section', 'heading', 'title') else None
        first = kind == 'gap' and index == 0
        found = where.get((point.get('section_id'), None if first or index is None else index - (kind == 'gap')))
        if not found:
            return None
        section, part, text = found
        moved = dict(point, section_id=section['id'], section_key=section['key'], section_heading=section['heading'][:256])
        if index is not None:
            moved['para_index'] = 0 if first else part['target_idx'] + (kind == 'gap')
        start, end = point.get('char_start') or 0, point.get('char_end') or 0
        if end > start:
            quote = str(point.get('quote') or '')
            places = [item.start() for item in re.finditer(re.escape(quote), text)] if quote else []
            if not places:
                return None
            moved['char_start'] = min(places, key=lambda place: abs(place - start))
            moved['char_end'] = moved['char_start'] + end - start
        return moved

    code, current = state.read_comments()
    if code != 200:
        return 0
    now, changed, comments = datetime.now().astimezone().isoformat(timespec='milliseconds'), 0, []
    for comment in current['comments']:
        kind, moved = comment.get('target_type'), None
        if comment['comment_id'] in pending and comment.get('file') == old['curr_rel'] and comment.get('content_hash') == old['content_hash']:
            if kind == 'document':
                moved = dict(comment)
            elif kind in ('linked', 'range') and comment.get('points'):
                points = [follow(point, 'paragraph') for point in comment['points']]
                moved = dict(comment, points=points) if all(points) else None
            elif kind not in ('figure', 'revision'):
                moved = follow(comment, kind)
        if moved:
            comments.append(dict(moved, file=new['curr_rel'], content_hash=new['content_hash'], updated_at=now))
            changed += 1
        else:
            comments.append(comment)
    if changed:
        meta = {key: str(payload.get(key, '')) for key in ('project_id', 'project_name', 'version_tag')}
        code, _ = state.write_comments(comments, current['revision'], meta)
        return changed if code == 200 else 0
    return 0
