/* 选择运行本网站的电脑上的文件夹；工作路径和项目文件夹共用。 */
(() => {
  const make = (tag, props = {}, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  const icon = name => window.lucide?.[name] ? lucide.createElement(lucide[name]) : '';
  window.deskDialog = (title, id) => {
    const dialog = make('dialog', {className: 'desk-dialog', id}), body = make('form', {method: 'dialog'}, make('h2', {textContent: title}));
    dialog.setAttribute('aria-label', title);
    dialog.append(body);
    dialog.addEventListener('close', () => dialog.remove());
    document.body.append(dialog);
    return {dialog, body, make, icon};
  };
  /* save(path, create) 出错时抛出；create 为 true 表示用户同意新建。writable：须能写入 */
  window.deskFolder = ({title, note, yes, path = '', reset = '', writable = false, extra = [], save}) => {
    const {dialog, body} = deskDialog(title, 'desk-folder');
    const input = make('input', {value: path, autocomplete: 'off', spellcheck: false, required: true}), list = make('div', {className: 'folders'}), hint = make('p', {className: 'note'});
    const ok = make('button', {type: 'submit', className: 'primary btn-primary', textContent: yes}), clear = make('button', {type: 'button', textContent: reset, hidden: !reset}), no = make('button', {type: 'button', textContent: '取消'});
    const fresh = make('button', {type: 'button', textContent: '新建这个文件夹', hidden: true});
    list.setAttribute('aria-label', '下级文件夹');
    hint.setAttribute('role', 'status');
    body.append(make('p', {className: 'note', textContent: note}), make('label', {}, make('span', {textContent: '路径'}), input), list, ...extra, hint, make('div', {className: 'foot'}, clear, fresh, no, ok));
    let turn = 0;
    const tell = (text, bad = false) => { hint.textContent = text; hint.classList.toggle('problem', bad); };
    async function show(target) {
      const mine = ++turn;
      try {
        const response = await fetch('/api/folders?' + new URLSearchParams({path: target}), {cache: 'no-store'}), found = await response.json();
        if (!response.ok) throw new Error(found.error);
        if (mine !== turn) return;
        input.value = found.path;
        const line = (name, picture, next) => make('button', {type: 'button', onclick: () => show(next)}, icon(picture), name);
        const join = name => found.path.replace(/\/$/, '') + '/' + name;
        list.replaceChildren(...(found.parent ? [line('上一级', 'CornerLeftUp', found.parent)] : []), ...found.folders.map(name => line(name, 'Folder', join(name))),
          ...(found.more ? [make('p', {className: 'note', textContent: `还有 ${found.more} 个没有列出，可直接填写路径。`})] : []));
        list.scrollTop = 0;
        ok.disabled = writable && !found.writable;
        tell(ok.disabled ? '当前账户不能写入这个文件夹，请选其他位置。' : '点开下级文件夹，或直接填写路径。', ok.disabled);
      } catch (error) { if (mine === turn) tell(error.message, true); }
    }
    async function run(target, create = false) {
      ok.disabled = true;
      try { await save(target, create); dialog.close(); }
      catch (error) {
        tell(error.message, true);
        ok.disabled = false;
        fresh.hidden = !writable || !error.message.startsWith('文件夹不存在');
      }
    }
    input.oninput = () => { turn++; fresh.hidden = true; ok.disabled = !input.value.trim(); };
    fresh.onclick = () => run(input.value.trim(), true);
    body.onsubmit = event => { event.preventDefault(); run(input.value.trim()); };
    no.onclick = () => dialog.close();
    clear.onclick = () => run('');
    dialog.showModal();
    show(path);
  };
})();
