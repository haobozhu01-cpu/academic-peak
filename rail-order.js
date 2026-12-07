// The direct children are both the visible order and the keyboard reading order.
(() => {
  function attach(rail) {
    if (rail.dataset.reorderReady) return;
    rail.dataset.reorderReady = 'true';
    const storageKey = 'peak.rail.v1.' + (rail.dataset.siteRail || 'main');
    const rows = () => [...rail.children].filter(row => row.hasAttribute('data-rail-id'));
    const order = () => rows().map(row => row.dataset.railId);
    function restore(serialized) {
      if (!serialized) return;
      try {
        const ids = JSON.parse(serialized);
        if (!Array.isArray(ids)) return;
        const items = rows();
        const sorted = [...new Set([...ids, ...order()])].map(id => items.find(row => row.dataset.railId === id)).filter(Boolean);
        for (const row of sorted) rail.append(row);
      } catch { /* The default order is usable without storage. */ }
    }
    function save() {
      try { localStorage.setItem(storageKey, JSON.stringify(order())); } catch { /* Private storage may be disabled. */ }
    }
    function move(row, target) {
      const current = rows();
      if (!target || target === row) return;
      if (current.indexOf(row) < current.indexOf(target)) target.after(row);
      else target.before(row);
    }
    try { restore(localStorage.getItem(storageKey)); } catch { /* Session-only ordering. */ }
    window.addEventListener('storage', event => {
      if (event.key === storageKey) restore(event.newValue);
    });
    for (const row of rows()) {
      const handle = document.createElement('button');
      handle.type = 'button';
      handle.className = 'rail-grip';
      handle.setAttribute('aria-label', '调整' + row.textContent.trim() + '的位置');
      handle.title = '拖动调整顺序，或聚焦后使用方向键';
      handle.innerHTML = '<svg width="12" height="16" viewBox="0 0 12 16" fill="currentColor" aria-hidden="true"><circle cx="4" cy="4" r="1.1"/><circle cx="8" cy="4" r="1.1"/><circle cx="4" cy="8" r="1.1"/><circle cx="8" cy="8" r="1.1"/><circle cx="4" cy="12" r="1.1"/><circle cx="8" cy="12" r="1.1"/></svg>';
      row.append(handle);
      handle.addEventListener('keydown', event => {
        const sign = ({ArrowUp:-1,ArrowDown:1,ArrowLeft:-1,ArrowRight:1})[event.key];
        if (!sign) return;
        event.preventDefault();
        event.stopPropagation();
        const current = rows();
        move(row, current[current.indexOf(row)+sign]);
        handle.focus({preventScroll:true});
        save();
      });
      handle.addEventListener('pointerdown', event => {
        if (!event.isPrimary || event.button !== 0) return;
        event.preventDefault();
        const original = JSON.stringify(order());
        const id = event.pointerId;
        handle.focus({preventScroll:true});
        row.classList.add('rail-moving');
        const listeners = new AbortController();
        function end(commit) {
          listeners.abort();
          row.classList.remove('rail-moving');
          if (commit) save(); else restore(original);
          handle.focus({preventScroll:true});
        }
        window.addEventListener('pointermove', e => {
          if (e.pointerId !== id) return;
          const target = document.elementFromPoint(e.clientX,e.clientY)?.closest('[data-rail-id]');
          if (target?.parentNode === rail && target !== row) move(row,target);
        }, {signal:listeners.signal});
        window.addEventListener('pointerup', e => { if (e.pointerId === id) end(true); }, {signal:listeners.signal});
        window.addEventListener('pointercancel', e => { if (e.pointerId === id) end(false); }, {signal:listeners.signal});
        window.addEventListener('blur', () => end(false), {signal:listeners.signal});
        window.addEventListener('keydown', e => { if (e.key === 'Escape') end(false); }, {signal:listeners.signal});
      });
    }
  }
  function scan(root) {
    if (root.matches?.('[data-site-rail]')) attach(root);
    root.querySelectorAll?.('[data-site-rail]').forEach(attach);
  }
  scan(document);
  new MutationObserver(changes => {
    for (const change of changes) for (const node of change.addedNodes) scan(node);
  }).observe(document.body, {childList:true, subtree:true});
})();
