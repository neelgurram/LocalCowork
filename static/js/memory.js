// Memory sidebar: list, search, add and delete long-term memories, plus the saved/recalled log.
(() => {
  let timer = null;

  async function load() {
    const q = App.$('#mem-search').value.trim();
    const data = await App.api('GET', `/api/memories?q=${encodeURIComponent(q)}`);
    App.$('#mem-count').textContent = data.total || '';
    const list = App.$('#mem-list');
    list.innerHTML = data.items.length ? '' : `<div class="empty">${q ? 'No matching memories.' : 'Nothing remembered yet. Tell the assistant about yourself or your preferences and it will remember across sessions.'}</div>`;
    for (const m of data.items) {
      const row = App.el(`<div class="mem"><div class="body"><div class="kind">${App.esc(m.kind)}</div>${App.esc(m.text)}</div>
        <button class="icon-btn xs" title="Forget this">${App.icon('x', 13)}</button></div>`);
      row.querySelector('button').onclick = async () => { await App.api('DELETE', `/api/memories/${m.id}`); load(); };
      list.appendChild(row);
    }
    App.$('#mem-log').innerHTML = data.log.length
      ? data.log.map(l => `<div class="log"><b>${App.esc(l.action)}</b><span>${App.esc(l.text)}</span></div>`).join('')
      : '<div class="empty">No activity yet.</div>';
  }

  App.memory = { load };

  App.on('ready', () => {
    App.$('#mem-search').oninput = () => { clearTimeout(timer); timer = setTimeout(load, 250); };
    App.$('#mem-add').onclick = async () => {
      const text = await App.ask({ title: 'Add a memory', text: 'A fact or preference the assistant should always know.', placeholder: 'User prefers TypeScript over JavaScript.', multiline: true });
      if (!text) return;
      try { await App.api('POST', '/api/memories', { text, kind: 'fact' }); } catch (e) { App.toast(e.message); }
      load();
    };
    App.on('server:memory', ev => {
      if (ev.action === 'saved') App.toast(`Remembered: ${ev.text}`);
      clearTimeout(timer);
      timer = setTimeout(load, 150);
    });
    load();
  });
})();
