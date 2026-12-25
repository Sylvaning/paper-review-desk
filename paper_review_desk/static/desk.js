(() => {
  const {paper, documents, document: hereId, version, workdir, markdown, headings} = window.deskContext;
  const home = `/p/${paper.id}`;
  const base = window.deskBase;
  const here = documents.find(item => item.id === hereId);
  const supplemental = here.kind !== 'main';
  const icon = name => window.lucide?.[name] ? lucide.createElement(lucide[name]) : '';
  const make = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  async function post(url, value) {
    const response = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(value)});
    const reply = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(reply.error || `操作失败（${response.status}）`);
    return reply;
  }

  const actions = document.querySelector('.topbar-actions');
  const themeButton = make('button', {type:'button', id:'desk-theme', className:'btn-ghost', title:'主题'}, icon('Palette') || '主题');
  themeButton.setAttribute('aria-label', '选择主题');
  const toolsButton = make('button', {type:'button', id:'desk-tools', className:'btn-ghost'}, icon('Wrench'), '工具');
  actions.prepend(toolsButton, themeButton);
  deskThemeMenu(themeButton);
  deskMenu(toolsButton, 'desk-menu', (panel, close) => {
    const latest = encodeURIComponent(version);
    const items = [
      ['FileUp', '导入本文件的新版本', `/papers?import=version:${here.id}&paper=${paper.id}`], ['FilePlus2', '添加补充文件', `/papers?import=supplement&paper=${paper.id}`],
      markdown ? ['SquarePen', '继续写作', `${base}/write`] : ['PencilLine', '在线修订文字', `${base}/edit`], null,
      ['ListChecks', '投稿前检查', openCheck], ['ClipboardCopy', '批注清单与提示词', () => deskManual()], ['FolderCode', '关联项目文件夹', () => deskProject()], null,
      ['MessageSquareText', '导出带批注的 Word', exportComments], ['Download', '下载当前 Word', `${base}/word/${latest}`],
      ...(markdown ? [['FileText', '下载 Markdown', `${base}/markdown/${latest}`]] : []),
      ['FileCode', '导出离线网页', workdir ? () => keep(base, {kind:'offline', version}, '已导出离线网页', `${base}/offline/${latest}`) : `${base}/offline/${latest}`],
      ['CircleHelp', '使用引导', guideTour],
      ['Archive', workdir ? '备份整篇论文' : '下载整篇备份', workdir ? () => keep(home, {kind:'backup'}, '已备份整篇论文', `${home}/backup.zip`) : `${home}/backup.zip`],
    ];
    panel.replaceChildren(...items.map(item => {
      if (!item) return make('hr');
      const [picture, name, run] = item;
      const node = typeof run === 'string' ? make('a', {href:run, onclick:() => close()}) : make('button', {type:'button', onclick:() => { close(); run(); }});
      node.setAttribute('role', 'menuitem');
      node.append(icon(picture), name);
      return node;
    }));
  });

  function resetIcon(button) {
    button.replaceChildren(window.lucide ? lucide.createElement(lucide.RotateCcw) : '↺');
  }

  function tableControls(block) {
    const bar = block.querySelector('.tbl-annotate-bar');
    const table = block.querySelector('.sci-table');
    if (!bar || !table || bar.querySelector('.table-scale')) return;
    const caption = block.previousElementSibling?.querySelector('.para-body')?.textContent.trim();
    const name = caption?.match(/^表\s*S?\d+[^。]+/)?.[0];
    const label = bar.querySelector('span');
    if (label && name) {
      label.title = label.textContent;
      label.textContent = name;
    }
    const key = `desk-table:${block.dataset.secKey}:${block.dataset.paraIdx}`;
    const controls = document.createElement('div');
    controls.className = 'table-scale';
    const slider = document.createElement('input');
    slider.type = 'range';
    slider.min = '50';
    slider.max = '160';
    slider.step = '5';
    slider.value = localStorage.getItem(key) || '100';
    slider.setAttribute('aria-label', `${name || '表格'}缩放`);
    const percent = document.createElement('output');
    const reset = document.createElement('button');
    reset.type = 'button';
    reset.className = 'btn-ghost';
    reset.title = '恢复 100%';
    reset.setAttribute('aria-label', reset.title);
    resetIcon(reset);
    function update() {
      table.style.zoom = slider.valueAsNumber / 100;
      percent.value = `${slider.value}%`;
    }
    slider.oninput = () => { update(); localStorage.setItem(key, slider.value); };
    reset.onclick = () => { slider.value = '100'; update(); localStorage.removeItem(key); };
    controls.onclick = event => event.stopPropagation();
    controls.append(slider, percent, reset);
    bar.insertBefore(controls, bar.querySelector('button'));
    update();
  }

  const titles = new Set(window.deskTitles);
  const nav = document.getElementById('main-nav');
  const switcher = make('div', {id:'desk-docs'});
  switcher.setAttribute('role', 'group');
  switcher.setAttribute('aria-label', '选择文件');
  for (const item of documents) {
    const link = make('a', {href:`${home}/${item.id}/`, title:item.name}, make('b', {textContent:item.name}));
    if (item === here) link.setAttribute('aria-current', 'page');
    item.badge = make('span', {hidden:true});
    link.append(item.badge);
    switcher.append(link);
  }
  // 论文名：点开可直接换到另一篇
  const homeLink = make('button', {type:'button', id:'desk-home', title:'切换论文'}, icon('BookOpen'), make('b', {textContent:paper.title}), icon('ChevronDown'));
  nav.prepend(homeLink, switcher);
  const others = make('div', {className:'papers'});
  deskMenu(homeLink, 'desk-menu desk-papers', (panel, close) => {
    const entry = (picture, name, href) => { const node = make('a', {href, onclick:() => close()}, icon(picture), make('span', {textContent:name})); node.setAttribute('role', 'menuitem'); return node; };
    panel.replaceChildren(others, make('hr'), entry('LibraryBig', '全部论文与设置', '/papers'), entry('FileUp', '导入论文', '/papers?do=import'), entry('SquarePen', '新写论文', '/papers?do=new'));
    // 打开网站时默认进入哪里
    const here = `${paper.id}/${deskContext.document}`, name = deskContext.documents.find(item => item.id === deskContext.document).name;
    const choices = make('fieldset', {className:'opening'}, make('legend', {textContent:'下次打开网站时'}));
    panel.append(make('hr'), choices);
    fetch('/api/entrance', {cache:'no-store'}).then(response => response.json()).then(({value}) => {
      const rows = [['', '上次看的文件'], [here, `总是这一份：${name}`], ['list', '论文清单']];
      if (value && !rows.some(([id]) => id === value)) rows.splice(2, 0, [value, '已指定的另一份']);
      choices.append(...rows.map(([id, text]) => make('label', {}, make('input', {type:'radio', name:'desk-opening', checked:id === value, onchange:async () => {
        try {
          const reply = await fetch('/api/entrance', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({value:id})});
          if (!reply.ok) throw new Error((await reply.json()).error);
          deskToast(id === here ? `以后打开网站，直接进入“${paper.title}”${name}的最新版` : id === 'list' ? '以后打开网站，先显示论文清单' : id ? '以后打开网站，进入指定的那一份' : '以后打开网站，进入上次看的文件的最新版');
        } catch (error) { deskToast(`没有保存：${error.message}`, {bad:true}); }
      }}), make('span', {textContent:text}))));
    }).catch(() => choices.remove());
    fetch('/api/library', {cache:'no-store'}).then(response => response.json()).then(found => others.replaceChildren(...found.map(item => {
      const waiting = item.documents.reduce((sum, entry) => sum + entry.pending, 0);
      const node = entry(item.id === paper.id ? 'Check' : 'FileText', item.title, `/p/${item.id}/`);
      if (waiting) node.append(make('em', {textContent:waiting, title:`${waiting} 条待处理批注`}));
      return node;
    }))).catch(() => {});
  });
  const current = switcher.querySelector('[aria-current]');
  switcher.scrollLeft = current.offsetLeft - switcher.offsetLeft - 20;

  // 批注导出：正文与全部补充文件合并为一份说明，由服务端生成，与论文目录中的“待处理批注.md”一致
  const outcomes = {applied:'已处理', partial:'部分处理', rejected:'不采纳', needs_confirm:'待确认'};
  const settled = ['applied', 'rejected'];
  function pending(item) {
    return item.comments.filter(comment => !settled.includes(item.results[comment.comment_id]?.resolution));
  }
  async function collect() {
    const response = await fetch(`${home}/comments`, {cache:'no-store'});
    if (!response.ok) throw Error(`批注读取失败（${response.status}）`);
    for (const found of await response.json()) {
      const item = documents.find(entry => entry.id === found.id);
      if (item) Object.assign(item, {comments:found.comments, results:found.results, inbox:found.inbox, ledger:found.ledger});
    }
    for (const item of documents) {
      item.comments ||= [];
      item.results ||= {};
      const count = pending(item).length;
      item.badge.textContent = count;
      item.badge.hidden = !count;
      item.badge.title = `${count} 条待处理批注`;
    }
    totalBadge.textContent = documents.reduce((sum, item) => sum + pending(item).length, 0);
    totalBadge.title = '';
    settle(document);
  }
  const totalBadge = document.createElement('span');
  totalBadge.className = 'btn-badge';
  totalBadge.textContent = '…';
  document.getElementById('cnt-cmt').hidden = true;
  document.getElementById('btn-open-export').append(totalBadge);
  const dialog = document.getElementById('export-dlg');
  document.getElementById('export-title').textContent = documents.length > 1 ? '批注清单与提示词（正文和全部补充文件）' : '批注清单与提示词';
  document.getElementById('btn-import-json').textContent = '导入 JSON 到本页';
  document.getElementById('btn-download-json').textContent = '下载本页 JSON';
  document.getElementById('btn-clear-cmts').textContent = '清空本页批注';
  dialog.classList.add('desk-merged');
  const list = document.createElement('pre');
  list.className = 'export-pre';
  list.id = 'desk-export';
  document.getElementById('export-preview').after(list);
  const stat = document.createElement('span');
  document.getElementById('export-pending-stat').after(stat);
  const copyAll = document.createElement('button');
  copyAll.type = 'button';
  copyAll.className = 'btn-primary';
  copyAll.textContent = '复制提示词';
  const say = make('code'), place = make('code');
  const saying = make('button', {type:'button', className:'btn-ghost', textContent:'复制这句话'});
  const guide = make('div', {className:'desk-ai'},
    make('section', {}, make('strong', {textContent:'方式一：复制提示词'}), make('p', {textContent:'把下面的全文发给能读写这些文件的 AI 工具。'}), copyAll),
    make('section', {}, make('strong', {textContent:'方式二：直接叫 AI 更新'}), make('p', {}, '批注保存后已自动写入文件，不用再复制。在 AI 工具里说：'), say,
      make('p', {}, '如果 AI 的工作目录就是论文目录，说“更新论文”即可：'), place, saying));
  document.getElementById('export-preview').before(guide);
  const onlyPending = document.getElementById('chk-export-pending');
  async function paintExport() {
    const response = await fetch(`${home}/brief${onlyPending.checked ? '' : '?all=1'}`, {cache:'no-store'});
    if (!response.ok) throw Error(`批注读取失败（${response.status}）`);
    const found = await response.json();
    list.textContent = found.text;
    say.textContent = found.file ? `请读取 ${found.file}，按其中的说明修改论文` : '说明文件没有写入，请改用方式一';
    saying.disabled = !found.file;
    place.textContent = found.folder;
    copyAll.disabled = !found.count;
    stat.textContent = documents.map(item => `${item.name} ${(onlyPending.checked ? pending(item) : item.comments).length} 条`).join('，');
  }
  let collecting;
  let running;
  function refresh() {
    clearTimeout(collecting);
    // 同一时间只读一次，避免多处触发时重复请求
    running ||= attempt().finally(() => { running = null; });
    return running;
  }
  async function attempt() {
    for (let wait = 1000; ; wait *= 2) {
      try {
        await collect();
        if (dialog.open) await paintExport();
        return true;
      } catch (error) {
        const last = wait > 4000;
        if (dialog.open) {
          list.textContent = last ? `${error.message}。请确认服务仍在运行，然后重新点开“批注”。` : '读取较慢，正在重试…';
          stat.textContent = '';
        }
        if (last) {
          totalBadge.textContent = '!';
          totalBadge.title = error.message;
          return false;
        }
        await new Promise(done => setTimeout(done, wait));
      }
    }
  }
  document.getElementById('btn-open-export').addEventListener('click', () => {
    list.textContent = '正在读取批注…';
    stat.textContent = '';
    setTimeout(refresh);
  });
  onlyPending.addEventListener('change', () => { refresh(); });
  copyAll.onclick = async () => {
    copyAll.disabled = true;
    // 复制前重新读取，避免漏掉刚写的批注
    await running;
    const ready = await refresh();
    if (!ready) { copyAll.disabled = false; return; }
    if (list.textContent) await copyFrom(copyAll, list.textContent);
  };
  async function copyFrom(button, text) {
    const label = button.textContent;
    const copied = await deskCopy(text, dialog);
    button.textContent = copied ? '已复制' : '复制失败，请手动选中';
    setTimeout(() => { button.textContent = label; }, 1800);
  }
  saying.onclick = () => copyFrom(saying, say.textContent);
  // 保存状态变化后重新计数
  new MutationObserver(() => { clearTimeout(collecting); collecting = setTimeout(refresh, 600); })
    .observe(document.getElementById('save-status'), {childList:true, characterData:true, subtree:true});
  addEventListener('focus', refresh);
  addEventListener('desk-data', () => setTimeout(refresh));
  refresh();

  const historyButton = document.createElement('button');
  historyButton.type = 'button';
  historyButton.className = 'nav-tab';
  historyButton.textContent = '表格演进';
  historyButton.setAttribute('aria-haspopup', 'dialog');
  nav.querySelector('[data-view="figures"]').after(historyButton);
  const historyPanel = document.createElement('dialog');
  historyPanel.id = 'table-history';
  historyPanel.setAttribute('aria-label', '表格演进');
  historyPanel.innerHTML = `<div class="history-tools"><strong>表格演进</strong>
    <select aria-label="表格"></select><label>基线 <select></select></label>
    <label>查看 <select></select></label><button type="button" title="关闭" aria-label="关闭">关闭</button></div>
    <div class="history-data"></div>`;
  document.body.append(historyPanel);
  const [tableChoice, baseline, chosen] = historyPanel.querySelectorAll('select');
  const output = historyPanel.querySelector('.history-data');
  const closeHistory = historyPanel.querySelector('button');
  closeHistory.onclick = () => historyPanel.close();
  const endpoint = `${base}/tables`;
  async function snapshots(path) {
    const response = await fetch(endpoint + path, {cache:'no-store'});
    if (!response.ok) throw Error('无法读取版本');
    return response.json();
  }
  function paintTable(previous, next) {
    const title = document.createElement('h3');
    title.textContent = (next || previous).title;
    output.replaceChildren(title);
    const table = document.createElement('table');
    const before = previous?.rows || [];
    const after = next?.rows || [];
    let changes = 0;
    for (let index = 0; index < Math.max(before.length, after.length); index++) {
      const row = table.insertRow();
      const oldRow = before[index] || [];
      const newRow = after[index] || [];
      for (let column = 0; column < Math.max(oldRow.length, newRow.length); column++) {
        const cell = row.insertCell();
        if (!baseline.value || oldRow[column] === newRow[column]) {
          cell.textContent = newRow[column];
          continue;
        }
        changes++;
        for (const [tag,value] of [['del',oldRow[column]],['ins',newRow[column]]]) {
          if (value === undefined) continue;
          const mark = document.createElement(tag);
          mark.textContent = value || '（空）';
          cell.append(mark);
        }
      }
    }
    if (baseline.value) {
      const summary = document.createElement('p');
      summary.textContent = !previous ? '新增表格' : !next ? '已删除表格' : `按行列位置对比 · ${changes} 个单元格变化`;
      if (previous && next && previous.title !== next.title) summary.append(' · 原题：'+previous.title);
      output.append(summary);
    }
    const scroll = document.createElement('div');
    scroll.className = 'history-scroll';
    scroll.append(table);
    output.append(scroll);
  }
  let request = 0;
  async function compareTables() {
    const ticket = ++request;
    output.textContent = '正在读取表格…';
    tableChoice.disabled = true;
    try {
      const [before, after] = await Promise.all([baseline.value ? snapshots('/'+baseline.value) : {}, snapshots('/'+chosen.value)]);
      if (ticket !== request) return;
      const keys = [...new Set([...Object.keys(after), ...Object.keys(before)])];
      const selected = tableChoice.value;
      tableChoice.replaceChildren(...keys.map(key=>new Option(key,key)));
      if (!keys.length) { output.textContent = '此版本没有表格'; return; }
      if (keys.includes(selected)) tableChoice.value = selected;
      tableChoice.disabled = false;
      tableChoice.onchange = () => paintTable(before[tableChoice.value], after[tableChoice.value]);
      tableChoice.onchange();
    } catch { if (ticket === request) output.textContent = '表格读取失败，请重新打开'; }
  }
  baseline.onchange = chosen.onchange = compareTables;
  closeHistory.replaceChildren(icon('X') || '关闭');
  historyButton.onclick = async () => {
    historyPanel.showModal();
    output.textContent = '正在读取版本…';
    try {
      const versions = await snapshots('');
      chosen.replaceChildren(...versions.map(version=>new Option(version,version)));
      baseline.replaceChildren(new Option('不对比',''),...versions.map(version=>new Option(version,version)));
      chosen.value = versions.at(-1);
      baseline.value = versions.at(-2) || '';
      baseline.disabled = versions.length < 2;
      await compareTables();
    } catch { output.textContent = '版本读取失败，请重新打开'; }
  };

  const popup = document.createElement('div');
  popup.id = 'supp-preview';
  popup.hidden = true;
  document.body.append(popup);
  let active, dismiss;
  function hide() {
    active = null;
    popup.hidden = true;
  }
  function leave() { dismiss = setTimeout(hide, 220); }
  popup.onmouseenter = () => clearTimeout(dismiss);
  popup.onmouseleave = leave;
  document.addEventListener('keydown', event => { if (event.key === 'Escape') hide(); });
  const supplements = documents.filter(item => item.kind !== 'main');
  const target = (item, key) => `${home}/${item.document}/#${encodeURIComponent(key)}`;
  // 原文写明“补充文件2 图S1”时，把第 2 份排在最前
  function rank(found, link) {
    const wanted = supplements[Number(link.dataset.order) - 1]?.id;
    return [...found].sort((a, b) => (b.document === wanted) - (a.document === wanted));
  }
  async function show(link) {
    clearTimeout(dismiss);
    active = link;
    popup.hidden = false;
    popup.textContent = '读取补充文件…';
    popup.scrollTop = popup.scrollLeft = 0;
    const rect = link.getBoundingClientRect();
    popup.style.left = `${Math.max(8,Math.min(rect.left,innerWidth-popup.offsetWidth-8))}px`;
    const below = rect.top < innerHeight/2;
    popup.style.top = below ? `${rect.bottom+6}px` : 'auto';
    popup.style.bottom = below ? 'auto' : `${innerHeight-rect.top+6}px`;
    function display(found) {
      if (!found.length) { popup.textContent = `补充文件的最新版中没有 ${link.dataset.supp}`; return; }
      popup.replaceChildren(...rank(found, link).map(item => {
        const heading = make('strong', {}, make('a', {href:target(item, key), target:'_blank', textContent:`${item.name} ${item.version}`}), ` · ${item.title}`);
        const section = make('section', {}, heading);
        if (item.excerpt) section.append('\n'+item.excerpt);
        if (item.image) section.append(make('img', {src:item.image, alt:item.title}));
        if (item.rows) {
          const table = make('table');
          for (const values of item.rows) {
            const row = table.insertRow();
            for (const value of values) row.insertCell().textContent = value;
          }
          section.append(table);
        }
        return section;
      }));
    }
    const key = link.dataset.supp;
    const cached = window.deskPreviews[key];
    if (cached) display(cached);
    try {
      const response = await fetch(`${home}/preview/`+encodeURIComponent(key),{cache:'no-store',priority:'high',signal:AbortSignal.timeout(15000)});
      if (!response.ok) throw Error();
      const item = await response.json();
      window.deskPreviews[key] = item;
      if (active === link && JSON.stringify(item) !== JSON.stringify(cached)) display(item);
    } catch {
      if (active === link && !cached) popup.textContent = '补充文件暂时不可用';
    }
  }
  function references(paragraph) {
    if (supplemental || !supplements.length || paragraph.closest('[data-sec-key="references"]')) return;
    const walker = document.createTreeWalker(paragraph,NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (const node of nodes) {
      if (node.parentElement.closest('a,.math-inline,del')) continue;
      const pattern = /(?<![A-Za-z0-9/])(?:(?:补充材料|补充文件|附件)\s*(\d{1,2})?\s*[的中]?\s*)?((?:图|表|Fig(?:ure)?\.?|Table)?\s*S\d+(?:\.\d+)*)(?![A-Za-z0-9])/g;
      let offset = 0;
      const fragment = document.createDocumentFragment();
      for (const match of node.data.matchAll(pattern)) {
        const link = document.createElement('a');
        link.dataset.supp = match[2].replace(/\s/g,'').replace(/^Fig(?:ure)?\.?/, '图').replace(/^Table/, '表');
        if (match[1]) link.dataset.order = match[1];
        const found = window.deskPreviews[link.dataset.supp] || [];
        link.href = target(rank(found, link)[0] || {document:supplements[0].id}, link.dataset.supp);
        link.target = '_blank';
        link.textContent = match[0];
        link.onmouseenter = link.onfocus = () => show(link);
        link.onmouseleave = link.onblur = leave;
        fragment.append(node.data.slice(offset,match.index),link);
        offset = match.index+match[0].length;
      }
      if (offset) { fragment.append(node.data.slice(offset)); node.replaceWith(fragment); }
    }
  }
  const sectionLabels = new Set(['摘要', '关键词', '数据与代码可获得性', '作者贡献', '资助', '利益冲突声明', '伦理声明', '致谢']);
  function paragraphKind(paragraph) {
    const block = paragraph.parentElement;
    const {secKey, paraIdx} = block.dataset;
    const text = paragraph.textContent.trim();
    if (!text || secKey === 'references') return '';
    if (/^[\[【［]?\s*待补充\s*[:：\]】］]/.test(text)) return 'pending';
    if (sectionLabels.has(text.replace(/\s|[:：]$/g, ''))) return 'section-label';
    if (titles.has(text)) return 'subheading';
    if (secKey === '题头') {
      if (paraIdx === '0') return 'title';
      if (paraIdx === '1' && !/\p{Script=Han}/u.test(text) && /\p{Script=Han}/u.test(block.parentElement.querySelector('[data-para-idx="0"]')?.textContent || '')) return 'subtitle';
      return '';
    }
    if (block.querySelector('.inline-fig, [data-scope="caption"]') || /^(?:图|表|Fig\.|Table)\s*S?\d+[\s.:：]/i.test(text)) return '';
    if (paragraph.querySelector('.math-inline:only-child') && ![...paragraph.childNodes].some(node => node.nodeType === 3 && node.textContent.trim())) return '';
    return 'prose';
  }

  const formats = window.deskFormats || {};
  // 取段落中可排版的文字节点；公式和修订痕中的删除内容不参与匹配
  function textNodes(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) {
      if (!walker.currentNode.parentElement.closest('.math-inline,[data-tex],del,button')) nodes.push(walker.currentNode);
    }
    return nodes;
  }
  const compact = text => text.replace(/\s+/g, '');
  function wrapRuns(nodes, runs) {
    let position = 0;
    for (const node of nodes) {
      const fragment = document.createDocumentFragment();
      let piece = '', flags = '', touched = false;
      const flush = () => {
        if (!piece) return;
        if (flags) {
          const span = document.createElement('span');
          span.className = [...flags].map(flag => `fmt-${flag}`).join(' ');
          span.textContent = piece;
          fragment.append(span);
          touched = true;
        } else fragment.append(piece);
        piece = '';
      };
      for (const char of node.data.split('')) {
        if (!/\s/.test(char)) {
          const here = position++;
          const next = runs.find(([start, end]) => here >= start && here < end)?.[2] || '';
          if (next !== flags) { flush(); flags = next; }
        }
        piece += char;
      }
      flush();
      if (touched) node.replaceWith(fragment);
    }
  }
  function applyFormat(paragraph) {
    const nodes = textNodes(paragraph);
    const format = formats[compact(nodes.map(node => node.data).join(''))];
    if (!format) return '';
    if (format.kind === 'equation') {
      const last = nodes.findLast(node => /\(S?\d+\)\s*$/.test(node.data));
      if (last) {
        const number = last.splitText(last.data.search(/\(S?\d+\)\s*$/));
        const span = document.createElement('span');
        span.className = 'desk-eqno';
        number.replaceWith(span);
        span.append(number);
      }
    } else if (format.runs) wrapRuns(nodes, format.runs);
    return format.kind === 'heading' ? `heading-${Math.min(format.level, 4)}` : format.kind;
  }
  function headingLevels(scope) {
    const targets = [...scope.querySelectorAll('.sec-h-title, .outline-title')];
    if (scope.matches?.('.sec-h-title, .outline-title')) targets.push(scope);
    for (const title of targets) {
      const format = formats[compact(title.textContent)];
      if (!format?.level) continue;
      title.classList.add(`desk-level-${Math.min(format.level, 4)}`);
      if (format.number) title.dataset.number = format.number;
    }
  }

  function render(scope) {
    headingLevels(scope);
    for (const paragraph of scope.querySelectorAll('.para-wrap > .para-body')) {
      if (paragraph.dataset.deskStyled) continue;
      paragraph.dataset.deskStyled = 'true';
      const fallback = paragraphKind(paragraph);
      const styled = applyFormat(paragraph);
      references(paragraph);
      const kind = ['title', 'subtitle', 'pending', 'section-label'].includes(fallback) ? fallback : styled || fallback;
      if (!kind) continue;
      paragraph.classList.add(`desk-${kind}`);
      const level = kind === 'title' ? 1 : kind === 'section-label' ? 2 : kind === 'subheading' ? 3 : Number(kind.match(/^heading-(\d)$/)?.[1]);
      if (level) {
        paragraph.setAttribute('role', 'heading');
        paragraph.setAttribute('aria-level', String(level));
        const number = formats[compact(paragraph.textContent)]?.number;
        if (number) {
          const label = document.createElement('span');
          label.className = 'desk-number';
          label.dataset.number = number;
          paragraph.prepend(label);
        }
      }
    }
    if (scope.matches?.('.is-table-block')) tableControls(scope);
    scope.querySelectorAll('.is-table-block').forEach(tableControls);
    for (const node of scope.querySelectorAll('[data-tex]:not([data-rendered])')) {
      const source = node.textContent;
      node.dataset.rendered = 'true';
      try {
        katex.render(source, node, {strict:'ignore', trust:false, output:'html', displayMode:source.includes('\\begin{aligned}')});
        node.setAttribute('aria-label', source);
      } catch {
        node.textContent = source;
        node.dataset.rendered = 'failed';
      }
    }
  }
  // 批注卡片：没有 AI 改稿时也能手动标记处理结果
  let earlierOpen = null;
  /* 写在前几版上的批注：引擎只列意见，这里补上原文、处理结果和说明，有未完成的默认展开 */
  function earlier() {
    for (const box of document.querySelectorAll('details.noise-box:not([data-desk])')) {
      const summary = box.querySelector('summary');
      const found = summary?.textContent.match(/^旧版文件批注 \((\d+)\) · 未完成 (\d+) 条/);
      if (!found) continue;
      box.dataset.desk = '';
      summary.textContent = `前几版的批注 ${found[1]} 条 · 未完成 ${found[2]} 条`;
      box.open = earlierOpen ?? Number(found[2]) > 0;
      summary.addEventListener('click', () => { earlierOpen = !box.open; });
    }
  }
  function receipt(card, id, result) {
    card.querySelectorAll('.desk-receipt').forEach(node => node.remove());
    const quote = here.comments.find(comment => comment.comment_id === id)?.quote;
    if (quote) card.querySelector('.cmt-body').before(make('div', {className:'r-quote desk-receipt', textContent:`“${quote.length > 60 ? quote.slice(0, 60) + '…' : quote}”`}));
    if (!result) return;
    card.append(make('div', {className:'cmt-tags desk-receipt'}, make('span', {className:'cmt-res', textContent:outcomes[result.resolution] || result.resolution})));
    if (result.why) card.append(make('div', {className:'r-quote desk-receipt', textContent:`说明：${result.why}`}));
  }
  function settle(scope) {
    earlier();
    for (const card of scope.querySelectorAll('.cmt-card:not(.is-editing)')) {
      const id = card.querySelector('[data-del-cmt]')?.dataset.delCmt;
      if (!id || !here.comments) continue;
      const result = here.results[id];
      const done = settled.includes(result?.resolution);
      const state = result ? result.resolution : 'open';
      if (card.dataset.deskState === state) continue;
      card.dataset.deskState = state;
      card.querySelector('.desk-resolve')?.remove();
      if (card.closest('details.noise-box')) receipt(card, id, result);
      card.classList.toggle('is-settled', done);
      const bar = make('div', {className:'desk-resolve'});
      bar.onclick = event => event.stopPropagation();
      for (const [value, name] of done ? [['open', '重新打开']] : [['applied', '标为已处理'], ['rejected', '不采纳']]) {
        const button = make('button', {type:'button', className:'btn-ghost btn-xs', textContent:name});
        button.onclick = async () => {
          button.disabled = true;
          try {
            here.results = await post(`${base}/resolve`, {comment:id, resolution:value});
            await refresh();
          } catch (error) { button.textContent = error.message; }
        };
        bar.append(button);
      }
      card.append(bar);
    }
  }

  /* 设置了工作路径时，导出的文件直接存到那里 */
  async function keep(place, request, done, download) {
    notice('正在导出…');
    try {
      const {path, lost} = await post(`${place}/keep`, request);
      deskToast(done + (lost ? `；${lost} 条在当前稿中找不到原文，已放在首段并附上原引文` : ''), {path, download});
    } catch (error) { deskToast(`导出没有完成：${error.message}`, {bad:true}); }
    document.getElementById('desk-notice')?.remove();
  }
  async function exportComments() {
    if (workdir) return keep(base, {kind:'commented'}, '已导出待处理批注', `${base}/commented`);
    // 先取文件再下载，以便说明有几条没有对上原文
    const response = await fetch(`${base}/commented`, {cache:'no-store'});
    if (!response.ok) { notice((await response.json().catch(() => ({}))).error || '导出失败'); return; }
    const lost = Number(response.headers.get('X-Desk-Unplaced'));
    const name = decodeURIComponent(response.headers.get('Content-Disposition')?.split("UTF-8''")[1] || 'comments.docx');
    const url = URL.createObjectURL(await response.blob());
    make('a', {href:url, download:name}).click();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    notice(lost ? `已导出待处理批注；${lost} 条在当前稿中找不到原文，已放在首段并附上原引文。` : '已导出待处理批注。');
  }
  function notice(text) {
    document.getElementById('desk-notice')?.remove();
    const note = make('div', {id:'desk-notice', className:'reading-note', textContent:text});
    note.setAttribute('role', 'status');
    document.body.append(note);
    setTimeout(() => note.remove(), 6000);
  }

  const squash = text => text.replace(/\s+/g, '');
  function locate(quote) {
    document.querySelector('[data-view="review"]').click();
    const wanted = squash(quote).slice(0, 60);
    const found = [...document.querySelectorAll('.para-wrap, .sec-head')].find(node => squash(node.textContent).includes(wanted));
    if (!found) return false;
    found.scrollIntoView({block:'center'});
    found.classList.add('is-found');
    setTimeout(() => found.classList.remove('is-found'), 3500);
    return true;
  }
  async function openCheck() {
    document.getElementById('desk-check')?.remove();
    const close = make('button', {type:'button', className:'btn-ghost', textContent:'关闭'});
    const content = make('div', {textContent:'正在检查…'});
    const panel = make('dialog', {id:'desk-check'}, make('header', {}, make('strong', {textContent:'投稿前检查'}), close), content);
    panel.setAttribute('aria-label', '投稿前检查');
    close.onclick = () => panel.close();
    document.body.append(panel);
    panel.showModal();
    try {
      const response = await fetch(`${home}/check`, {cache:'no-store'});
      const reports = await response.json();
      if (!response.ok) throw Error(reports.error);
      const levels = {error:'问题', warning:'留意', info:'提示'};
      content.replaceChildren(...reports.flatMap(report => {
        const facts = `${report.version} · 中文 ${report.chinese.toLocaleString()} 字 · 英文 ${report.words.toLocaleString()} 词 · 图 ${report.figures} · 表 ${report.tables} · 参考文献 ${report.references} · 待处理批注 ${report.pending}`;
        const rows = report.issues.map(issue => {
          const row = make('li', {}, make('em', {className:issue.level, textContent:levels[issue.level]}), make('div', {}, issue.title, make('small', {textContent:issue.detail})));
          if (issue.quote) {
            const go = make('button', {type:'button', className:'btn-ghost btn-xs', textContent:'定位'});
            go.onclick = () => {
              if (report.id !== here.id) { location.href = `${home}/${report.id}/#find=${encodeURIComponent(issue.quote.slice(0, 80))}`; return; }
              panel.close();
              if (!locate(issue.quote)) notice('当前页面中没有找到这段文字。');
            };
            row.append(go);
          }
          return row;
        });
        return [make('h3', {textContent:report.name}), make('p', {textContent:facts}), rows.length ? make('ul', {}, ...rows) : make('p', {textContent:'没有发现编号、引用或遗留标记方面的问题。'})];
      }), make('p', {textContent:'只检查编号、引用和遗留标记等机械性问题，不评价内容。'}));
    } catch (error) { content.textContent = error.message || '检查失败'; }
  }

  // 左下角：全文、当前章节、选中文字的字数和更新时间
  const status = deskStatus();
  const levels = new Map(headings.map(([level, title]) => [compact(title), level]));
  const parser = new DOMParser();
  const wordCache = new WeakMap();
  function words(section) {
    if (wordCache.has(section)) return wordCache.get(section);
    const page = parser.parseFromString(section.paragraphs.filter(part => part.kind !== 'delete').map(part => `<p>${part.clean_html}</p>`).join(''), 'text/html');
    const formulas = [...page.querySelectorAll('p')].filter(node => node.querySelector('[data-tex]'));
    page.querySelectorAll('[data-tex], button').forEach(node => node.remove());
    // 独立公式只剩编号“(1)”，不计入
    formulas.filter(node => /^\s*[(（][A-Z]?[\d.]+[a-z]?[)）]\s*$/.test(node.textContent)).forEach(node => node.remove());
    page.querySelectorAll('p, td, th, br').forEach(node => node.append(' '));
    const text = (section.heading === '题头' ? '' : section.heading + '\n') + page.body.textContent;
    wordCache.set(section, text);
    return text;
  }
  const isReference = section => /^(?:references?|bibliography|参考文献)\s*[:：]?$/i.test(section.heading.trim());
  function currentSection() {
    const {sections} = window.deskData.manuscripts[0];
    const id = document.querySelector('.outline-item.is-current')?.dataset.jumpSec;
    const start = sections.findIndex(section => section.id === id);
    if (start < 0) return status.count('section', '');
    const level = levels.get(compact(sections[start].heading)) || 1;
    let end = start + 1;
    while (end < sections.length && (levels.get(compact(sections[end].heading)) || 1) > level) end++;
    status.count('section', sections.slice(start, end).map(words).join('\n'), `${sections[start].heading}${end > start + 1 ? '（含下级小节）' : ''}`);
  }
  function wholePaper() {
    const manuscript = window.deskData.manuscripts[0];
    const main = manuscript.sections.filter(section => !isReference(section));
    const listed = manuscript.sections.filter(isReference).map(words).join('\n');
    status.count('total', main.map(words).join('\n'), listed ? `不含参考文献（${deskCount(listed).total.toLocaleString()}）` : '');
    const now = manuscript.all_versions?.find(item => item.is_current);
    if (now) status.text('updated', now.mtime.slice(5), `${now.name}\n${now.mtime}`);
    currentSection();
  }
  wholePaper();
  addEventListener('desk-data', () => setTimeout(wholePaper));
  new MutationObserver(currentSection).observe(document.getElementById('outline-rail'), {childList:true, subtree:true, attributes:true, attributeFilter:['class']});
  let selecting;
  document.addEventListener('selectionchange', () => {
    clearTimeout(selecting);
    selecting = setTimeout(() => {
      const selection = getSelection();
      if (selection.isCollapsed || !selection.rangeCount || !document.querySelector('.reader-col')?.contains(selection.anchorNode)) return status.count('selection', '');
      const piece = make('div', {}, selection.getRangeAt(0).cloneContents());
      piece.querySelectorAll('button, del, [data-tex], .math-inline, .scope-tools, .para-idx, .tbl-annotate-bar').forEach(node => node.remove());
      piece.querySelectorAll('.para-wrap, .sec-head, td, th').forEach(node => node.append(' '));
      status.count('selection', piece.textContent);
    }, 120);
  });

  window.deskReview = {documents, pending, refresh, post, make, icon, home, here, outcomes};
  const guideTour = () => deskTour('review', [
    {title:'三步改完一稿', text:'在稿子上写批注，把批注交给 AI 修改，再核对它改了哪里。下面带你看一遍。', next:'开始'},
    {at:'.para-wrap', title:'第一步：写批注', text:'用鼠标选中一段文字，或点段落右侧的“+”。图和表格也可以批注。'},
    {at:'.inspector-rail', title:'写下意见并保存', text:'在右栏写清楚希望怎样改，点“保存批注”。所有批注和处理结果都列在这里。'},
    {at:'#btn-open-export', title:'第二步：交给 AI 修改', text:'写完批注点这里，确认要处理哪些，再选一个 AI 工具；没有的话，填一个 API 密钥就能用。论文来自某个项目时，也在这里关联。'},
    {at:'[data-mode="diff"]', always:true, title:'第三步：核对改动', text:'AI 改完会存成新版，并自动切到“修订痕”。红色是删去的，绿色是新加的。不满意就再写批注。'},
    {at:'#desk-docs', title:'正文和补充文件', text:'在这里切换。正文提到的“图S1”“表S1”可以悬停预览。'},
    {at:'#desk-home', title:'换一篇论文', text:'点论文名可以切换论文、导入稿件或新写一篇，也可以设置下次打开网站时进入哪一份。'},
    {at:'#desk-tools', title:'其他功能', text:'投稿前检查、导出带批注的 Word 和备份都在“工具”里，这份引导也可以从这里重看。'},
  ]);
  render(document);
  if (!deskTourSeen('review') && innerWidth > 900) setTimeout(guideTour, 500);
  if (location.hash.startsWith('#find=')) {
    const quote = decodeURIComponent(location.hash.slice(6));
    setTimeout(() => locate(quote), 300);
  } else if (location.hash) {
    const key = decodeURIComponent(location.hash.slice(1));
    const target = [...document.querySelectorAll('.sec-head,.para-body')].find(node =>
      node.textContent.trim().match(/^((?:图|表|Fig(?:ure)?\.?|Table)?\s*S\d+(?:\.\d+)*)(?=\s|[：:。.|]|$)/)?.[1].replace(/\s/g,'').replace(/^Fig(?:ure)?\.?/,'图').replace(/^Table/,'表') === key);
    if (target) requestAnimationFrame(() => target.scrollIntoView({block:'center'}));
  }
  new MutationObserver(records => {
    for (const record of records) {
      for (const added of record.addedNodes) {
        if (added.nodeType !== 1 || added.closest('.katex')) continue;
        render(added);
        if (added.matches('.cmt-card') || added.querySelector('.cmt-card')) settle(added.parentElement || added);
      }
    }
  }).observe(document.body, {childList:true, subtree:true});
})();