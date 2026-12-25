/* 使用引导：逐步指出页面上的位置。每一步可点“下一步”，也可直接点被指出的地方。 */
(() => {
  const make = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  window.deskTour = (name, steps) => {
    if (document.getElementById('desk-tour')) return;
    const back = document.activeElement;
    const ring = make('div', {className: 'ring'}), title = make('h2'), text = make('p'), count = make('span', {className: 'count'});
    const skip = make('button', {type: 'button', className: 'skip', textContent: '跳过'}), before = make('button', {type: 'button', textContent: '上一步'});
    const next = make('button', {type: 'button', className: 'next'});
    const card = make('div', {className: 'card'}, title, text, make('div', {className: 'foot'}, count, skip, before, next));
    card.setAttribute('role', 'dialog');
    card.setAttribute('aria-label', '使用引导');
    const layer = make('div', {id: 'desk-tour'}, ring, card);
    document.body.append(layer);
    let place = -1, target = null;
    function locate() {
      const box = target?.getBoundingClientRect();
      ring.classList.toggle('none', !box);
      if (!box) {
        Object.assign(ring.style, {left: '50%', top: '50%', width: 0, height: 0});
        Object.assign(card.style, {left: `${(innerWidth - card.offsetWidth) / 2}px`, top: `${(innerHeight - card.offsetHeight) / 2}px`});
        return;
      }
      const gap = 6, top = Math.max(4, box.top - gap), bottom = Math.min(innerHeight - 4, box.bottom + gap);
      const left = Math.max(4, box.left - gap), right = Math.min(innerWidth - 4, box.right + gap);
      Object.assign(ring.style, {left: `${left}px`, top: `${top}px`, width: `${right - left}px`, height: `${bottom - top}px`});
      const {offsetWidth: width, offsetHeight: height} = card, space = 14;
      let x = Math.min(Math.max(12, box.left), innerWidth - width - 12), y = bottom + space;
      if (y + height > innerHeight - 8) y = top - height - space;
      if (y < 8) {
        y = Math.min(Math.max(12, top), innerHeight - height - 12);
        x = right + space + width < innerWidth ? right + space : Math.max(12, left - width - space);
      }
      Object.assign(card.style, {left: `${x}px`, top: `${y}px`});
    }
    function show(to, step = 1) {
      while (steps[to]?.at && !steps[to].always && !document.querySelector(steps[to].at)?.getClientRects().length) to += step;
      if (to < 0) return;
      if (to >= steps.length) return end();
      place = to;
      const now = steps[to];
      target = now.at ? document.querySelector(now.at) : null;
      if (!target?.getClientRects().length) target = null;
      target?.scrollIntoView({block: 'nearest'});
      title.textContent = now.title;
      text.textContent = now.text;
      count.textContent = `${to + 1} / ${steps.length}`;
      before.hidden = !to;
      skip.hidden = to === steps.length - 1;
      next.textContent = now.next || (to === steps.length - 1 ? '开始使用' : '下一步');
      locate();
      next.focus({preventScroll: true});
    }
    function end() {
      try { localStorage.setItem(`desk-tour:${name}`, 'done'); } catch { /* 下次会再出现 */ }
      layer.remove();
      removeEventListener('resize', locate);
      removeEventListener('scroll', locate, true);
      removeEventListener('keydown', keys, true);
      back?.focus?.({preventScroll: true});
    }
    function keys(event) {
      if (event.key === 'Escape') end();
      else if (event.key === 'ArrowRight') show(place + 1);
      else if (event.key === 'ArrowLeft') show(place - 1, -1);
      else if (event.key === 'Tab') {
        const items = [skip, before, next].filter(item => !item.hidden);
        items.at((items.indexOf(document.activeElement) + (event.shiftKey ? -1 : 1)) % items.length).focus();
      } else return;
      event.preventDefault();
      event.stopPropagation();
    }
    layer.onclick = event => {
      if (card.contains(event.target)) return;
      const box = ring.getBoundingClientRect();
      if (event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom) show(place + 1);
    };
    next.onclick = () => show(place + 1);
    before.onclick = () => show(place - 1, -1);
    skip.onclick = end;
    addEventListener('resize', locate);
    addEventListener('scroll', locate, true);
    addEventListener('keydown', keys, true);
    show(0);
  };
  window.deskTourSeen = name => { try { return localStorage.getItem(`desk-tour:${name}`) === 'done'; } catch { return true; } };
})();
