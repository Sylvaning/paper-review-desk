/* 字数统计与左下角的状态栏；审阅、修订、写作三个页面共用。 */
(() => {
  const CJK = /[\u3000-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\u2014\u2018\u2019\u201c\u201d\u2026]/g;
  const HAN = /[\u3400-\u9fff\uf900-\ufaff]/g;
  /* 与 Word 的“字数”口径接近：每个汉字和中文标点计 1，连续的英文或数字计 1；公式不计。 */
  window.deskCount = text => {
    const source = text.replace(/\\\$/g, ' ').replace(/\$[^$]*\$/g, ' ');
    const han = source.match(HAN)?.length || 0;
    const chinese = han ? source.match(CJK).length : 0;
    const words = source.replace(CJK, han ? ' ' : match => /[\u2018\u2019]/.test(match) ? "'" : ' ').split(/\s+/).filter(word => /[\p{L}\p{N}]/u.test(word)).length;
    return {total: chinese + words, han, words, unit: han ? '字' : '词'};
  };
  /* 去掉 Markdown 记号，只留读者看到的文字 */
  window.deskPlain = text => text
    .replace(/^---\n[\s\S]*?\n---\n/, head => [...head.matchAll(/^(?:title|author)\s*:\s*(.+)$/gim)].map(match => match[1]).join('\n') + '\n')
    .replace(/<!--[\s\S]*?-->/g, ' ').replace(/\$\$[\s\S]*?\$\$/g, ' ').replace(/^\s*(?:```|~~~).*$/gm, ' ')
    .replace(/^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/gm, ' ').replace(/!\[([^\]]*)\]\([^)]*\)(?:\{[^}]*\})?/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/<\/?[a-z][^>]*>/gi, '').replace(/^\s{0,3}(?:#{1,6}|>|[-*+])\s+/gm, '')
    .replace(/\\([\\`*_{}[\]()#+\-.!|~^<>])/g, '$1').replace(/\*\*|__|~~|`|(?<=\S)\*|\*(?=\S)/g, '').replace(/\|/g, ' ');

  const rows = [['total', '全文', 'FileText'], ['section', '章节', 'Heading'], ['selection', '选中', 'Type'], ['updated', '更新', 'Clock']];
  window.deskStatus = () => {
    const icon = name => window.lucide?.[name] ? lucide.createElement(lucide[name]) : '';
    const make = (tag, props = {}, ...children) => {
      const node = Object.assign(document.createElement(tag), props);
      node.append(...children);
      return node;
    };
    const cells = {};
    const list = make('dl', {}, ...rows.map(([key, name, picture]) => {
      cells[key] = make('dd', {textContent: '—'});
      return make('div', {}, make('dt', {}, icon(picture), name), cells[key]);
    }));
    const hide = make('button', {type: 'button', title: '隐藏字数栏'}, icon('EyeOff') || '×');
    const show = make('button', {type: 'button', title: '显示字数栏', className: 'desk-status-show'}, icon('Hash') || '#', '字数');
    hide.setAttribute('aria-label', hide.title);
    const box = make('aside', {id: 'desk-status'}, list, hide, show);
    box.setAttribute('aria-label', '字数与更新时间');
    const phone = matchMedia('(max-width: 720px)').matches;
    let open = !phone;
    try { open = (localStorage.getItem('desk-status') || (phone ? 'off' : 'on')) === 'on'; } catch { /* 只在本页生效 */ }
    function apply() {
      list.hidden = hide.hidden = !open;
      show.hidden = open;
      document.documentElement.classList.toggle('desk-status-open', open);
    }
    function toggle() {
      open = !open;
      try { localStorage.setItem('desk-status', open ? 'on' : 'off'); } catch { /* 只在本页生效 */ }
      apply();
      (open ? hide : show).focus();
    }
    hide.onclick = show.onclick = toggle;
    apply();
    document.body.append(box);
    const amount = count => `${count.total.toLocaleString()} ${count.unit}`;
    const detail = count => `汉字 ${count.han.toLocaleString()}，英文与数字 ${count.words.toLocaleString()}；中文标点计入，公式不计`;
    return {
      count(key, text, extra = '') {
        const value = deskCount(text);
        cells[key].textContent = text.trim() ? amount(value) : '—';
        cells[key].parentElement.title = text.trim() ? [extra, detail(value)].filter(Boolean).join('\n') : extra;
      },
      text(key, value, title = '') { cells[key].textContent = value || '—'; cells[key].parentElement.title = title; },
      drop(key) { cells[key].parentElement.remove(); },
    };
  };
  window.deskTime = seconds => seconds ? new Date(seconds * 1000).toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false}).replace('/', '-') : '';
})();
