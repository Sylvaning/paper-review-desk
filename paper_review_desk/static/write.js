(() => {
  const $ = selector => document.querySelector(selector);
  const text = $('#text'), view = $('#view'), note = $('#note'), publish = $('#publish'), discard = $('#discard'), picker = $('#picture');
  const icon = name => window.lucide?.[name] ? lucide.createElement(lucide[name]) : '';
  window.lucide?.createIcons();
  deskThemeMenu($('#theme'));
  const status = deskStatus();
  let base = '', published = '', kept = '', draft = '', stale = false, busy = false;

  async function call(url, value) {
    const raw = value instanceof Blob;
    const response = await fetch(url, value === undefined ? {cache: 'no-store'} : {method: 'POST', body: raw ? value : JSON.stringify(value),
      headers: {'Content-Type': raw ? 'application/octet-stream' : 'application/json'}});
    const reply = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(reply.error || `操作失败（${response.status}）`);
    return reply;
  }
  function say(message, bad = false) { note.textContent = note.title = message; note.classList.toggle('bad', bad); }
  const version = name => name.slice(-10, -5);
  function describe() {
    const changed = text.value !== published;
    publish.disabled = busy || !changed;
    discard.hidden = !changed;
    if (stale) say(`这份草稿早于 ${version(base)}，存为新版会以草稿内容为准`, true);
    else say(changed ? `${version(base)} 之后有改动 · ${text.value === kept ? '草稿已保存' : '草稿保存中…'}` : `${version(base)} · 没有改动`);
  }

  // 预览
  let drawing, wanted = false;
  async function draw() {
    if (drawing) { wanted = true; return; }
    drawing = true;
    try {
      const {html} = await call('render', {text: text.value});
      view.innerHTML = html;
      for (const node of view.querySelectorAll('[data-tex]')) {
        const source = node.textContent;
        try { katex.render(source, node, {strict: 'ignore', trust: false, displayMode: 'display' in node.dataset, output: 'html'}); }
        catch { node.textContent = source; node.style.color = 'var(--del-ink)'; node.title = '公式写法有误'; }
      }
      follow();
    } catch (error) { say(error.message, true); }
    drawing = false;
    if (wanted) { wanted = false; draw(); }
  }
  const lineAt = place => text.value.slice(0, place).split('\n').length - 1;
  function follow(move = true) {
    const line = lineAt(text.selectionStart);
    const blocks = [...view.querySelectorAll('[data-line]')].filter(node => Number(node.dataset.line) <= line);
    view.querySelector('.here')?.classList.remove('here');
    const block = blocks.reduce((best, node) => !best || Number(node.dataset.line) >= Number(best.dataset.line) ? node : best, null);
    if (!block) return;
    block.classList.add('here');
    const box = block.getBoundingClientRect(), frame = view.getBoundingClientRect();
    if (move && (box.top < frame.top + 20 || box.bottom > frame.bottom - 60)) view.scrollTop += box.top - frame.top - frame.height / 3;
  }
  view.onclick = event => {
    const block = event.target.closest('[data-line]');
    if (!block || getSelection().toString()) return;
    const place = text.value.split('\n').slice(0, Number(block.dataset.line)).join('\n').length + (block.dataset.line === '0' ? 0 : 1);
    text.focus();
    text.setSelectionRange(place, place);
    text.scrollTop = Math.max(0, text.scrollHeight * place / Math.max(1, text.value.length) - text.clientHeight / 3);
    moved();
  };

  // 字数
  function headings() {
    let place = 0, fence = false;
    const found = [];
    for (const line of text.value.split('\n')) {
      if (/^\s{0,3}(```|~~~)/.test(line)) fence = !fence;
      const match = !fence && line.match(/^\s{0,3}(#{1,6})\s+(.*)/);
      if (match) found.push({place, level: match[1].length, title: match[2]});
      place += line.length + 1;
    }
    return found;
  }
  function counts() {
    const all = headings();
    const cut = all.findIndex(item => /^(?:[\d.]+\s*)?(?:references?|bibliography|参考文献)\s*[:：]?$/i.test(item.title.trim()));
    const end = cut < 0 ? text.value.length : all[cut].place;
    const next = cut < 0 ? undefined : all.slice(cut + 1).find(item => item.level <= all[cut].level);
    const rest = next ? text.value.slice(next.place) : '';
    status.count('total', deskPlain(text.value.slice(0, end) + '\n' + rest), cut < 0 ? '' : '不含参考文献');
    const here = all.findLastIndex(item => item.place <= text.selectionStart);
    if (here < 0) return status.count('section', '');
    // 光标在题名处时只算到下一个标题，否则等于全文
    const title = here === 0 && all[0].level === 1 && !all.slice(1).some(item => item.level === 1);
    const after = title ? all[1] : all.slice(here + 1).find(item => item.level <= all[here].level);
    status.count('section', deskPlain(text.value.slice(all[here].place, after?.place)), all[here].title);
  }
  function moved() {
    counts();
    status.count('selection', deskPlain(text.value.slice(text.selectionStart, text.selectionEnd)));
    follow();
  }
  let moving;
  document.addEventListener('selectionchange', () => { if (document.activeElement === text) { clearTimeout(moving); moving = setTimeout(moved, 120); } });

  // 草稿：停止输入后自动保存；存为新版时才产生版本
  let saving, keeping;
  function keep() {
    clearTimeout(saving);
    keeping = (keeping || Promise.resolve()).then(async () => {
      const value = text.value;
      if (value === kept) return;
      const reply = await call('draft', value === published ? {text: null, was: draft} : {text: value, base: stale ? stale : base, was: draft});
      draft = reply.id;
      kept = value;
      status.text('updated', deskTime(Date.now() / 1000), '草稿保存时间');
      describe();
    }).catch(error => { say(`草稿没有保存：${error.message}`, true); throw error; });
    keeping = keeping.catch(() => {});
    return keeping;
  }
  let typing;
  function changed() {
    describe();
    clearTimeout(typing); typing = setTimeout(() => { draw(); counts(); }, 250);
    clearTimeout(saving); saving = setTimeout(keep, 1200);
  }
  text.oninput = changed;
  addEventListener('beforeunload', event => { if (text.value !== kept) event.preventDefault(); });

  publish.onclick = async () => {
    if (publish.disabled) return;
    busy = true;
    publish.disabled = text.readOnly = true;
    say('正在生成新版…');
    try {
      await keep();
      const reply = await call('publish', {text: text.value, base});
      base = reply.base;
      published = kept = text.value;
      draft = '';
      stale = false;
      busy = false;
      describe();
      say(`已存为 ${version(base)}，同时生成了 Word`);
      status.text('updated', deskTime(reply.saved), base);
      deskToast(`已保存 ${version(base)}，同时生成了 Word`, {path: reply.path});
    } catch (error) { busy = false; describe(); say(error.message, true); deskToast(`没有保存：${error.message}`, {bad: true}); }
    text.readOnly = false;
  };
  discard.onclick = async () => {
    if (!confirm(`放弃草稿，回到 ${version(base)}？`)) return;
    stale = false;
    text.value = published;
    await keep();
    describe(); draw(); moved();
  };

  // 工具栏。execCommand 可保留浏览器的撤销记录
  function insert(value, from = text.selectionStart, to = text.selectionEnd) {
    text.focus();
    text.setSelectionRange(from, to);
    if (!document.execCommand('insertText', false, value)) { text.setRangeText(value, from, to, 'end'); changed(); }
  }
  function around(before, after = before, sample = '文字') {
    const {selectionStart: from, selectionEnd: to} = text;
    const chosen = text.value.slice(from, to);
    if (chosen.startsWith(before) && chosen.endsWith(after) && chosen.length > before.length + after.length) return insert(chosen.slice(before.length, -after.length));
    insert(before + (chosen || sample) + after);
    text.setSelectionRange(from + before.length, from + before.length + (chosen || sample).length);
  }
  function lines(change) {
    const from = text.value.lastIndexOf('\n', text.selectionStart - 1) + 1;
    const end = text.value.indexOf('\n', text.selectionEnd);
    const to = end < 0 ? text.value.length : end;
    insert(text.value.slice(from, to).split('\n').map(change).join('\n'), from, to);
  }
  const heading = level => () => lines(line => '#'.repeat(level) + ' ' + line.replace(/^#+\s*/, ''));
  function block(value) {
    const before = text.value.slice(0, text.selectionStart);
    insert((!before || before.endsWith('\n\n') ? '' : before.endsWith('\n') ? '\n' : '\n\n') + value + '\n\n');
  }
  const next = letter => 1 + Math.max(0, ...[...text.value.matchAll(new RegExp(`^${letter}\\s*(\\d+)[\\s:：.]`, 'gm'))].map(match => Number(match[1])));
  async function pictures(files) {
    for (const file of files) {
      try {
        say('正在加入图片…');
        const {src} = await call('media', file);
        block(`![](${src})\n图${next('图')} 图题`);
      } catch (error) { say(error.message, true); return; }
    }
    describe();
  }
  picker.onchange = () => { pictures([...picker.files]); picker.value = ''; };
  text.addEventListener('paste', event => {
    const files = [...event.clipboardData.files].filter(file => file.type.startsWith('image/'));
    if (files.length && !event.clipboardData.getData('text/plain')) { event.preventDefault(); pictures(files); }
  });
  text.addEventListener('dragover', event => { if ([...event.dataTransfer.types].includes('Files')) event.preventDefault(); });
  text.addEventListener('drop', event => {
    const files = [...event.dataTransfer.files];
    if (files.length) { event.preventDefault(); pictures(files.filter(file => file.type.startsWith('image/'))); }
  });
  const layouts = ['', 'only-text', 'only-view'];
  let layout = innerWidth <= 820 ? 1 : 0;
  function arrange(value) { layout = value; document.body.classList.remove('only-text', 'only-view'); if (layouts[value]) document.body.classList.add(layouts[value]); paint(); }
  const tools = [['一级标题', '标题 1', heading(2)], ['二级标题', '标题 2', heading(3)], ['三级标题', '标题 3', heading(4)], null,
    ['加粗（Ctrl+B）', 'Bold', () => around('**')], ['斜体（Ctrl+I）', 'Italic', () => around('*')], ['上标', 'Superscript', () => around('<sup>', '</sup>', '2')], ['下标', 'Subscript', () => around('<sub>', '</sub>', '2')], null,
    ['行内公式', '公式', () => around('$', '$', 'x_i')], ['独立公式', 'Sigma', () => block(`$$\ny = f(x) \\tag{${1 + Math.max(0, ...[...text.value.matchAll(/\\tag\{(\d+)\}/g)].map(match => Number(match[1])))}}\n$$`)],
    ['表格', 'Table2', () => block(`表${next('表')} 表题\n\n| 项目 | 数值 |\n| --- | --- |\n|  |  |`)], ['图片（也可粘贴或拖入）', 'ImagePlus', () => picker.click()],
    ['列表', 'List', () => lines(line => '- ' + line)], ['编号列表', 'ListOrdered', () => lines((line, index) => `${index + 1}. ${line}`)]];
  const views = [];
  function paint() { views.forEach((button, index) => button.setAttribute('aria-pressed', String(index === layout))); }
  for (const tool of tools) {
    if (!tool) { $('#tools').append(document.createElement('hr')); continue; }
    const [title, face, run] = tool;
    const button = Object.assign(document.createElement('button'), {type: 'button', title, onclick: run});
    button.setAttribute('aria-label', title);
    button.append(icon(face) || face);
    button.onmousedown = event => event.preventDefault();
    $('#tools').append(button);
  }
  for (const [index, name] of ['对照', '只写作', '只预览'].entries()) {
    const button = Object.assign(document.createElement('button'), {type: 'button', textContent: name, onclick: () => arrange(index)});
    if (!index) button.className = 'right';
    views.push(button);
    $('#tools').append(button);
  }
  arrange(layout);
  addEventListener('keydown', event => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
    const run = {s: () => publish.click(), b: () => around('**'), i: () => around('*')}[event.key.toLowerCase()];
    if (run && (event.key.toLowerCase() === 's' || document.activeElement === text)) { event.preventDefault(); run(); }
  });

  call('source').then(source => {
    base = source.base;
    published = source.text;
    draft = source.draft?.id || '';
    stale = source.draft && source.draft.base !== base ? source.draft.base : false;
    text.value = kept = source.draft ? source.draft.text : published;
    text.disabled = false;
    status.text('updated', deskTime(source.draft?.saved || source.saved), source.draft ? '草稿保存时间' : base);
    text.focus({preventScroll: true});
    text.setSelectionRange(0, 0);
    describe(); draw(); moved();
  }).catch(error => say(error.message, true));
})();
