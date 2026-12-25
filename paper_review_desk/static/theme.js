/* 主题选择：在页面绘制前生效，三个页面共用同一设置。 */
(() => {
  const themes = [
    ['auto', '跟随系统', '#ffffff', '#242928'], ['light', '默认浅色', '#ffffff', '#1e3a5f'], ['sepia', '米黄护眼', '#fbf5e6', '#7a3e12'],
    ['green', '豆沙绿', '#e9f3e6', '#1c5a3a'], ['mist', '雾蓝', '#f6f9fc', '#14538c'], ['dark', '深灰', '#242928', '#97d5fa'],
    ['midnight', '夜黑', '#10141c', '#a5b8ff'], ['contrast', '高对比度', '#ffffff', '#000000'],
  ];
  const system = matchMedia('(prefers-color-scheme: dark)');
  const root = document.documentElement;
  const read = () => {
    let saved = null;
    try { saved = localStorage.getItem('desk-theme'); } catch { /* 浏览器禁用了存储 */ }
    return themes.some(([id]) => id === saved) ? saved : 'light';
  };
  let chosen = read();
  function apply() {
    root.dataset.theme = chosen === 'auto' ? (system.matches ? 'dark' : 'light') : chosen;
    root.dataset.scheme = ['dark', 'midnight'].includes(root.dataset.theme) ? 'dark' : 'light';
    dispatchEvent(new Event('desk-theme'));
  }
  apply();
  system.addEventListener('change', apply);
  addEventListener('storage', event => { if (event.key === 'desk-theme') { chosen = read(); apply(); } });

  /* 浮出菜单：button 点开，fill(panel) 填内容；点别处或按 Esc 关闭 */
  window.deskMenu = (button, className, fill) => {
    const panel = document.createElement('div');
    panel.className = className;
    panel.hidden = true;
    panel.setAttribute('role', 'menu');
    document.body.append(panel);
    button.setAttribute('aria-haspopup', 'menu');
    button.setAttribute('aria-expanded', 'false');
    const close = () => { panel.hidden = true; button.setAttribute('aria-expanded', 'false'); };
    button.addEventListener('click', () => {
      if (!panel.hidden) return close();
      fill(panel, close);
      panel.hidden = false;
      button.setAttribute('aria-expanded', 'true');
      const box = button.getBoundingClientRect();
      panel.style.left = `${Math.max(8, Math.min(box.right - panel.offsetWidth, innerWidth - panel.offsetWidth - 8))}px`;
      panel.style.top = `${box.bottom + 6}px`;
      panel.style.maxHeight = `${innerHeight - box.bottom - 16}px`;
      panel.style.overflowY = 'auto';
      // 列表很长时直接停在当前项
      const chosen = panel.querySelector('[aria-checked="true"], [aria-current]');
      if (chosen) panel.scrollTop = chosen.offsetTop - (panel.clientHeight - chosen.offsetHeight) / 2;
      (chosen || panel.querySelector('button, a'))?.focus({preventScroll: true});
    });
    addEventListener('mousedown', event => { if (!panel.hidden && !panel.contains(event.target) && !button.contains(event.target)) close(); });
    panel.addEventListener('keydown', event => {
      const items = [...panel.querySelectorAll('button, a')];
      const step = {ArrowDown: 1, ArrowUp: -1}[event.key];
      if (step) { event.preventDefault(); items.at((items.indexOf(document.activeElement) + step) % items.length).focus(); }
      if (event.key === 'Escape') { event.stopPropagation(); close(); button.focus(); }
    });
    return close;
  };
  window.deskThemeMenu = button => deskMenu(button, 'theme-pop', (panel, close) => {
    panel.replaceChildren(...themes.map(([id, name, paper, ink]) => {
      const item = document.createElement('button');
      const swatch = document.createElement('i');
      swatch.style.background = `linear-gradient(90deg, ${paper} 60%, ${ink} 60%)`;
      item.type = 'button';
      item.setAttribute('role', 'menuitemradio');
      item.setAttribute('aria-checked', String(id === chosen));
      item.append(swatch, name);
      item.onclick = () => {
        chosen = id;
        try { localStorage.setItem('desk-theme', id); } catch { /* 只在本页生效 */ }
        apply();
        close();
        button.focus();
      };
      return item;
    }));
  });
})();
