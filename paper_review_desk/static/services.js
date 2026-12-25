/* 添加用 API 密钥调用的 AI 服务。done：清单有变化时调用。 */
window.deskServices = async done => {
  const {dialog, body, make, icon} = deskDialog('AI 服务', 'desk-services');
  const call = async value => {
    const response = await fetch('/api/services', value ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(value)} : {cache: 'no-store'});
    const found = await response.json();
    if (!response.ok) throw new Error(found.error);
    return found;
  };
  const rows = make('div', {className: 'rows'}), brand = make('div', {className: 'brands'}), more = make('a', {target: '_blank', rel: 'noopener noreferrer'});
  const name = make('input', {maxLength: 40, autocomplete: 'off'}), url = make('input', {autocomplete: 'off', spellcheck: false, placeholder: 'https://…/v1'});
  const key = make('input', {type: 'password', autocomplete: 'off', spellcheck: false, placeholder: '粘贴 API 密钥'}), choices = make('datalist', {id: 'desk-models'});
  const model = make('input', {autocomplete: 'off', spellcheck: false}), hint = make('p', {className: 'note'});
  model.setAttribute('list', 'desk-models');
  hint.setAttribute('role', 'status');
  const close = make('button', {type: 'button', textContent: '关闭', onclick: () => dialog.close()}), ok = make('button', {type: 'submit', className: 'primary btn-primary', textContent: '测试并保存'});
  const field = (text, ...nodes) => make('label', {}, make('span', {textContent: text}), ...nodes);
  const nameRow = field('名称', name), urlRow = field('接口地址', url);
  body.append(make('p', {className: 'note', textContent: '填写密钥就能让 AI 改稿，不用安装其他软件。费用由服务商向你收取。'}), rows, brand, nameRow, urlRow,
    field('密钥', key), field('模型', model, choices), more, hint, make('div', {className: 'foot'}, close, ok));
  const tell = (text, bad = false) => { hint.textContent = text; hint.classList.toggle('problem', bad); };
  let presets = [], chosen;
  function choose(item) {
    chosen = item;
    [...brand.children].forEach(node => node.setAttribute('aria-pressed', String(node.value === item.id)));
    name.value = item.id === 'other' ? '' : item.name;
    url.value = item.url;
    model.value = item.model;
    nameRow.hidden = urlRow.hidden = item.id !== 'other';
    more.hidden = !item.keys;
    more.href = item.keys || '#';
    more.textContent = `去${item.name}官网创建密钥`;
    choices.replaceChildren();
    tell(item.id === 'other' ? '支持 OpenAI 兼容接口的服务都可以，也可以填本机的 Ollama：http://127.0.0.1:11434/v1（不需要密钥）。' : '密钥只保存在运行本网站的电脑上。');
  }
  function list(found) {
    rows.replaceChildren(...found.map(item => make('div', {}, icon('Check'), make('b', {textContent: item.name}), make('span', {textContent: `${item.model}${item.key ? '，密钥 ' + item.key : ''}`}),
      make('button', {type: 'button', textContent: '移除', onclick: async event => {
        const button = event.currentTarget;
        if (button.dataset.sure) { try { list((await call({action: 'remove', id: item.id})).services); done?.(); } catch (error) { tell(error.message, true); } return; }
        button.dataset.sure = '1';
        button.textContent = '确定移除';
      }}))));
  }
  const values = action => ({action, name: name.value, url: url.value, key: key.value, model: model.value});
  // 填好密钥后取一次可用的模型，供选择
  key.onchange = async () => {
    if (!key.value.trim() || !url.value.trim()) return;
    try {
      const {models} = await call(values('models'));
      choices.replaceChildren(...models.map(value => make('option', {value})));
      if (models.length && model.value && !models.includes(model.value)) tell(`这个密钥的可用模型中没有 ${model.value}，请清空“模型”后从列表中选择。`, true);
      else if (models.length) tell(`密钥可用，有 ${models.length} 个模型可选。`);
    } catch (error) { tell(error.message, true); }
  };
  body.onsubmit = async event => {
    event.preventDefault();
    ok.disabled = true;
    tell('正在测试连接，只发送一句测试语，不发送稿件…');
    try {
      const found = await call(values('save'));
      deskToast(`已添加 ${name.value || url.value}，可以用它改稿了`);
      list(found.services);
      done?.();
      dialog.close();
    } catch (error) { tell(error.message, true); }
    ok.disabled = false;
  };
  dialog.showModal();
  try {
    const found = await call();
    presets = found.presets;
    list(found.services);
    brand.append(...presets.map(item => make('button', {type: 'button', value: item.id, textContent: item.name, onclick: () => choose(item)})));
    choose(presets[0]);
  } catch (error) { tell(error.message, true); }
};
