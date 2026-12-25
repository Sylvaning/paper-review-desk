/* 表格演进：与图件演进相同的三栏页面。左边列出各表，中间看表和对比，右边是逐版变化和批注。 */
(() => {
  const {post, make, icon, here, outcomes} = window.deskReview;
  const engine = window.deskEngine;
  const base = window.deskBase;
  const squash = text => String(text ?? '').replace(/[\s|\\:*_`$-]+/g, '');

  /* ---------- 比较两版 ---------- */
  /* 给两列项目配对：按相似程度取总分最高的次序配对；两侧空档数量相同时依次配对。返回 [旧序号, 新序号]，没有对应的为 -1。 */
  function align(n, m, score) {
    const pairs = [];
    if (n * m > 160000) {
      for (let k = 0; k < Math.max(n, m); k++) pairs.push([k < n ? k : -1, k < m ? k : -1]);
      return pairs;
    }
    const best = Array.from({length:n + 1}, () => new Float64Array(m + 1));
    const value = Array.from({length:n}, (_, i) => Float64Array.from({length:m}, (_, j) => score(i, j)));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) {
      best[i][j] = Math.max(best[i + 1][j], best[i][j + 1], value[i][j] > 0 ? value[i][j] + best[i + 1][j + 1] : 0);
    }
    let i = 0, j = 0, gone = [], fresh = [];
    const flush = () => {
      if (gone.length === fresh.length) gone.forEach((item, k) => pairs.push([item, fresh[k]]));
      else pairs.push(...gone.map(item => [item, -1]), ...fresh.map(item => [-1, item]));
      gone = []; fresh = [];
    };
    while (i < n || j < m) {
      if (i < n && j < m && value[i][j] > 0 && best[i][j] === value[i][j] + best[i + 1][j + 1]) { flush(); pairs.push([i++, j++]); }
      else if (j >= m || (i < n && best[i + 1][j] >= best[i][j + 1])) gone.push(i++);
      else fresh.push(j++);
    }
    flush();
    return pairs;
  }
  const number = table => table.title.match(/^\s*(?:续?表|Table)\s*S?\d+(?:[.\-]\d+)*/i)?.[0].replace(/\s/g, '') || '';
  const caption = table => squash(table.title.replace(/^\s*(?:续?表|Table)\s*S?\d+(?:[.\-]\d+)*/i, ''));
  function compare(old, now) {
    const a = old.rows, b = now.rows;
    const wide = rows => Math.max(0, ...rows.map(row => row.length));
    const regular = rows => rows.every(row => row.length === rows[0].length);
    const n = wide(a), m = wide(b);
    // 有合并单元格的表各行格数不同，列只能按位置对应
    const cols = a.length && b.length && regular(a) && regular(b) && !old.spans && !now.spans
      ? align(n, m, (i, j) => {
        const same = a.length === b.length ? a.filter((row, k) => k && row[i] === b[k][j]).length / Math.max(1, a.length - 1) : 0;
        return a[0][i] === b[0][j] ? 1 + same : same >= .5 ? same / 2 : 0;
      })
      : Array.from({length:Math.max(n, m)}, (_, k) => [k < n ? k : -1, k < m ? k : -1]);
    const shared = cols.filter(([i, j]) => i >= 0 && j >= 0);
    const rows = align(a.length, b.length, (i, j) => {
      const same = shared.filter(([p, q]) => (a[i][p] ?? '') === (b[j][q] ?? '')).length / Math.max(1, shared.length);
      return (a[i][0] || '') !== '' && a[i][0] === b[j][0] ? 1 + same : same >= .5 ? same : 0;
    });
    const result = {cols, rows, cells:0, title:caption(old) !== caption(now), moved:number(old) !== number(now) ? [number(old), number(now)] : null};
    for (const [i, j] of rows) if (i >= 0 && j >= 0) for (const [p, q] of shared) if ((a[i][p] ?? '') !== (b[j][q] ?? '')) result.cells++;
    const count = (list, side) => list.filter(pair => pair[side] < 0).length;
    Object.assign(result, {newRows:count(rows, 0), oldRows:count(rows, 1), newCols:count(cols, 0), oldCols:count(cols, 1)});
    result.changed = result.title || ['cells', 'newRows', 'oldRows', 'newCols', 'oldCols'].some(key => result[key]);
    return result;
  }
  function describe(result) {
    const parts = [[result.cells, n => `改动 ${n} 个单元格`], [result.newRows, n => `新增 ${n} 行`], [result.oldRows, n => `删除 ${n} 行`],
      [result.newCols, n => `新增 ${n} 列`], [result.oldCols, n => `删除 ${n} 列`], [result.title, () => '改了题注'],
      [result.moved, ([from, to]) => `编号由 ${from || '无'} 变为 ${to || '无'}`]];
    return parts.filter(([n]) => n).map(([n, say]) => say(n)).join('，') || '没有变化';
  }

  /* ---------- 读取各版 ---------- */
  const cache = new Map();
  let versions = [], lines = [], current = null, failure = '', loading = null, stale = true;
  const view = {mode:'single', from:'', to:''};
  async function read(path) {
    const response = await fetch(`${base}/tables${path}`, {cache:'no-store'});
    if (!response.ok) throw Error('表格读取失败');
    return response.json();
  }
  /* 两组文字共有的比例，按较少的一组计 */
  function overlap(a, b) {
    const left = new Set(a), right = new Set(b);
    return [...left].filter(item => right.has(item)).length / Math.max(1, Math.min(left.size, right.size));
  }
  const pairsOf = text => Array.from({length:Math.max(0, text.length - 1)}, (_, k) => text.slice(k, k + 2));
  const words = table => table.rows.flat().map(squash).filter(text => text.length > 1);
  const alike = (a, b) => overlap(words(a), words(b)) >= .5 || overlap(pairsOf(caption(a)), pairsOf(caption(b))) >= .5;
  /* 把各版中的同一张表连起来：先认题注文字；题注改过的，编号相同或内容相近才算同一张。
     只有编号相同而题注和内容都不像的，是换了一张表。 */
  function trace() {
    lines = [];
    for (const version of versions) {
      const left = Object.entries(cache.get(version));
      const free = new Set(lines);
      const take = same => {
        for (const entry of [...left]) {
          const line = [...free].find(item => same(entry, item));
          if (!line) continue;
          Object.assign(line, {key:entry[0], table:entry[1], last:version});
          line.items.set(version, entry[1]);
          free.delete(line);
          left.splice(left.indexOf(entry), 1);
        }
      };
      take(([, table], line) => caption(table) && caption(table) === caption(line.table));
      take(([key, table], line) => key === line.key && alike(table, line.table));
      take(([, table], line) => overlap(words(table), words(line.table)) >= .6 && words(table).length > 3 && words(line.table).length > 3);
      for (const [key, table] of left) lines.push({key, table, last:version, items:new Map([[version, table]])});
    }
    const latest = versions.at(-1);
    const order = Object.keys(cache.get(latest) || {});
    for (const line of lines) {
      Object.assign(line, {latest, alive:line.last === latest});
      line.steps = versions.map((version, index) => {
        const now = line.items.get(version), old = index ? line.items.get(versions[index - 1]) : undefined;
        if (!now && !old) return null;
        if (!old) return {version, kind:index ? 'new' : 'first', text:index ? '新增这张表' : '最早的版本'};
        if (!now) return {version, before:versions[index - 1], kind:'gone', text:'删除这张表'};
        const result = compare(old, now);
        return {version, before:versions[index - 1], kind:result.changed ? 'edit' : result.moved ? 'move' : 'same', text:describe(result)};
      }).filter(Boolean);
    }
    lines.sort((x, y) => y.alive - x.alive || (x.alive ? order.indexOf(x.key) - order.indexOf(y.key) : 0));
  }
  function load() {
    return loading ??= (async () => {
      do {
        stale = false;
        try {
          versions = await read('');
          await Promise.all(versions.filter(version => !cache.has(version)).map(async version => cache.set(version, await read('/' + version))));
          const kept = current && lines[lines.indexOf(current)]?.key;
          trace();
          failure = '';
          current = null;
          choose(lines.find(line => line.key === kept) || lines[0]);
        } catch (error) { failure = error.message; }
      } while (stale);
      loading = null;
      count.textContent = lines.filter(line => line.alive).length || '';
      if (engine.state.view === 'tables') render();
    })();
  }
  function choose(line) {
    if (current === line) return;
    fixing = null;
    current = line;
    if (!line) return;
    // 默认对比最近一次有改动的前后两版
    const step = line.steps.findLast(item => ['edit', 'gone'].includes(item.kind));
    view.to = step?.kind === 'gone' ? step.version : line.latest;
    view.from = step?.before || versions.at(-2) || '';
    picked = null;
  }

  /* ---------- 与正文中的表格对应 ---------- */
  /* 当前稿中的第几张表：引擎与服务端都按文中次序排列，张数不等时再比对首行文字 */
  function anchor(line) {
    const ms = engine.currentMs();
    if (!ms || !line?.alive) return null;
    const blocks = ms.sections.flatMap(section => section.paragraphs.filter(part => part.block_kind === 'table' && part.kind !== 'delete').map(part => ({section, part})));
    const all = Object.values(cache.get(line.latest));
    const place = all.indexOf(line.table);
    if (blocks.length === all.length) return {ms, ...blocks[place]};
    const head = squash(line.table.rows.find(row => row.some(Boolean))?.join(''));
    const found = blocks.filter(({part}) => head && squash(part.plain).startsWith(head));
    return found.length === 1 ? {ms, ...found[0]} : null;
  }
  const filled = rows => rows.map((row, index) => row.some(Boolean) ? index : -1).filter(index => index >= 0);
  function onTable(comment, spot) {
    if (['document', 'section', 'heading', 'title', 'gap', 'figure'].includes(comment.target_type)) return false;
    return (comment.points || [comment]).some(point => point.section_id === spot.section.id &&
      (comment.target_type === 'revision' ? comment.diff_index === spot.part.idx : point.para_index === spot.part.target_idx));
  }
  /* 写在前几版上的批注没有当前位置，按当时的原文找是哪张表；有两张都像的不列 */
  function wasOn(comment, line) {
    const version = comment.file?.match(/_(v\d{4})\.docx$/)?.[1];
    if (!cache.has(version) || !['table', 'cell', 'paragraph'].includes(comment.target_type)) return false;
    const matches = table => {
      if (comment.prefix && comment.target_type !== 'paragraph') return table.title.slice(0, 128) === comment.prefix;
      const rows = table.rows;
      if (comment.target_type === 'cell') return squash(comment.quote) && squash(rows[filled(rows)[comment.row]]?.[comment.column]) === squash(comment.quote);
      if (comment.quote.startsWith('[表行] ')) {
        const parts = comment.quote.slice(5).split(' | ');
        return rows.some(row => row[0] === parts[0] && parts.slice(1, -1).every(part => row.some(cell => cell && part.endsWith(cell))));
      }
      const quote = squash(comment.quote);
      return quote !== '' && squash(filled(rows).map(index => rows[index].join('')).join('')).startsWith(quote);
    };
    const found = lines.filter(item => item.items.has(version) && matches(item.items.get(version)));
    return found.length === 1 && found[0] === line;
  }
  function notes(line) {
    const spot = anchor(line), now = [], before = [];
    for (const comment of engine.state.comments) {
      if (comment.target_type === 'figure') continue;
      const old = !spot || comment.file !== spot.ms.curr_rel || engine.staleAnchor(comment, spot.ms);
      if (!old && onTable(comment, spot)) now.push(comment);
      else if (old && wasOn(comment, line)) before.push(comment);
    }
    return {spot, now, before};
  }

  /* ---------- 页面 ---------- */
  const list = make('aside', {className:'fig-list-rail'});
  const bar = make('div', {className:'fig-stage-bar'});
  const canvas = make('div', {className:'fig-stage-canvas'});
  const detail = make('aside', {className:'fig-detail-rail', id:'table-detail-rail'});
  const pane = make('section', {className:'view-pane', id:'view-tables'}, list, make('div', {className:'fig-stage'}, bar, canvas), detail);
  document.getElementById('view-figures').after(pane);
  const count = make('span', {className:'tab-count'});
  const tab = make('button', {type:'button', className:'nav-tab'}, '表格演进 ', count);
  tab.dataset.view = 'tables';
  document.querySelector('.nav-tab[data-view="figures"]').after(tab);
  const empty = text => make('div', {className:'empty-msg', textContent:text});
  const option = (value, chosen) => new Option(value, value, false, value === chosen);
  let picked = null, painted = '', fixing = null;

  function names() {
    list.replaceChildren(...lines.map(line => {
      const size = `${line.table.rows.length} 行 ${Math.max(0, ...line.table.rows.map(row => row.length))} 列`;
      const step = line.steps.at(-1);
      const mark = !line.alive ? ['已删除', 'gone'] : versions.length > 1 && step.kind === 'new' ? ['新增', 'new'] : step.kind === 'edit' ? ['有改动', 'edit'] : null;
      const total = notes(line).now.length;
      const label = make('div', {className:'fig-nav-label'}, make('span', {textContent:line.key}));
      const marks = make('span', {className:'table-marks'});
      if (mark) marks.append(make('span', {className:`table-mark is-${mark[1]}`, textContent:mark[0]}));
      if (total) marks.append(make('span', {className:'mark-cmt', textContent:total, title:`${total} 条批注`}));
      label.append(marks);
      const name = line.table.title.replace(/^\s*表\s*S?\d+(?:[.\-]\d+)*[\s.：:]*/, '');
      const button = make('button', {type:'button', className:'fig-nav-btn' + (line === current ? ' is-active' : ''), title:line.table.title},
        make('div', {className:'fig-nav-meta'}, label, make('div', {className:'table-name', textContent:name}), make('div', {className:'fig-nav-size', textContent:size})));
      if (line === current) button.setAttribute('aria-current', 'true');
      button.onclick = () => { choose(line); render(); };
      return button;
    }));
  }

  /* 画一张表。sides 给出每行每列取自哪一版；spot 存在时可以点单元格写批注 */
  function grid({old, now, result, side, spot}) {
    const table = make('table', {className:'desk-table'});
    const main = side === 'old' ? old : now;
    const rich = spot && now === current.table ? rendered(spot) : null;
    const order = now ? filled(now.rows) : [];
    const cols = result?.cols || Array.from({length:Math.max(0, ...main.rows.map(row => row.length))}, (_, k) => [k, k]);
    const rows = result?.rows || main.rows.map((_, k) => [k, k]);
    for (const [i, j] of rows) {
      if (side === 'old' && i < 0 || side === 'now' && j < 0) continue;
      const row = make('tr');
      if (result && i < 0) row.className = 'is-new';
      if (result && j < 0) row.className = 'is-gone';
      let skip = 0;
      const head = !table.tHead;
      for (const [p, q] of cols) {
        if (side === 'old' && p < 0 || side === 'now' && q < 0) continue;
        const before = old?.rows[i]?.[p], after = now?.rows[j]?.[q];
        const own = side === 'old' ? before : after;
        if (side !== 'both' && own === undefined || side === 'both' && before === undefined && after === undefined) continue;
        const cell = make(head ? 'th' : 'td');
        const span = main?.spans?.[side === 'old' ? i : j]?.[side === 'old' ? p : q] || 1;
        if (span > 1) cell.colSpan = span;
        const real = result && i >= 0 && j >= 0 && p >= 0 && q >= 0;
        const differs = result && (real ? (before ?? '') !== (after ?? '') : true);
        const text = () => {
          const source = j >= 0 && q >= 0 ? rich?.[order.indexOf(j)]?.[q] : null;
          return source ? [...source.cloneNode(true).childNodes] : [after || ''];
        };
        if (side === 'both' && differs) {
          if (before) cell.append(make('del', {textContent:before}));
          if (after) cell.append(make('ins', {}, ...text()));
          if (real && !before) cell.prepend(make('del', {textContent:'（空）'}));
          if (real && !after) cell.append(make('ins', {textContent:'（空）'}));
        } else cell.append(...(side === 'old' ? [before || ''] : text()));
        const mine = spot && now === current.table && side !== 'old' && order.includes(j) ? window.deskAmend.value(spot.section, spot.part, order.indexOf(j), q) : undefined;
        if (mine !== undefined) cell.replaceChildren(make('del', {textContent:after || '（空）'}), make('ins', {textContent:mine || '（空）'}));
        if (differs && side !== 'both') cell.classList.add(side === 'old' ? 'is-before' : 'is-after');
        if (spot && now === current.table && side !== 'old' && after !== undefined && order.includes(j)) {
          Object.assign(cell.dataset, {row:order.indexOf(j), column:q});
          cell.title = '点击批注或修改这个单元格';
          if (picked?.row === order.indexOf(j) && picked.column === q) cell.classList.add('is-picked');
        }
        row.append(cell);
      }
      (head ? table.createTHead() : table.tBodies[0] || table.createTBody()).append(row);
    }
    return make('div', {className:'desk-table-wrap'}, table);
  }
  /* 当前稿的单元格沿用正文里的排版（公式、上下标） */
  function rendered(spot) {
    const box = make('template', {innerHTML:spot.part.clean_html || ''});
    return [...box.content.querySelectorAll('tr')].map(row => [...row.cells]);
  }

  function stage() {
    const {spot, now:own} = notes(current);
    const old = current.items.get(view.from), now = current.items.get(view.to);
    const many = versions.length > 1;
    const mode = many ? view.mode : 'single';
    const marked = own.filter(comment => comment.target_type === 'cell').map(comment => `${comment.row},${comment.column}`);
    const key = JSON.stringify([lines.indexOf(current), current.latest, current.key, mode, view.from, view.to, picked, marked, spot?.ms.content_hash, spot?.ms.is_readonly, window.deskAmend.stamp()]);
    if (key === painted) return;
    const same = painted && JSON.stringify(JSON.parse(painted).slice(0, 6)) === JSON.stringify(JSON.parse(key).slice(0, 6));
    const scrolls = same ? [canvas, ...canvas.querySelectorAll('.desk-table-wrap, .fig-compare-body')].map(node => [node.scrollLeft, node.scrollTop]) : [];
    painted = key;

    const controls = make('div', {className:'fig-stage-controls'});
    if (mode !== 'single') {
      for (const [slot, label] of [['from', '旧版'], ['to', '新版']]) {
        const select = make('select', {className:'fig-ver-select'}, ...versions.map(version => option(version, view[slot])));
        select.setAttribute('aria-label', `选择${label}`);
        select.onchange = () => { view[slot] = select.value; render(); };
        controls.append(select);
        if (slot === 'from') controls.append('→');
      }
    }
    if (many) {
      const seg = make('div', {className:'seg'});
      for (const [value, label] of [['single', '当前版'], ['diff', '修订痕'], ['side', '并排对比']]) {
        const button = make('button', {type:'button', className:mode === value ? 'is-active' : '', textContent:label});
        button.dataset.tableMode = value;
        button.setAttribute('aria-pressed', String(mode === value));
        button.onclick = () => { view.mode = value; render(); };
        seg.append(button);
      }
      controls.append(seg);
    }
    if (spot) {
      const jump = make('button', {type:'button', className:'btn-ghost btn-xs', textContent:'在正文中查看'});
      jump.onclick = () => {
        engine.switchView('review');
        engine.goToAnchor(engine.makeTarget(spot.ms, spot.section, 'table', spot.part), 0);
      };
      controls.append(jump);
    }
    const shown = mode === 'single' ? current.table : now || old || current.table;
    bar.replaceChildren(make('span', {className:'fig-stage-name', textContent:shown.title, title:shown.title}), controls);

    const editable = spot && !spot.ms.is_readonly ? spot : null;
    const parts = [];
    if (mode === 'single') {
      if (current.alive) parts.push(grid({now:current.table, side:'now', spot:editable}));
      else parts.push(make('p', {className:'table-summary', textContent:`当前版已没有这张表，下面是 ${current.last} 中的内容。`}), grid({now:current.table, side:'now'}));
    } else if (!old && !now) parts.push(empty('这两版都没有这张表'));
    else {
      const result = old && now ? compare(old, now) : null;
      const summary = make('p', {className:'table-summary', textContent:result ? describe(result) : now ? `${view.from} 中没有这张表，${view.to} 新增` : `${view.to} 中已删除这张表`});
      if (result?.title) summary.append(make('br'), make('del', {textContent:old.title}), ' ', make('ins', {textContent:now.title}));
      parts.push(summary);
      if (mode === 'side') {
        const card = (table, version, side) => make('div', {className:'fig-compare-card'},
          make('div', {className:'fig-compare-head'}, make('span', {className:'fig-compare-badge' + (side === 'now' ? ' fig-compare-badge--curr' : ''), textContent:side === 'now' ? version === current.latest ? '当前版' : '新版' : '旧版'}), make('span', {textContent:version})),
          make('div', {className:'fig-compare-body'}, table ? grid({old, now, result, side, spot:side === 'now' ? editable : null}) : empty('这一版没有这张表')));
        const pair = make('div', {className:'fig-compare-grid'}, card(old, view.from, 'old'), card(now, view.to, 'now'));
        const bodies = [...pair.querySelectorAll('.fig-compare-body')];
        bodies.forEach((body, index) => body.addEventListener('scroll', () => {
          const other = bodies[1 - index];
          if (other.scrollTop !== body.scrollTop) other.scrollTop = body.scrollTop;
          if (other.scrollLeft !== body.scrollLeft) other.scrollLeft = body.scrollLeft;
        }));
        parts.push(pair);
      } else if (result) parts.push(grid({old, now, result, side:'both', spot:editable}));
      else {
        const only = grid({old, now, side:now ? 'now' : 'old', spot:now ? editable : null});
        only.classList.add(now ? 'is-new' : 'is-gone');
        parts.push(only);
      }
    }
    canvas.replaceChildren(...parts);
    for (const node of canvas.querySelectorAll('[data-row]')) if (marked.includes(`${node.dataset.row},${node.dataset.column}`)) node.classList.add('has-note');
    [canvas, ...canvas.querySelectorAll('.desk-table-wrap, .fig-compare-body')].forEach((node, index) => {
      if (scrolls[index]) [node.scrollLeft, node.scrollTop] = scrolls[index];
    });
  }
  canvas.addEventListener('click', event => {
    const cell = event.target.closest('[data-row]');
    if (!cell || !getSelection().isCollapsed) return;
    const row = Number(cell.dataset.row), column = Number(cell.dataset.column);
    fixing = null;
    picked = picked?.row === row && picked.column === column ? null : {row, column};
    // 已在“自己修改”状态时，点单元格就是改
    if (picked && window.deskAmend.on) { fix(); return; }
    render();
    if (picked) detail.querySelector('#table-cmt-input')?.focus();
  });

  /* 直接改选中的单元格 */
  async function fix() {
    const cell = picked;
    if (!await window.deskAmend.start()) return;
    const {spot} = notes(current);
    fixing = cell && spot && window.deskAmend.editor(spot.section, spot.part, cell.row, cell.column, () => { fixing = picked = null; render(); });
    if (cell && !fixing) deskToast('这个单元格不能在网页中直接改，请在 Word 中修改后导入新版', {bad:true});
    render();
    fixing?.focus();
  }

  /* ---------- 右栏 ---------- */
  const draftKey = () => `desk-table-draft:${base}:${current.key}`;
  const draft = {
    get: () => { try { return localStorage.getItem(draftKey()) || ''; } catch { return ''; } },
    set: text => { try { text ? localStorage.setItem(draftKey(), text) : localStorage.removeItem(draftKey()); } catch { /* 存不下时只留在输入框 */ } },
  };
  function history() {
    const block = make('div', {className:'insp-block'}, make('div', {className:'insp-head'}, make('h3', {className:'insp-title', textContent:'演进履历'}), make('span', {className:'insp-sub', textContent:current.key})));
    const tags = {new:'新增', edit:'改动', move:'编号', gone:'删除', first:'起始', same:'未变'};
    const line = step => {
      const body = [make('div', {className:'reason-meta'}, make('span', {className:`r-tag table-mark is-${step.kind}`, textContent:tags[step.kind]}), make('span', {className:'r-ver', textContent:step.version})), make('div', {textContent:step.text})];
      if (!step.before) return make('div', {className:'reason-item'}, ...body);
      const button = make('button', {type:'button', className:'reason-item table-step', title:`对比 ${step.before} 与 ${step.version}`}, ...body);
      if (view.mode !== 'single' && view.from === step.before && view.to === step.version) button.setAttribute('aria-current', 'true');
      button.onclick = () => {
        Object.assign(view, {from:step.before, to:step.version, mode:view.mode === 'single' ? 'diff' : view.mode});
        render();
      };
      return button;
    };
    const steps = [...current.steps].reverse();
    block.append(...steps.filter(step => step.kind !== 'same').map(line));
    const quiet = steps.filter(step => step.kind === 'same').map(step => step.version);
    if (quiet.length) block.append(make('p', {className:'table-quiet', textContent:`没有变化的版本：${quiet.join('、')}`}));
    return block;
  }
  function card(comment) {
    const result = {...window.deskData.comment_results, ...here.results}[comment.comment_id];
    const applied = result?.resolution === 'applied';
    const id = comment.comment_id;
    const button = (className, name, data, text = name) => {
      const node = make('button', {type:'button', className, textContent:text});
      Object.assign(node.dataset, data);
      return node;
    };
    const place = comment.target_type === 'cell' ? `单元格 · 第 ${comment.row + 1} 行 ${comment.column + 1} 列` : comment.target_type === 'table' ? '整张表' : comment.quote?.startsWith('[表行]') ? '表中一行' : engine.scopeLabel(comment);
    const head = make('div', {className:'cmt-head'}, make('span', {className:'cmt-loc', textContent:place}));
    if (engine.state.editingCommentId === id) {
      const area = make('textarea', {className:'cmt-edit-ta', value:engine.draftOf('edit:' + id) ?? comment.body});
      area.dataset.editTa = id;
      return make('div', {className:'cmt-card is-editing'}, head, make('div', {className:'cmt-edit-box'}, area,
        make('div', {className:'cmt-edit-foot'}, button('btn-ghost', '取消', {cancelEdit:'1'}), button('btn-primary', applied ? '保存为追评' : '保存修改', {saveEdit:id}))));
    }
    head.append(make('span', {className:'cmt-actions'}, button('cmt-edit-btn', applied ? '追评' : '编辑', {editCmt:id}), button('cmt-del', '删除', {delCmt:id})));
    const node = make('div', {className:'cmt-card'}, head);
    if (comment.quote && comment.target_type !== 'table') node.append(make('div', {className:'r-quote', textContent:`“${comment.quote.replace(/^\[表行\] /, '').slice(0, 90)}”`}));
    const body = make('div', {className:'cmt-body is-editable', textContent:comment.body, title:'点击修改批注'});
    body.dataset.editCmt = id;
    node.append(body);
    if (result) node.append(make('div', {className:'cmt-tags'}, make('span', {className:'cmt-res', textContent:outcomes[result.resolution] || result.resolution})));
    if (result?.why) node.append(make('div', {className:'r-quote', textContent:`说明：${result.why}`}));
    return node;
  }
  function save(spot) {
    const text = detail.querySelector('#table-cmt-input').value.trim();
    if (!text) return;
    if (text.length > 16000) { deskToast('批注最多 16000 字，请精简后再保存', {bad:true}); return; }
    const target = engine.makeTarget(spot.ms, spot.section, picked ? 'cell' : 'table', spot.part);
    target.prefix = current.table.title.slice(0, 128);
    if (picked) Object.assign(target, picked, {quote:rendered(spot)[picked.row]?.[picked.column]?.textContent.trim() || ''});
    const comment = engine.newComment(target, text, '');
    if (!comment) { deskToast('批注没有保存，请重试', {bad:true}); return; }
    engine.state.comments.push(comment);
    draft.set('');
    detail.querySelector('#table-cmt-input').value = '';
    picked = null;
    engine.saveComments();
    render();
  }
  let openEarlier = null;
  function side() {
    const {spot, now, before} = notes(current);
    const input = detail.querySelector('#table-cmt-input, .cmt-edit-ta');
    const focus = document.activeElement?.matches('#table-cmt-input, .cmt-edit-ta') && detail.contains(document.activeElement) && document.activeElement;
    const caret = focus ? [focus.id, focus.selectionStart, focus.selectionEnd] : null;
    const top = detail.dataset.key === current.key ? detail.scrollTop : 0;
    detail.dataset.key = current.key;
    const block = make('div', {className:'insp-block'}, make('div', {className:'insp-head'}, make('h3', {className:'insp-title', textContent:'表格批注'}), make('span', {className:'insp-sub', textContent:`${now.length} 条`})));
    if (spot && !spot.ms.is_readonly) {
      const area = make('textarea', {id:'table-cmt-input', placeholder:'写下对这张表的修改意见…', value:draft.get()});
      area.setAttribute('aria-label', '表格批注');
      area.oninput = () => draft.set(area.value);
      area.onkeydown = event => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); save(spot); }
      };
      const where = make('div', {className:'table-target'});
      if (picked) {
        const text = rendered(spot)[picked.row]?.[picked.column]?.textContent.trim() || '（空）';
        const clear = make('button', {type:'button', className:'btn-ghost btn-xs', textContent:'改为整张表'});
        clear.onclick = () => { fixing = picked = null; render(); };
        const direct = make('button', {type:'button', className:'btn-ghost btn-xs', id:'fix-table-cell', textContent:'自己改这一格'});
        direct.onclick = fix;
        where.append(make('span', {textContent:`第 ${picked.row + 1} 行 ${picked.column + 1} 列：${text}`}), make('span', {className:'table-picks'}, ...(fixing ? [] : [direct]), clear));
      } else where.append(make('span', {textContent:'针对整张表；点表中的单元格可以只批注或修改那一格'}));
      const button = make('button', {type:'button', className:'btn-primary', id:'save-table-cmt', textContent:'保存批注'});
      button.onclick = () => save(spot);
      block.append(fixing && picked ? make('div', {className:'composer'}, where, fixing.node) : make('div', {className:'composer'}, where, area, make('div', {className:'composer-foot'}, make('span', {className:'cmt-hint', textContent:'Ctrl+Enter 保存'}), button)));
    } else block.append(empty(current.alive ? '没能在正文中对上这张表，请到“文稿审阅”里批注' : '当前版已没有这张表，不能再批注'));
    block.append(...now.map(card));
    if (before.length) {
      const box = make('details', {className:'noise-box table-earlier', open:openEarlier ?? true}, make('summary', {textContent:`前几版的批注 ${before.length} 条`}), ...before.map(card));
      box.firstChild.onclick = () => { openEarlier = !box.open; };
      block.append(box);
    }
    detail.replaceChildren(history(), block);
    detail.scrollTop = top;
    const next = detail.querySelector('.cmt-edit-ta') || caret && detail.querySelector('#table-cmt-input');
    if (next && (caret || !input?.matches('.cmt-edit-ta'))) {
      next.focus({preventScroll:Boolean(caret)});
      if (caret && caret[0] === next.id) next.setSelectionRange(caret[1], caret[2]);
      else next.setSelectionRange(next.value.length, next.value.length);
    }
  }
  function render() {
    if (loading || failure || !lines.length) {
      list.replaceChildren();
      bar.replaceChildren();
      detail.replaceChildren();
      painted = '';
      const message = empty(loading ? '正在读取各版表格…' : failure || '这份稿件里没有表格');
      if (!loading && failure) {
        const retry = make('button', {type:'button', className:'btn-ghost', textContent:'重试'});
        retry.onclick = () => { load(); render(); };
        message.append(make('br'), retry);
      }
      canvas.replaceChildren(message);
      return;
    }
    names();
    stage();
    side();
  }
  window.deskTables = {render, compare, describe};
  addEventListener('desk-data', () => {
    const latest = window.deskData.manuscripts[0]?.curr_rel.match(/_(v\d{4})\.docx$/)?.[1];
    if (latest === versions.at(-1)) return;
    if (loading) stale = true;
    else load();
  });
  // 页面先显示正文，空闲时再读各版表格
  (window.requestIdleCallback || setTimeout)(() => load());
})();
