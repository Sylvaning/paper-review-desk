(() => {
  const $ = selector => document.querySelector(selector);
  const make = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const icon = name => window.lucide?.[name] ? lucide.createElement(lucide[name]) : '';
  window.lucide?.createIcons();
  deskThemeMenu($('#theme'));
  let papers = [];

  async function call(url, options = {}) {
    const response = await fetch(url, {cache: 'no-store', ...options});
    const value = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(value.error || `请求失败（${response.status}）`);
    return value;
  }
  const manage = (paper, request) => call(`/p/${paper}/manage`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(request)});

  /* 输入或确认；返回文字、true 或 null */
  function ask(title, text, value) {
    const dialog = $('#ask'), input = $('#ask-input');
    $('#ask-title').textContent = title;
    $('#ask-text').textContent = text;
    input.hidden = value === undefined;
    input.value = value ?? '';
    dialog.showModal();
    if (value !== undefined) input.select();
    return new Promise(done => {
      $('#ask-no').onclick = () => dialog.close('');
      dialog.returnValue = '';
      dialog.querySelector('form').onsubmit = event => { event.preventDefault(); dialog.close('yes'); };
      dialog.onclose = () => done(dialog.returnValue !== 'yes' ? null : value === undefined ? true : input.value.trim() || null);
    });
  }
  async function act(work) {
    try { await work(); await load(); } catch (error) { await ask('操作没有完成', error.message); }
  }

  const when = seconds => seconds ? new Date(seconds * 1000).toLocaleString('zh-CN', {year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'}) : '';
  function menu(button, items) {
    deskMenu(button, 'menu', (panel, close) => panel.replaceChildren(...items().map(([name, picture, run, danger]) => {
      const item = typeof run === 'string' ? make('a', {href: run, className: 'button'}) : make('button', {type: 'button', onclick: () => { close(); run(); }});
      item.setAttribute('role', 'menuitem');
      if (danger) item.classList.add('danger');
      item.append(icon(picture), name);
      return item;
    })));
  }
  function row(paper, item) {
    const more = make('button', {type: 'button', className: 'icon', title: '更多操作'}, icon('Ellipsis') || '…');
    more.setAttribute('aria-label', `${item.name}：更多操作`);
    const supplement = paper.documents.filter(other => other.kind !== 'main');
    menu(more, () => [
      ...(item.markdown ? [['继续写作', 'SquarePen', `/p/${paper.id}/${item.id}/write`]] : []),
      ['导入新版本', 'FileUp', () => choose({paper: paper.id, role: `version:${item.id}`})],
      ['重命名', 'Pencil', async () => { const name = await ask('重命名文件', '', item.name); if (name) act(() => manage(paper.id, {action: 'rename-document', document: item.id, name})); }],
      ...(item.kind === 'main' ? [] : [
        ...(item === supplement[0] ? [] : [['上移', 'ArrowUp', () => act(() => manage(paper.id, {action: 'move-document', document: item.id, step: -1}))]]),
        ...(item === supplement.at(-1) ? [] : [['下移', 'ArrowDown', () => act(() => manage(paper.id, {action: 'move-document', document: item.id, step: 1}))]]),
        ['移除', 'Trash2', async () => {
          if (await ask(`移除“${item.name}”？`, item.outside ? '只从清单中移除，原目录中的文件不受影响。' : '文件、批注和处理记录会移到稿件库的 .trash 目录，可手动找回。'))
            act(() => manage(paper.id, {action: 'remove-document', document: item.id}));
        }, true],
      ]),
    ]);
    const line = make('li', {}, make('a', {href: `/p/${paper.id}/${item.id}/`, textContent: item.name, title: item.name}));
    if (item.draft) line.append(make('span', {className: 'badge', textContent: '有草稿'}));
    if (item.pending) line.append(make('span', {className: 'badge', textContent: `${item.pending} 条待处理`}));
    line.append(make('span', {className: 'meta', textContent: `${item.version || '无版本'} · ${when(item.updated)}`}), more);
    return line;
  }
  function card(paper) {
    const waiting = paper.documents.reduce((sum, item) => sum + item.pending, 0);
    const more = make('button', {type: 'button', className: 'icon', title: '更多操作'}, icon('Ellipsis') || '…');
    more.setAttribute('aria-label', `${paper.title}：更多操作`);
    const files = make('ul', {hidden: !opened.has(paper.id)}, ...paper.documents.map(item => row(paper, item)));
    menu(more, () => [
      [files.hidden ? '管理文件' : '收起文件', 'Files', () => { files.hidden = !files.hidden; opened[files.hidden ? 'delete' : 'add'](paper.id); }],
      ['导入补充文件', 'FilePlus2', () => choose({paper: paper.id, role: 'supplement'})],
      ['新写补充文件', 'SquarePen', () => begin(paper)],
      ['从文件夹更新', 'FolderInput', () => chooseFolder({paper: paper.id})],
      ['重命名论文', 'Pencil', async () => { const title = await ask('重命名论文', '', paper.title); if (title) act(() => manage(paper.id, {action: 'rename', title})); }],
      workdir.path ? ['备份到工作路径', 'Archive', async () => {
        try { deskToast('已备份整篇论文', {path: (await send(`/p/${paper.id}/keep`, {kind: 'backup'})).path, download: `/p/${paper.id}/backup.zip`}); }
        catch (error) { deskToast(`备份没有完成：${error.message}`, {bad: true}); }
      }] : ['下载整篇备份', 'Archive', `/p/${paper.id}/backup.zip`],
      ['移除论文', 'Trash2', async () => {
        if (await ask(`移除“${paper.title}”？`, paper.documents.some(item => item.outside) ? '只从清单中移除；工作路径和链接目录中的文件都留在原处。' : '整篇会移到稿件库的 .trash 目录，可手动找回。'))
          act(() => manage(paper.id, {action: 'remove'}));
      }, true],
    ]);
    const parts = make('nav', {}, ...paper.documents.map(item => make('a', {href: `/p/${paper.id}/${item.id}/`, title: `${item.name} ${item.version}`}, item.name,
      ...(item.pending ? [make('em', {textContent: item.pending, title: `${item.pending} 条待处理批注`})] : []))));
    parts.setAttribute('aria-label', `${paper.title} 的文件`);
    const main = paper.documents[0];
    const facts = [waiting ? `${waiting} 条批注待处理` : '', paper.documents.some(item => item.draft) ? '有未存的草稿' : ''].filter(Boolean).join('，');
    const title = make('h2', {}, make('a', {href: `/p/${paper.id}/`, textContent: paper.title}));
    return make('article', {className: 'paper'},
      make('div', {className: 'top'}, make('div', {className: 'name'}, title, make('p', {}, `${main?.version || '无版本'}，${when(paper.updated)}更新`, ...(facts ? [make('strong', {textContent: facts})] : []))),
        make('a', {className: `button${waiting ? ' primary' : ''}`, href: `/p/${paper.id}/`, textContent: waiting ? '处理批注' : '审阅'}), more),
      ...(paper.documents.length > 1 ? [parts] : []), files);
  }
  const opened = new Set();
  async function load() {
    try {
      papers = await call('/api/library');
      document.querySelectorAll('.menu').forEach(node => node.remove());
      $('#welcome').hidden = Boolean(papers.length);
      document.body.classList.toggle('empty-library', !papers.length);
      $('#papers').replaceChildren(...papers.map(card));
      opening(papers);
      importMenu();
    } catch (error) { $('#papers').replaceChildren(make('p', {className: 'empty problem', textContent: error.message})); }
  }
  /* 菜单在每次刷新列表时重建 */
  function importMenu() {
    for (const id of ['#add', '#first-import']) {
      const fresh = $(id).cloneNode(true);
      $(id).replaceWith(fresh);
      menu(fresh, () => [['选择文件', 'FileText', () => choose()], ['选择文件夹', 'FolderOpen', () => chooseFolder()]]);
    }
  }
  $('#example').onclick = async () => {
    $('#example').disabled = true;
    try { location.href = (await send('/api/example', {})).url; }
    catch (error) { deskToast(`示例没有打开：${error.message}`, {bad: true}); $('#example').disabled = false; }
  };

  // 打开网站时默认进入哪里
  async function opening(papers) {
    const box = $('#opening'), pick = $('#opening-set');
    box.hidden = !papers.length;
    if (!papers.length) return;
    try {
      const {value} = await call('/api/entrance');
      const files = papers.flatMap(paper => paper.documents.map(item => [`${paper.id}/${item.id}`, `${paper.title}，${item.name}`]));
      const group = make('optgroup', {label: '总是同一份文件的最新版'}, ...files.map(([id, text]) => make('option', {value: id, textContent: text})));
      pick.replaceChildren(make('option', {value: '', textContent: '上次看的文件的最新版'}), make('option', {value: 'list', textContent: '论文清单（本页）'}), group);
      pick.value = value;
      if (pick.selectedIndex < 0) pick.value = '';
    } catch { box.hidden = true; }
  }
  $('#opening-set').onchange = async event => {
    const pick = event.target;
    try { await send('/api/entrance', {value: pick.value}); deskToast(`以后打开网站时进入：${pick.selectedOptions[0].textContent}`); }
    catch (error) { deskToast(`没有保存：${error.message}`, {bad: true}); }
  };

  // 工作路径
  const send = (url, value) => call(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(value)});
  let workdir = {path: '', home: ''};
  async function place() {
    try { workdir = await call('/api/workdir'); } catch { return; }
    $('#place').hidden = false;
    $('#place').classList.toggle('problem', Boolean(workdir.missing));
    $('#place-name').textContent = workdir.missing ? '工作路径不存在，请重新设置：' : workdir.path ? '工作路径：' : '还没有设置工作路径，文件存放在：';
    $('#place-path').textContent = $('#place-path').title = workdir.path || workdir.home;
    $('#place-set').textContent = workdir.path ? '更改' : '设置';
  }
  $('#place-set').onclick = () => {
    const dialog = $('#workdir'), input = $('#workdir-path'), list = $('#workdir-list'), hint = $('#workdir-note');
    let shown = null, turn = 0;
    const tell = (text, bad = false) => { hint.textContent = text; hint.classList.toggle('problem', bad); };
    async function show(path) {
      const mine = ++turn;
      try {
        const found = await call('/api/folders?' + new URLSearchParams({path}));
        if (mine !== turn) return;
        shown = found;
        input.value = found.path;
        const line = (name, picture, target) => make('button', {type: 'button', onclick: () => show(target)}, icon(picture), name);
        const join = name => found.path.replace(/\/$/, '') + '/' + name;
        list.replaceChildren(...(found.parent ? [line('上一级', 'CornerLeftUp', found.parent)] : []), ...found.folders.map(name => line(name, 'Folder', join(name))),
          ...(found.more ? [make('p', {className: 'note', textContent: `还有 ${found.more} 个没有列出，可直接填写路径。`})] : []));
        list.scrollTop = 0;
        if (found.writable) tell('可点开下级文件夹，也可直接填写路径。填写的文件夹不存在时会新建。');
        else tell('当前账户不能写入这个文件夹，请选其他位置。', true);
        $('#workdir-yes').disabled = !found.writable;
      } catch (error) { if (mine === turn) tell(error.message, true); }
    }
    input.oninput = () => { turn++; $('#workdir-yes').disabled = !input.value.trim(); tell('按“设为工作路径”确认；文件夹不存在时会先询问是否新建。'); };
    async function save(path, create = false) {
      try {
        const reply = await send('/api/workdir', {path, create});
        dialog.close();
        await place();
        deskToast(reply.path ? '已设置工作路径，以后新增的文件自动存到这里' : '已恢复默认，以后新增的文件存到稿件库目录', {path: reply.path || workdir.home});
      } catch (error) {
        if (!create && error.message.startsWith('文件夹不存在')) {
          dialog.close();
          if (await ask('新建这个文件夹？', path)) return save(path, true);
          dialog.showModal();
        } else { if (!dialog.open) dialog.showModal(); tell(error.message, true); }
      }
    }
    dialog.querySelector('form').onsubmit = event => { event.preventDefault(); save(input.value.trim()); };
    $('#workdir-no').onclick = () => dialog.close();
    $('#workdir-reset').hidden = !workdir.path;
    $('#workdir-reset').onclick = () => save('');
    list.replaceChildren();
    dialog.showModal();
    show(workdir.missing ? '' : workdir.path);
  };

  // 新写
  function begin(paper) {
    const dialog = $('#starter');
    $('#starter-title').textContent = paper ? `为“${paper.title}”新写补充文件` : '新写论文';
    $('#new-title').value = paper ? `补充文件 ${paper.documents.length}` : '';
    $('#new-author').value = $('#new-note').textContent = '';
    $('#new-author-row').hidden = $('#new-kind-row').hidden = Boolean(paper);
    $('#new-no').onclick = () => dialog.close();
    dialog.querySelector('form').onsubmit = async event => {
      event.preventDefault();
      const request = {title: $('#new-title').value, author: $('#new-author').value, starter: paper ? 'supplement' : $('#new-kind').value, paper: paper?.id || ''};
      try {
        const made = await send('/api/new', request);
        deskToastNext('已新建，保存在', {path: made.path});
        location.href = made.url;
      }
      catch (error) { $('#new-note').textContent = error.message; }
    };
    dialog.showModal();
    $('#new-title').select();
  }
  $('#new').onclick = $('#first-new').onclick = () => begin();

  // 导入
  let queue = [], preset = {}, busy = false, created = '', images = new Map(), known = {};
  const picker = $('#files'), folder = $('#folder'), importer = $('#importer'), target = $('#target'), note = $('#import-note');
  const isPaper = /\.(?:docx|md|markdown)$/i, isMarkdown = /\.(?:md|markdown)$/i, isImage = /\.(?:png|jpe?g|gif|webp)$/i;
  const supplementName = /补充|附录|附件|supp|appendix|(?:^|[^a-z])S\.?I(?:[^a-z]|$)/i;
  const mainName = /正文|论文|初稿|终稿|定稿|主稿|稿件|main|manuscript|paper|draft|article/i;
  const otherName = /cover[ _-]?letter|投稿信|response|rebuttal|回复|审稿|审查|意见|highlights?|亮点|声明|declaration|checklist|模板|template|笔记|notes?(?:[^a-z]|$)|会议|大纲|outline|abstract|图注|captions?|^(?:readme|changelog|license|contributing|todo|agents|claude|gemini|index)(?:[._-]|$)/i;
  const skippedFolder = /(?:^|\/)(?:\.[^/]*|node_modules|__pycache__|venv|build|dist)\//i;
  const pathOf = file => file.deskPath || file.webkitRelativePath || file.name;
  const bare = name => name.replace(isPaper, '').replace(/\s*\(\d+\)$/, '').replace(/[_\-\s]+20\d{2}[-_.]?\d{2}[-_.]?\d{2}$/, '').replace(/[_\-\s]*(?:v|ver|第)\s*\d+(?:\.\d+)*版?$/i, '') || name;
  const same = text => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
  function choose(options = {}) { preset = options; picker.value = ''; picker.click(); }
  function chooseFolder(options = {}) { preset = options; folder.value = ''; folder.click(); }
  picker.onchange = () => open([...picker.files]);
  folder.onchange = () => open([...folder.files], true);

  /* 每份文件的去向。同一组（主名相同）的文件是同一份稿件的各版，按版本号先后导入。 */
  function roles(index) {
    const paper = papers.find(item => item.id === target.value);
    const before = queue.slice(0, index);
    const main = before.some(entry => entry.role === 'main');
    return [
      ...(paper ? paper.documents.map(item => [`version:${item.id}`, `${item.name} 的新版本`]) : [['main', main ? '正文的后一版' : '正文']]),
      ['supplement', '新的补充文件'],
      ...before.flatMap((entry, place) => entry.role === 'supplement' ? [[`after:${place}`, `“${entry.name}”的后一版`]] : []),
      ['skip', '不导入'],
    ];
  }
  function match() {
    const paper = papers.find(item => item.id === target.value);
    const groups = [...new Set(queue.map(entry => entry.group))].map(key => queue.filter(entry => entry.group === key));
    const documents = new Map();
    if (paper) {
      for (const group of groups) {
        const names = [same(group[0].stem), same(group[0].name)];
        const found = paper.documents.find(item => names.includes(same(item.stem)) || names.includes(same(item.name)));
        if (found && ![...documents.values()].includes(found)) documents.set(group, found);
      }
    }
    // 正文：名称像正文的优先，其次版本多的，再次文字量大的
    const score = group => (mainName.test(group[0].group) ? 1000 : 0) + Math.min(group.length, 50) * 10 + Math.log2(1 + group.at(-1).file.size) / 10;
    const candidates = groups.filter(group => !documents.has(group) && !group[0].supplement && !group[0].other);
    const chosen = [...candidates].sort((a, b) => score(b) - score(a))[0];
    const mainTaken = paper && [...documents.values()].some(item => item.kind === 'main');
    for (const group of groups) {
      const document = documents.get(group) || (paper && !mainTaken && group === chosen ? paper.documents[0] : null);
      const seen = document ? known[document.id] || {} : {};
      const first = group.find(entry => !entry.reason);
      for (const entry of group) {
        entry.found = '';
        if (entry.reason) { entry.role = 'skip'; entry.found = entry.reason; }
        else if (document && seen[entry.hash]) { entry.role = 'skip'; entry.found = `已导入（${seen[entry.hash]}）`; }
        else if (document) entry.role = `version:${document.id}`;
        else if (entry.supplement) entry.role = entry === first ? 'supplement' : `after:${queue.indexOf(first)}`;
        else if (!paper && (group === chosen || !queue.byFolder && !entry.other)) entry.role = 'main';
        else { entry.role = 'skip'; entry.found = entry.other ? '不像论文文件' : '没有匹配上，可手动指定'; }
      }
    }
    if (paper && preset.role) {
      const usable = queue.filter(entry => !entry.reason);
      usable.forEach((entry, index) => {
        entry.found = '';
        entry.role = preset.role === 'supplement' && index && entry.group === usable[0].group ? `after:${queue.indexOf(usable[0])}` : preset.role;
      });
    }
  }
  function draw() {
    const paper = papers.find(item => item.id === target.value);
    $('#title-row').hidden = Boolean(paper);
    importer.querySelector('tbody').replaceChildren(...queue.map((entry, index) => {
      const options = roles(index);
      if (!options.some(([id]) => id === entry.role)) entry.role = 'skip';
      const role = make('select', {disabled: busy || entry.done, onchange: () => { entry.role = role.value; entry.found = ''; draw(); }}, ...options.map(([id, name]) => new Option(name, id, false, id === entry.role)));
      role.setAttribute('aria-label', `${entry.path} 的用途`);
      const name = make('input', {value: entry.name, maxLength: 40, hidden: entry.role !== 'supplement', oninput: () => { entry.name = name.value; }});
      name.setAttribute('aria-label', `${entry.path} 的显示名称`);
      const state = make('span', {className: `state${entry.bad ? ' bad' : ''}`, textContent: entry.state || entry.found || ''});
      const line = make('tr', {}, make('td', {textContent: entry.path, title: entry.path}), make('td', {}, role), make('td', {}, name, state));
      line.classList.toggle('skipped', entry.role === 'skip');
      return line;
    }));
    const wanted = queue.filter(entry => entry.role !== 'skip' && !entry.done).length;
    const missing = !paper && !created && wanted && !queue.some(entry => entry.role === 'main');
    note.textContent = missing ? '新论文需要一份正文。' : !queue.length ? '没有找到 .docx 或 .md 文件。' : wanted ? `将导入 ${wanted} 份，共找到 ${queue.length} 份。` : '没有需要导入的文件。';
    $('#start').disabled = busy || !wanted || missing;
  }
  async function digest(file) {
    if (!crypto.subtle) return '';
    return [...new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()))].map(byte => byte.toString(16).padStart(2, '0')).join('');
  }
  async function base64(blob) {
    const url = await new Promise((done, failed) => { const reader = new FileReader(); reader.onload = () => done(reader.result); reader.onerror = () => failed(Error('文件无法读取')); reader.readAsDataURL(blob); });
    return url.slice(url.indexOf(',') + 1);
  }
  async function open(files, byFolder = false) {
    if (!files.length || busy) return;
    byFolder ||= files.some(file => file.deskPath);
    const order = new Intl.Collator('zh-CN', {numeric: true});
    created = '';
    files = files.filter(file => !skippedFolder.test('/' + pathOf(file)) && !/^[.~]/.test(file.name));
    images = new Map(files.filter(file => isImage.test(file.name)).map(file => [pathOf(file), file]));
    const root = byFolder && files.length ? pathOf(files[0]).split('/')[0] : '';
    queue = files.filter(file => isPaper.test(file.name)).map(file => {
      const full = pathOf(file), path = root && full.startsWith(root + '/') ? full.slice(root.length + 1) : full;
      const stem = file.name.replace(isPaper, ''), parent = path.includes('/') ? path.slice(0, path.lastIndexOf('/') + 1) : '';
      const supplement = supplementName.test(stem) || supplementName.test(parent) && !mainName.test(stem);
      return {file, full, path, stem, group: parent + bare(file.name), name: bare(file.name).slice(0, 40), supplement, other: otherName.test(stem)};
    });
    // 同名的 Word 与 Markdown 是同一份内容，只取 Word
    const word = new Set(queue.filter(entry => !isMarkdown.test(entry.path)).map(entry => entry.path.replace(isPaper, '')));
    for (const entry of queue) if (isMarkdown.test(entry.path) && word.has(entry.path.replace(isPaper, ''))) entry.reason = '与同名 Word 重复';
    const last = entry => Boolean(entry.reason || entry.other);
    queue.sort((a, b) => last(a) - last(b) || a.supplement - b.supplement || order.compare(a.path, b.path));
    queue.byFolder = byFolder;
    target.replaceChildren(new Option('新论文', ''), ...papers.map(item => new Option(item.title, item.id)));
    target.value = preset.paper || '';
    target.disabled = false;
    async function settle() {
      known = {};
      if (target.value) {
        note.textContent = '正在与已有文件比对…';
        $('#start').disabled = true;
        const chosen = target.value;
        try {
          const [seen] = await Promise.all([call(`/p/${chosen}/known`), ...queue.map(async entry => { entry.hash ??= await digest(entry.file); })]);
          if (target.value !== chosen) return;
          known = seen;
        } catch (error) { note.textContent = error.message; return; }
      }
      match();
      draw();
    }
    target.onchange = () => { preset = {}; settle(); };
    $('#start').hidden = false;
    $('#cancel').textContent = '取消';
    importer.showModal();
    await settle();
    const main = queue.find(entry => entry.role === 'main') || queue[0];
    $('#title').value = root && mainName.test(main?.name || '') && main.name.length < 5 ? root : main?.name || '';
  }
  /* Markdown 中的图片：先按相对位置找，找不到时按文件名找（须唯一） */
  async function payload(entry) {
    if (!isMarkdown.test(entry.file.name)) return entry.file;
    const text = await entry.file.text();
    const wanted = new Set([...text.matchAll(/!\[[^\]]*\]\(\s*(<[^>]+>|(?:[^()\s]|\([^()\s]*\))+)/g), ...text.matchAll(/<img\s[^>]*?src=["']([^"']+)["']/gi)].map(found => found[1].replace(/^<|>$/g, '')));
    const found = {};
    for (const src of wanted) {
      if (/^[a-z][a-z0-9+.-]*:/i.test(src)) continue;
      let clean = src.split(/[?#]/)[0].replaceAll('\\', '/');
      try { clean = decodeURIComponent(clean); } catch { /* 按原样查找 */ }
      const parts = clean.startsWith('/') ? [] : entry.full.split('/').slice(0, -1);
      for (const part of clean.split('/')) { if (part === '..') parts.pop(); else if (part && part !== '.') parts.push(part); }
      const named = [...images].filter(([path]) => path.split('/').at(-1) === clean.split('/').at(-1));
      const file = images.get(parts.join('/')) || (named.length === 1 ? named[0][1] : null);
      if (file) found[src] = await base64(file);
    }
    return JSON.stringify({content: await base64(entry.file), images: found});
  }
  $('#cancel').onclick = () => { if (!busy) importer.close(); };
  importer.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
  importer.querySelector('form').onsubmit = async event => {
    event.preventDefault();
    busy = true;
    target.disabled = true;
    let paper = target.value || created, failed = 0, noted = 0, last;
    let main = queue.find(entry => entry.role === 'main' && entry.done)?.document || '';
    const work = queue.filter(entry => entry.role !== 'skip' && !entry.done).sort((a, b) => (b.role === 'main') - (a.role === 'main'));
    for (const entry of work) {
      const [kind, id] = entry.role.split(':');
      const query = new URLSearchParams({filename: entry.file.name, paper, title: $('#title').value, comments: $('#notes').checked ? '1' : '0'});
      const document = kind === 'main' ? main : kind === 'after' ? queue[id].document : id;
      query.set('role', kind === 'supplement' || kind === 'main' && !main ? kind : 'version');
      if (document) query.set('document', document);
      if (kind === 'supplement') query.set('name', entry.name);
      entry.bad = false;
      entry.state = '导入中…';
      draw();
      try {
        if (kind === 'after' && !document) throw Error('它的前一版没有导入成功');
        last = await call('/api/import?' + query, {method: 'POST', headers: {'Content-Type': 'application/octet-stream'}, body: await payload(entry)});
        paper = created = last.paper;
        entry.document = last.document;
        if (kind === 'main') main = last.document;
        entry.done = true;
        entry.state = last.note || `${last.version}${last.comments ? ` · ${last.comments} 条批注` : ''}`;
        if (last.note) { entry.bad = true; noted++; }
      } catch (error) {
        failed++;
        entry.state = error.message;
        entry.bad = true;
        if (kind === 'main' && !main) break;
      }
    }
    busy = false;
    await load();
    if (!failed && !noted && last) deskToastNext(work.length === 1 ? `已导入并保存为 ${last.version}` : `已导入并保存 ${work.length} 份文件`, {path: work.length === 1 ? last.path : last.folder});
    if (!failed && !noted && last) { location.href = work.length === 1 ? last.url : `/p/${paper}/`; return; }
    draw();
    note.textContent = failed ? '有文件没有导入，原因见上。修正后可再次点“开始导入”，已成功的不会重复。' : '已全部导入，有几处需要留意，见上。';
    $('#start').hidden = !failed;
    $('#cancel').textContent = '关闭';
  };

  /* 拖入的文件夹：逐层读取，记下相对路径 */
  async function dropped(items) {
    const found = [];
    async function walk(entry, path, depth) {
      if (found.length >= 5000 || depth > 8) return;
      if (entry.isFile) {
        const file = await new Promise((done, failed) => entry.file(done, failed));
        if (path) file.deskPath = path + entry.name;
        found.push(file);
      } else if (!skippedFolder.test(`/${entry.name}/`)) {
        const reader = entry.createReader();
        for (;;) {
          const batch = await new Promise((done, failed) => reader.readEntries(done, failed));
          if (!batch.length) break;
          for (const child of batch) await walk(child, `${path}${entry.name}/`, depth + 1);
        }
      }
    }
    for (const entry of items) await walk(entry, '', 0);
    return found;
  }

  let depth = 0;
  const carries = event => [...event.dataTransfer?.types || []].includes('Files');
  addEventListener('dragenter', event => { if (carries(event)) { depth++; document.body.classList.add('over'); } });
  addEventListener('dragleave', event => { if (carries(event) && --depth <= 0) { depth = 0; document.body.classList.remove('over'); } });
  addEventListener('dragover', event => { if (carries(event)) event.preventDefault(); });
  addEventListener('drop', event => {
    if (!carries(event)) return;
    event.preventDefault();
    depth = 0;
    document.body.classList.remove('over');
    if (document.querySelector('dialog[open]')) return;
    const files = [...event.dataTransfer.files];
    const entries = [...event.dataTransfer.items].map(item => item.webkitGetAsEntry?.()).filter(Boolean);
    preset = {};
    if (entries.some(entry => entry.isDirectory)) dropped(entries).then(open, error => ask('文件夹无法读取', error.message));
    else open(files);
  });
  addEventListener('pageshow', event => { if (event.persisted) load(); });
  place();
  load().then(() => {
    const query = new URLSearchParams(location.search);
    if (query.has('do')) {
      history.replaceState(null, '', '/papers');
      if (query.get('do') === 'new') begin();
      else $('#add').click();
    }
    if (query.has('import')) {
      // 从审阅页“导入新版本”跳转而来：浏览器要求由点击打开文件框，所以先提示
      const options = {paper: query.get('paper') || '', role: query.get('import')};
      history.replaceState(null, '', '/papers');
      const paper = papers.find(item => item.id === options.paper);
      if (paper) ask('导入文件', options.role === 'supplement' ? `为“${paper.title}”添加补充文件。` : `为“${paper.title}”导入新版本。`).then(yes => { if (yes) choose(options); });
    }
  });
})();
