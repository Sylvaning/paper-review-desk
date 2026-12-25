/* 右下角的保存提示；首页、审阅、修订、写作四个页面共用。 */
(() => {
  const KEY = 'desk-toast';
  const make = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  /* host：对话框打开时，备用的文本框须放在对话框内才能选中 */
  const copy = window.deskCopy = async (text, host = document.body) => {
    try { await navigator.clipboard.writeText(text); return true; } catch { /* 改用旧方法 */ }
    const area = make('textarea', {value: text});
    host.append(area);
    area.select();
    const done = document.execCommand('copy');
    area.remove();
    return done;
  };
  /* path：保存位置；download：另存到本机的地址；bad：出错提示，手动关闭后才消失 */
  window.deskToast = (text, {path = '', download = '', bad = false} = {}) => {
    let stack = document.getElementById('desk-toasts');
    if (!stack) {
      stack = make('div', {id: 'desk-toasts'});
      stack.setAttribute('role', 'status');
      document.body.append(stack);
    }
    const close = make('button', {type: 'button', className: 'close', title: '关闭', textContent: '×'});
    close.setAttribute('aria-label', '关闭提示');
    const box = make('div', {className: `desk-toast${bad ? ' bad' : ''}`}, make('strong', {textContent: text}), close);
    if (path) box.append(make('code', {textContent: path, title: path}));
    const foot = make('div', {className: 'actions'});
    if (path) {
      const button = make('button', {type: 'button', textContent: '复制路径'});
      button.onclick = async () => { button.textContent = await copy(path) ? '已复制' : '复制失败'; };
      foot.append(button);
    }
    if (download) foot.append(make('a', {href: download, textContent: '下载到本机'}));
    if (foot.childElementCount) box.append(foot);
    let timer;
    const leave = () => { if (!bad) timer = setTimeout(() => box.remove(), 9000); };
    box.onmouseenter = () => clearTimeout(timer);
    box.onmouseleave = leave;
    close.onclick = () => { clearTimeout(timer); box.remove(); };
    while (stack.childElementCount > 2) stack.firstElementChild.remove();
    stack.append(box);
    leave();
  };
  /* 保存后随即跳转页面时，提示留到下一页显示 */
  window.deskToastNext = (text, options) => {
    try { sessionStorage.setItem(KEY, JSON.stringify([text, options])); } catch { /* 只是不显示提示 */ }
  };
  function waiting() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(KEY));
      sessionStorage.removeItem(KEY);
      if (saved) deskToast(...saved);
    } catch { /* 没有可显示的提示 */ }
  }
  if (document.body) waiting(); else addEventListener('DOMContentLoaded', waiting);
})();
