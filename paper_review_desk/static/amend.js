/* 自己修改：在审阅页上点哪里改哪里，攒几处一起存成新版。改动先留在浏览器里，刷新不丢。 */
(() => {
  const {post, make, icon, here, settledBy} = window.deskReview;
  const engine = window.deskEngine, base = window.deskBase, root = document.documentElement;
  const store = `desk-amend:${base}`;
  const squash = text => String(text ?? '').replace(/[^\p{L}\p{N}]+/gu, '');
  let on = false, data = null, places = new Map(), blocks = new Map(), edits = new Map(), open = null, busy = false, waiting = '';

  /* ---------- 页面上的段落与稿件中的块对应 ---------- */
  /* 两边次序相同，逐个往后找文字一致的块 */
  function match() {
    places = new Map();
    const ms = engine.currentMs();
    if (!data || !ms || ms.is_readonly || ms.curr_rel !== data.base) return;
    const all = data.blocks.map(block => squash(block.text));
    let next = 0;
    const take = (key, fits) => {
      const found = data.blocks.findIndex((block, index) => index >= next && fits(block, index));
      if (found < 0) return;
      next = found + 1;
      places.set(key, data.blocks[found]);
    };
    const reads = text => { const wanted = squash(text); return (block, index) => !block.table && wanted !== '' && all[index] === wanted; };
    for (const section of ms.sections) {
      take(`${section.id}:`, reads(section.heading));
      for (const part of section.paragraphs) {
        if (part.kind !== 'delete') take(`${section.id}:${part.idx}`, part.block_kind === 'table' ? block => block.table : reads(part.plain));
      }
    }
  }
  const keyOf = node => node.matches('.sec-head') ? `${node.closest('[data-sec-block]').dataset.secBlock}:` : `${node.dataset.secId}:${node.dataset.paraIdx}`;
  const targets = () => document.querySelectorAll('#view-review :is(.para-wrap[data-target-idx], .sec-head)');

  /* ---------- 改动 ---------- */
  const values = parts => parts.filter(Array.isArray).map(field => field.map(([text]) => text).join(''));
  /* 一栏的新内容：整栏文字，或逐个格式片段的文字 */
  const flat = value => Array.isArray(value) ? value.join('') : value;
  const same = (a, b) => JSON.stringify([a].flat().map(flat)) === JSON.stringify([b].flat().map(flat));
  function put(id, change) {
    const edit = {...edits.get(id), ...change};
    const block = blocks.get(id);
    for (const [place, value] of Object.entries(edit.cells || {})) {
      if (same(value, original(block, place))) delete edit.cells[place];
    }
    if (edit.cells && !Object.keys(edit.cells).length) delete edit.cells;
    if ('text' in edit && same(edit.text, block.source ?? values(block.parts))) delete edit.text;
    for (const name of ['after', 'gone']) if (!edit[name]) delete edit[name];
    if (['text', 'cells', 'after', 'gone'].some(name => name in edit)) edits.set(id, edit);
    else edits.delete(id);
    keep();
  }
  function original(block, place) {
    const [row, column] = place.split(',').map(Number);
    const parts = block.table.find(item => item.row === row).cells[column];
    return parts.length ? values(parts) : [''];
  }
  function keep() {
    try {
      if (edits.size) localStorage.setItem(store, JSON.stringify({seal:data.seal, base:data.base, edits:[...edits]}));
      else localStorage.removeItem(store);
    } catch { /* 存不下时只留在页面上 */ }
    paint();
  }
  const count = () => [...edits.values()].reduce((sum, edit) => sum + ('text' in edit) + Object.keys(edit.cells || {}).length + (edit.after ? 1 : 0) + (edit.gone ? 1 : 0), 0);
  const words = edit => [[edit.text ?? ''].flat().map(flat).join(''), ...Object.values(edit.cells || {}).map(value => value.map(flat).join('')), edit.after].filter(Boolean).join('\n');

  async function load() {
    const response = await fetch(`${base}/passages`, {cache:'no-store'});
    const found = await response.json();
    if (!response.ok) throw Error(found.error || '读取失败');
    data = found;
    blocks = new Map(found.blocks.map(block => [block.id, block]));
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(store)); } catch { /* 没有保存过 */ }
    edits = new Map(saved?.seal === found.seal ? saved.edits.filter(([id]) => blocks.has(id)) : []);
    if (saved && saved.seal !== found.seal && saved.edits.length) rescue(saved);
    match();
  }
  /* 稿件换了版本，原来的改动对不上位置：把写好的文字交还给用户，由用户决定何时丢掉 */
  function rescue(saved) {
    const {dialog, body} = deskDialog('有几处修改没有存进稿件', 'desk-rescue');
    const text = make('textarea', {readOnly:true, rows:8, value:saved.edits.map(([, edit]) => words(edit) || '（删除一段）').join('\n\n')});
    text.setAttribute('aria-label', '没有存入的文字');
    const copy = make('button', {type:'button', className:'primary btn-primary', textContent:'复制这些文字'}), drop = make('button', {type:'button', textContent:'不需要了'}), later = make('button', {type:'button', textContent:'以后再说'});
    copy.onclick = async () => { copy.textContent = await deskCopy(text.value, dialog) ? '已复制' : '复制失败，请手动选中'; };
    drop.onclick = () => { try { localStorage.removeItem(store); } catch { /* 无需处理 */ } dialog.close(); };
    later.onclick = () => dialog.close();
    body.append(make('p', {className:'note', textContent:`这些是对 ${saved.base.slice(-10, -5)} 的修改，但稿件已有更新的版本。可以复制出来，再改到新版里。`}), text, make('div', {className:'foot'}, drop, later, copy));
    dialog.showModal();
  }
  async function start() {
    if (on) return true;
    toggle.disabled = true;
    try {
      await load();
      if (data.draft) {
        const {dialog, body} = deskDialog('先处理写作页里的草稿', 'desk-draft');
        const go = make('a', {className:'btn-primary', href:`${base}/write`, textContent:'打开写作页'}), no = make('button', {type:'button', textContent:'取消'});
        no.onclick = () => dialog.close();
        body.append(make('p', {className:'note', textContent:'这份稿件在写作页里有还没存为新版的草稿。请先到那里存为新版或放弃，免得两边的修改互相覆盖。'}), make('div', {className:'foot'}, no, go));
        dialog.showModal();
        return false;
      }
      on = true;
      paint();
      return true;
    } catch (error) { deskToast(`不能直接修改：${error.message}`, {bad:true}); return false; }
    finally { toggle.disabled = false; }
  }
  function stop() {
    finish();
    on = false;
    paint();
  }

  /* ---------- 编辑框 ---------- */
  /* Word 的一段：可改的文字分栏，公式、图片、交叉引用夹在中间不能动 */
  function wordField(parts, value) {
    const box = make('div', {className:'amend-field'});
    const fields = [];
    for (const item of parts.length ? parts : [[['', '']]]) {
      if (!Array.isArray(item)) {
        box.append(make('span', {className:'amend-fixed', textContent:item === '\n' ? '↵' : item === '\t' ? '⇥' : item, title:'这一处不能在网页中改'}));
        continue;
      }
      const field = make('span', {className:'amend-text', contentEditable:'true'});
      field.setAttribute('role', 'textbox');
      field.setAttribute('aria-label', '修改文字');
      const text = item.map(([part]) => part).join(''), now = value?.[fields.length] ?? text;
      if (now === text || Array.isArray(now)) field.append(...item.map(([part, format], index) => {
        const run = make('span', {className:format, textContent:Array.isArray(now) ? now[index] : part});
        run.dataset.run = index;
        return run;
      }));
      else field.textContent = now;
      field.runs = item.length;
      field.addEventListener('beforeinput', event => {
        if (['insertParagraph', 'insertLineBreak', 'insertFromDrop'].includes(event.inputType) || event.inputType.startsWith('format')) event.preventDefault();
      });
      field.addEventListener('paste', event => {
        event.preventDefault();
        document.execCommand('insertText', false, event.clipboardData.getData('text/plain').replace(/\s*[\r\n\t]+\s*/g, ' '));
      });
      fields.push(field);
      box.append(field);
    }
    return {node:box, read:() => fields.map(field => {
      const clean = node => node.textContent.replace(/[\r\n\t]+/g, ' ');
      const nodes = [...field.childNodes].filter(node => node.textContent !== '');
      // 片段被浏览器合并或打散时，退回整栏文字，由服务端比对
      const intact = nodes.length > 0 && nodes.every(node => node.dataset?.run !== undefined && !node.querySelector('*')) && new Set(nodes.map(node => node.dataset.run)).size === nodes.length;
      if (!intact) return clean(field);
      return Array.from({length:field.runs}, (_, index) => { const node = nodes.find(item => item.dataset.run === String(index)); return node ? clean(node) : ''; });
    }), focus:() => {
      const last = fields.at(-1);
      if (!last) return;
      last.focus({preventScroll:true});
      getSelection().selectAllChildren(last);
      getSelection().collapseToEnd();
    }};
  }
  function textField(value, label, placeholder = '') {
    const node = make('textarea', {className:'amend-area', value, placeholder});
    node.setAttribute('aria-label', label);
    const fit = () => { node.style.height = 'auto'; node.style.height = `${node.scrollHeight + 2}px`; };
    node.addEventListener('input', fit);
    requestAnimationFrame(fit);
    return {node, read:() => node.value, focus:() => node.focus({preventScroll:true})};
  }
  /* 与这一处有关、还没处理的批注 */
  function related(key, place) {
    const ms = engine.currentMs(), [section, index] = key.split(':');
    const part = ms.sections.find(item => item.id === section)?.paragraphs.find(item => String(item.idx) === index);
    return engine.state.comments.filter(comment => {
      if (engine.staleAnchor(comment, ms) || comment.file !== ms.curr_rel || settledBy(comment.comment_id)) return false;
      if (!part) return ['heading', 'title'].includes(comment.target_type) && comment.section_id === section;
      if (['document', 'section', 'heading', 'title', 'gap', 'figure', 'linked', 'range'].includes(comment.target_type)) return false;
      if (comment.section_id !== section || comment.para_index !== part.target_idx) return false;
      return place ? comment.target_type === 'cell' && `${comment.row},${comment.column}` === place : comment.target_type !== 'cell';
    });
  }
  /* mode：text 改这一处，after 在后面加段；place 为页面上的“行,列” */
  function editor(key, {mode = 'text', place = '', close = finish} = {}) {
    const block = places.get(key), edit = edits.get(block.id) || {};
    let field, commit;
    if (place) {
      const [line, column] = place.split(',').map(Number), row = block.table[line], parts = row?.cells[column];
      if (!parts) return null;
      const slot = `${row.row},${column}`;
      field = wordField(parts, edit.cells?.[slot]);
      commit = () => put(block.id, {cells:{...edits.get(block.id)?.cells, [slot]:data.form === 'markdown' ? field.read().map(flat) : field.read()}});
    } else if (mode === 'after') {
      field = textField(edit.after || '', '新段落', data.form === 'markdown' ? '写新的段落，可用 Markdown；空一行为另一段' : '写新的段落；每行为一段，格式沿用附近的正文');
      commit = () => put(block.id, {after:field.read().trim()});
    } else if (data.form === 'markdown') {
      field = textField(edit.text ?? block.source, '修改这一段');
      commit = () => put(block.id, {text:field.read().trim() ? field.read() : block.source, gone:!field.read().trim()});
    } else {
      field = wordField(block.parts, edit.text);
      commit = () => put(block.id, {text:field.read()});
    }
    const notes = mode === 'after' ? [] : related(key, place);
    const tick = make('input', {type:'checkbox', checked:edit.done?.length !== 0 || !('done' in edit)});
    const node = make('div', {className:'amend-editor'}, field.node);
    if (notes.length) node.append(make('label', {className:'amend-notes'}, tick, make('span', {textContent:`存为新版时，把这里的 ${notes.length} 条批注标为已处理`})));
    const button = (name, className, act) => { const item = make('button', {type:'button', className, textContent:name}); item.onclick = act; return item; };
    const done = () => {
      commit();
      if (notes.length && edits.has(block.id)) {
        const others = (edits.get(block.id).done || []).filter(id => !notes.some(note => note.comment_id === id));
        edits.get(block.id).done = [...others, ...(tick.checked ? notes.map(note => note.comment_id) : [])];
        keep();
      }
    };
    node.append(make('div', {className:'amend-foot'}, make('span', {textContent:'Ctrl+Enter 完成，Esc 取消'}), button('取消', 'btn-ghost', () => close(false)), button('完成', 'btn-primary', () => close(true))));
    node.addEventListener('keydown', event => {
      if (event.isComposing) return;
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(false); }
      if (event.key === 'Enter' && (event.ctrlKey || event.metaKey || place)) { event.preventDefault(); event.stopPropagation(); close(true); }
    });
    return {node, commit:done, focus:field.focus, key};
  }
  function finish(save = true) {
    if (!open) return;
    const last = open;
    open = null;
    if (save) last.commit();
    last.node.remove();
    paint();
  }
  async function begin(key, options) {
    if (busy || !await start()) return;
    finish();
    if (!places.has(key)) { deskToast('这一处不能在网页中直接改，请在 Word 中修改后导入新版', {bad:true}); return; }
    open = editor(key, options);
    if (!open) { deskToast('这个单元格里有多段文字，请在 Word 中修改后导入新版', {bad:true}); return; }
    open.after = options?.mode === 'after' || Boolean(options?.place);
    paint();
    open.focus();
    open.node.scrollIntoView({block:'nearest'});
  }

  /* ---------- 页面上的样子 ---------- */
  const toggle = make('button', {type:'button', id:'desk-amend', className:'btn-ghost', title:'不经过 AI，直接在页面上改文字和表格'}, icon('PencilLine'), '自己修改');
  const badge = make('em', {hidden:true, title:'还没存为新版的修改'});
  toggle.append(badge);
  document.getElementById('btn-open-export').before(toggle);
  toggle.onclick = async () => {
    if (on) { stop(); return; }
    if (!['review', 'tables'].includes(engine.state.view)) engine.switchView('review');
    await start();
  };
  const label = make('strong'), hint = make('span'), publish = make('button', {type:'button', className:'btn-primary', textContent:'存为新版'}), discard = make('button', {type:'button', className:'btn-ghost', textContent:'全部放弃'}), leave = make('button', {type:'button', className:'btn-ghost', textContent:'退出修改'});
  const bar = make('div', {id:'amend-bar', hidden:true}, label, hint, discard, leave, publish);
  bar.setAttribute('role', 'region');
  bar.setAttribute('aria-label', '自己修改');
  document.body.append(bar);
  leave.onclick = stop;
  discard.onclick = () => {
    if (!confirm(`放弃还没存为新版的 ${count()} 处修改？`)) return;
    finish(false);
    edits.clear();
    keep();
  };
  publish.onclick = async () => {
    finish();
    if (!edits.size || busy) return;
    busy = true;
    paint();
    const total = count(), done = [...new Set([...edits.values()].flatMap(edit => edit.done || []))];
    try {
      const reply = await post(`${base}/amend`, {seal:data.seal, edits:Object.fromEntries([...edits].map(([id, {done:_, ...edit}]) => [id, edit])), done});
      here.results = reply.results;
      waiting = reply.version;
      if (reply.moved) engine.loadLiveComments();
      edits.clear();
      keep();
      deskToast(`${total} 处修改已存为 ${reply.version}${done.length ? `，${done.length} 条批注标为已处理` : ''}`, {path:reply.path});
      // 新版由页面自动载入；迟迟没有载入时直接刷新
      setTimeout(() => { if (waiting === reply.version) location.reload(); }, 15000);
    } catch (error) {
      busy = false;
      deskToast(`没有保存：${error.message}`, {bad:true});
      paint();
    }
  };
  /* 只标出改动的部分：两头相同的文字照常显示 */
  function changed(old, now) {
    let head = 0, tail = 0;
    const most = Math.min(old.length, now.length);
    while (head < most && old[head] === now[head]) head++;
    while (tail < most - head && old.at(-1 - tail) === now.at(-1 - tail)) tail++;
    const parts = [now.slice(0, head)];
    if (old.length > head + tail) parts.push(make('del', {textContent:old.slice(head, old.length - tail)}));
    if (now.length > head + tail) parts.push(make('ins', {textContent:now.slice(head, now.length - tail)}));
    return [...parts, now.slice(now.length - tail)];
  }
  function preview(block, edit) {
    const box = make('div', {className:'amend-preview'});
    if ('text' in edit) {
      const line = make('div', {className:'amend-line'});
      if (block.source !== undefined) line.append(...changed(block.source, edit.text));
      else {
        let next = 0;
        const old = values(block.parts);
        line.append(...block.parts.flatMap(item => Array.isArray(item) ? changed(old[next], flat(edit.text[next++])) : [make('span', {className:'amend-fixed', textContent:item})]));
      }
      box.append(line);
    }
    if (edit.after) box.append(...edit.after.split(/\n+/).map(line => make('ins', {className:'is-added', textContent:line})));
    return box;
  }
  function tools(node, key) {
    let box = node.querySelector(':scope > .scope-tools, .sec-h-left > .scope-tools');
    // “题头”是页面给首个标题之前的内容起的名字，稿件中没有
    if (!box || box.querySelector('.amend-open') || node.querySelector('.sec-h-title')?.textContent === '题头') return;
    const add = (name, title, act) => {
      const button = make('button', {type:'button', className:'btn-ghost btn-xs amend-open', textContent:name, title});
      button.onclick = event => { event.stopPropagation(); act(); };
      box.append(button);
    };
    if (!node.matches('.is-table-block')) add('修改', '直接改这里的文字', () => begin(key));
    if (node.matches('.para-wrap')) add('加一段', '在后面加新的段落', () => begin(key, {mode:'after'}));
    if (node.matches('.para-wrap') && !node.matches('.is-table-block')) add('删除', '删除这一段', async () => {
      if (!await start()) return;
      finish();
      const block = places.get(key);
      if (!block || block.fixed.includes('delete')) { deskToast('这一处含有图片、交叉引用或自动编号，请在 Word 中删除后导入新版', {bad:true}); return; }
      put(block.id, {gone:true});
    });
  }
  function paint() {
    root.classList.toggle('desk-amending', on);
    toggle.classList.toggle('is-on', on);
    toggle.setAttribute('aria-pressed', String(on));
    const total = count();
    badge.hidden = !total;
    badge.textContent = total;
    bar.hidden = !on;
    label.textContent = busy ? '正在存为新版…' : total ? `已改 ${total} 处，还没存为新版` : '点任意文字或单元格直接修改';
    hint.textContent = total || busy ? '' : '公式和图片除外';
    publish.disabled = discard.disabled = !total || busy;
    discard.hidden = !total;
    leave.disabled = busy;
    const review = engine.state.view === 'review';
    observer.disconnect();
    for (const node of targets()) {
      const key = keyOf(node);
      if (!engine.currentMs()?.is_readonly) tools(node, key);
      node.querySelectorAll(':scope > .amend-preview, :scope > .amend-undo').forEach(item => item.remove());
      node.querySelectorAll('[data-amended]').forEach(cell => { cell.innerHTML = cell.dataset.amended; delete cell.dataset.amended; });
      const block = on ? places.get(key) : null, edit = block && edits.get(block.id);
      node.classList.toggle('can-amend', Boolean(block));
      node.classList.toggle('is-amended', Boolean(edit && 'text' in edit));
      node.classList.toggle('is-removed', Boolean(edit?.gone));
      node.classList.toggle('is-editing', Boolean(open && open.key === key && !open.after));
      if (edit) {
        const table = node.querySelector('.para-body:not(.para-body--del) .sci-table, .compare-col--after .sci-table') || node.querySelector('.sci-table');
        for (const [slot, value] of Object.entries(edit.cells || {})) {
          const [row, column] = slot.split(',').map(Number), cell = table?.rows[block.table.findIndex(item => item.row === row)]?.cells[column];
          if (!cell) continue;
          cell.dataset.amended = cell.innerHTML;
          cell.replaceChildren(make('del', {textContent:original(block, slot).join('')}), ' ', make('ins', {textContent:value.map(flat).join('') || '（空）'}));
        }
        const undo = make('button', {type:'button', className:'btn-ghost btn-xs', textContent:'撤销这里的修改'});
        undo.onclick = event => { event.stopPropagation(); finish(false); edits.delete(block.id); keep(); };
        node.append(preview(block, edit), make('div', {className:'amend-undo'}, make('span', {textContent:edit.gone ? '将删除这一段' : '已改，还没存为新版'}), undo));
      }
      if (open && review && open.key === key && open.node.parentNode !== node) node.append(open.node);
      else if (open && open.key === key && open.node.parentNode === node) node.append(open.node);
    }
    watch();
    if (engine.state.view === 'tables') window.deskTables.render();
  }
  // 引擎重画正文后，把按钮、改动和正在编辑的内容放回去
  let queued = false;
  const observer = new MutationObserver(records => {
    if (queued || !records.some(record => [...record.addedNodes].some(node => node.nodeType === 1 && (node.matches('.para-wrap, .sec-head, [data-sec-block]') || node.querySelector?.('.para-wrap'))))) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      const active = open && document.activeElement;
      match();
      paint();
      if (active === document.body) open?.focus();
    });
  });
  const watch = () => observer.observe(document.getElementById('view-review'), {childList:true, subtree:true});

  // 修改状态下，点正文就是改；不触发批注
  document.getElementById('view-review').addEventListener('click', event => {
    if (!on || busy || event.target.closest('button, input, label, textarea, .amend-editor, #inspector-rail, #outline-rail')) return;
    const node = event.target.closest('.para-wrap[data-target-idx], .sec-head');
    if (!node || !getSelection().isCollapsed) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.target.closest('del, .compare-col--before, .para-body--del, .inline-fig')) return;
    const cell = event.target.closest('.sci-table :is(td, th)'), key = keyOf(node);
    if (cell) begin(key, {place:`${cell.parentElement.rowIndex},${cell.cellIndex}`});
    else if (!node.matches('.is-table-block')) begin(key);
  }, true);
  addEventListener('desk-data', () => setTimeout(async () => {
    const latest = window.deskData.manuscripts[0]?.curr_rel;
    if (!data || latest === data.base) return;
    waiting = '';
    busy = false;
    if (!on) { data = null; return; }
    finish(false);
    try { await load(); } catch (error) { on = false; deskToast(`不能继续修改：${error.message}`, {bad:true}); }
    paint();
  }));
  addEventListener('keydown', event => {
    if (on && (event.ctrlKey || event.metaKey) && event.key === 's') { event.preventDefault(); publish.click(); }
  });

  /* 表格演进页改单元格 */
  window.deskAmend = {
    get on() { return on; },
    stamp:() => on ? JSON.stringify([...edits].map(([id, edit]) => [id, edit.cells])) : '',
    start,
    editor:(section, part, row, column, close) => {
      const key = `${section.id}:${part.idx}`;
      if (!places.has(key)) return null;
      const made = editor(key, {place:`${row},${column}`, close:save => { if (save) made.commit(); close(); }});
      return made;
    },
    /* 这一格改成了什么；没有改过时为 undefined */
    value:(section, part, row, column) => {
      const block = on && places.get(`${section.id}:${part.idx}`), line = block?.table?.[row];
      return line && edits.get(block.id)?.cells?.[`${line.row},${column}`]?.map(flat).join('');
    },
  };
  paint();
  // 上次有没存为新版的修改：提醒并接着改
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(store)); } catch { /* 没有 */ }
  if (saved?.edits?.length) start();
})();
