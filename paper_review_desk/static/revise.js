/* 审阅页的核心一步：选好批注，交给 AI 修改，再核对改动。 */
(() => {
  const {documents, pending, refresh, post, make, icon, home, here, outcomes} = window.deskReview;
  const button = document.getElementById('btn-open-export');
  button.childNodes[0].textContent = '交给 AI 修改 ';
  button.prepend(icon('Sparkles'));
  let status = {job: null, tools: [], chosen: '', project: {path: '', exclude: '', hide: ''}}, polling, bypass = false;
  const running = () => status.job?.state === 'running';
  const seenKey = `desk-job:${home}`;
  const seen = () => { try { return sessionStorage.getItem(seenKey); } catch { return status.job?.id; } };
  const mark = () => { try { sessionStorage.setItem(seenKey, status.job.id); } catch { /* 只会多提示一次 */ } };
  const clock = seconds => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;

  // 进行中的状态条
  const text = make('span'), stop = make('button', {type: 'button', textContent: '取消'});
  const strip = make('div', {id: 'desk-job', hidden: true}, make('i'), text, stop);
  strip.setAttribute('role', 'status');
  document.querySelector('.topbar').after(strip);
  stop.onclick = async () => { stop.disabled = true; try { status = await post(`${home}/revise`, {action: 'cancel'}); } catch { /* 下次轮询时更新 */ } stop.disabled = false; };

  function changes() {
    // 新版载入后切到“修订痕”，直接看到改了什么
    for (let wait = 400; wait <= 6400; wait *= 2) setTimeout(() => {
      if (changes.done) return;
      const made = status.job.versions.find(item => item.document === here.id);
      if (!made || !window.deskData.manuscripts[0].all_versions?.some(item => item.is_current && item.name.includes(made.version))) return;
      changes.done = true;
      document.querySelector('[data-view="review"]')?.click();
      document.querySelector('[data-mode="diff"]')?.click();
    }, wait);
  }
  function finish() {
    const {job} = status;
    mark();
    if (job.state === 'failed') { deskToast(job.message, {bad: true}); return; }
    const summary = Object.entries(job.counts).map(([name, count]) => `${outcomes[name]} ${count} 条`).join('，');
    const made = job.versions.map(item => `${item.name} ${item.version}`).join('、');
    const looked = job.seen.length ? `。查看了项目中的 ${job.seen.length} 个文件` : '';
    deskToast((made ? `AI 已改完，存为${made}。${summary}` : `AI 没有改动稿件。${summary}`) + looked, {path: job.versions[0]?.path});
    refresh();
    changes.done = false;
    changes();
    const other = job.versions.length && !job.versions.some(item => item.document === here.id);
    if (other) setTimeout(() => { location.href = `${home}/${job.versions[0].document}/`; }, 1500);
  }
  function paint() {
    strip.hidden = !running();
    document.documentElement.classList.toggle('desk-revising', running());
    if (running()) text.textContent = `${status.job.tool} 正在按 ${status.job.comments} 条批注改稿，已用 ${clock(status.job.seconds)}。${status.job.round ? `正在查看项目，已读 ${status.job.seen.length} 个文件${status.job.seen.length ? '，最近是 ' + status.job.seen.at(-1) : ''}。` : ''}可以继续看稿，请先不要保存新版。`;
  }
  async function poll() {
    clearTimeout(polling);
    try {
      const response = await fetch(`${home}/revise`, {cache: 'no-store'});
      if (response.ok) status = await response.json();
    } catch { /* 稍后再试 */ }
    paint();
    if (running()) polling = setTimeout(poll, 1500);
    else if (status.job && seen() !== status.job.id) finish();
  }

  // 确认批注并开始
  const list = make('div', {className: 'notes'}), tool = make('select'), extra = make('textarea', {rows: 2, placeholder: '例如：随机种子用 42；摘要控制在 200 字以内'});
  tool.setAttribute('aria-label', 'AI 工具');
  const start = make('button', {type: 'button', className: 'btn-primary'}, '开始修改'), hint = make('p', {className: 'hint'}), all = make('input', {type: 'checkbox'});
  const close = make('button', {type: 'button', className: 'btn-ghost', textContent: '关闭'}), manual = make('button', {type: 'button', className: 'btn-ghost', textContent: '用其他 AI 工具'});
  const add = make('button', {type: 'button', className: 'btn-ghost', textContent: 'AI 服务'}), using = make('label', {}, '由 ', tool, ' 修改');
  const pick = make('div', {className: 'pick'}, add, using, start);
  const link = make('button', {type: 'button', className: 'btn-ghost'}), linked = make('span'), project = make('div', {className: 'project'}, icon('FolderCode'), linked, link);
  const dialog = make('dialog', {id: 'desk-revise'},
    make('header', {}, make('strong', {textContent: '交给 AI 修改'}), close),
    make('div', {className: 'body'}, make('label', {className: 'all'}, all, '选择要交给 AI 的批注'), list,
      make('label', {className: 'extra'}, '补充说明（可不填）', extra), project, hint),
    make('footer', {}, manual, pick));
  dialog.setAttribute('aria-label', '交给 AI 修改');
  document.body.append(dialog);
  close.onclick = () => dialog.close();
  const boxes = () => [...list.querySelectorAll('input')];
  function count() {
    const chosen = boxes().filter(box => box.checked).length;
    all.checked = chosen > 0 && chosen === boxes().length;
    all.indeterminate = chosen > 0 && !all.checked;
    start.textContent = chosen ? `按 ${chosen} 条批注修改` : '按批注修改';
    start.disabled = !chosen || running();
  }
  all.onchange = () => { boxes().forEach(box => { box.checked = all.checked; }); count(); };
  function fill() {
    list.replaceChildren();
    for (const item of documents) {
      const found = item.comments ? pending(item) : [];
      if (found.length && documents.length > 1) list.append(make('h3', {textContent: item.name}));
      for (const comment of found) {
        const result = item.results[comment.comment_id];
        // 上次已答复、在等作者的批注默认不选，避免重复处理
        const box = make('input', {type: 'checkbox', value: comment.comment_id, checked: !result, onchange: count});
        const quote = comment.points?.[0]?.quote || comment.quote || comment.figure || '';
        list.append(make('label', {className: 'item'}, box, make('span', {}, make('b', {textContent: comment.body}),
          ...(quote ? [make('small', {textContent: `“${quote.length > 46 ? quote.slice(0, 46) + '…' : quote}”`})] : []),
          ...(result ? [make('small', {className: 'last', textContent: `上次${outcomes[result.resolution]}：${result.why || '没有说明'}`})] : []))));
      }
    }
    const empty = !list.childElementCount;
    if (empty) list.append(make('p', {className: 'none', textContent: '还没有待处理的批注。先在稿子里选中一段文字，或点段落右侧的“+”写下意见。'}));
    all.parentElement.hidden = extra.parentElement.hidden = empty;
    choose();
    count();
  }
  function choose() {
    const some = Boolean(status.tools.length), {path} = status.project;
    tool.replaceChildren(...status.tools.map(item => new Option(item.name, item.id, false, item.id === status.chosen)));
    using.hidden = start.hidden = !some;
    add.textContent = some ? 'AI 服务' : '添加 AI 服务';
    add.className = some ? 'btn-ghost' : 'btn-primary';
    manual.textContent = some ? '用其他 AI 工具' : '复制提示词';
    linked.replaceChildren(path ? '参考项目：' : '论文是根据某个项目写的？关联项目文件夹，AI 会先查代码和结果再改稿。', ...(path ? [make('code', {textContent: path, title: path})] : []));
    link.textContent = path ? '更改' : '关联项目';
    describe();
  }
  add.onclick = () => deskServices(async () => { await poll(); choose(); count(); });
  window.deskProject = () => {
    const exclude = make('input', {value: status.project.exclude, autocomplete: 'off', placeholder: '例如：data，*.csv，原始记录'});
    const hide = make('input', {value: status.project.hide, autocomplete: 'off', placeholder: '例如：患者或受访者的姓名'});
    deskFolder({title: '关联项目文件夹', yes: '关联这个项目', reset: status.project.path ? '取消关联' : '', path: status.project.path,
      note: '改稿时，AI 可以在这个文件夹里查找代码、配置和结果，只能读，不能改。它看过的内容会发给所选的 AI 服务。这是运行本网站的电脑上的文件夹。',
      extra: [make('label', {}, make('span', {textContent: '不给看'}), exclude), make('label', {}, make('span', {textContent: '隐去的词'}), hide),
        make('p', {className: 'note', textContent: '多项用逗号分开。“不给看”填文件夹或文件名；“隐去的词”在发给 AI 前替换掉，文件名含这些词的也不提供。隐藏文件和密钥类文件始终不提供。'})],
      save: async path => {
        const reply = await post(`${home}/project`, {path, exclude: exclude.value, hide: hide.value});
        status.project = reply;
        choose();
        deskToast(path ? `已关联项目，AI 可以查看其中${reply.whole ? '' : '至少'} ${reply.files} 个文件` : '已取消关联项目', {path: reply.path});
      }});
  };
  link.onclick = deskProject;
  function describe() {
    const name = tool.selectedOptions[0]?.text;
    hint.textContent = name ? `全部稿件文字${status.project.path ? '、所选批注和 AI 查看的项目内容' : '和所选批注'}会发给 ${name}，并计入你的账户用量。改动另存为新版，旧版不变。`
      : '点“添加 AI 服务”，填写 DeepSeek、通义千问、Kimi、智谱等的 API 密钥，就能在这里直接改稿。电脑上装有 Claude Code 或 Codex 时会自动显示。也可以复制提示词，交给任何 AI 工具。';
  }
  tool.onchange = describe;
  async function open() {
    if (running()) { deskToast('AI 正在修改，完成后会提示。'); return; }
    await Promise.all([refresh(), poll()]);
    fill();
    dialog.showModal();
    (start.hidden ? add : start.disabled ? close : start).focus();
  }
  start.onclick = async () => {
    start.disabled = true;
    const comments = boxes().filter(box => box.checked).map(box => box.value);
    try {
      status = await post(`${home}/revise`, {tool: tool.value, comments, note: extra.value});
      extra.value = '';
      dialog.close();
      paint();
      polling = setTimeout(poll, 1000);
    } catch (error) { hint.textContent = error.message; start.disabled = false; }
  };
  // 原有的清单窗口：复制提示词、导入和下载批注数据
  window.deskManual = () => { bypass = true; button.click(); bypass = false; };
  manual.onclick = () => { dialog.close(); deskManual(); };
  button.addEventListener('click', event => {
    if (bypass) return;
    event.stopImmediatePropagation();
    event.preventDefault();
    open();
  }, true);
  document.addEventListener('click', event => {
    // 点到按钮里的图标或数字时，同样打开本窗口
    if (!bypass && event.target !== button && button.contains(event.target)) { event.stopImmediatePropagation(); open(); }
  }, true);
  poll();
})();
