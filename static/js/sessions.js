// Session management: list, create, select, rename and delete chat sessions in the left sidebar.
(() => {
  const S = App.state;

  function render() {
    const list = App.$('#session-list');
    list.innerHTML = '';
    if (!S.sessions.length) list.innerHTML = '<div class="empty">No sessions yet.</div>';
    for (const s of S.sessions) {
      const row = App.el(`<div class="session${s.id === S.sessionId ? ' on' : ''}">
        <span class="name">${App.esc(s.title)}</span><span class="when">${App.timeAgo(s.updated)}</span>
        <span class="acts"><button class="icon-btn xs" data-a="rename" title="Rename">${App.icon('edit', 13)}</button>
        <button class="icon-btn xs" data-a="delete" title="Delete">${App.icon('trash', 13)}</button></span></div>`);
      row.onclick = e => {
        const act = e.target.closest('[data-a]');
        if (!act) return select(s.id);
        act.dataset.a === 'rename' ? rename(s) : remove(s);
      };
      list.appendChild(row);
    }
    const cur = S.sessions.find(s => s.id === S.sessionId);
    App.$('#session-title').textContent = cur ? cur.title : 'New session';
  }

  async function load() {
    S.sessions = await App.api('GET', '/api/sessions');
    render();
  }

  async function select(id) {
    if (S.busy) return App.toast('Wait for the current reply to finish, or stop it first.');
    S.sessionId = id;
    try { localStorage.setItem('cowork.session', id || ''); } catch {}
    render();
    App.emit('session', id);
  }

  async function create() {
    const s = await App.api('POST', '/api/sessions');
    S.sessions.unshift(s);
    await select(s.id);
    return s;
  }

  async function rename(s) {
    const title = await App.ask({ title: 'Rename session', value: s.title });
    if (!title) return;
    await App.api('PATCH', `/api/sessions/${s.id}`, { title });
    await load();
  }

  async function remove(s) {
    if (!await App.confirm({ title: 'Delete this session?', text: `"${s.title}" and its messages will be removed. Memories learned from it are kept.`, ok: 'Delete' })) return;
    await App.api('DELETE', `/api/sessions/${s.id}`);
    if (S.sessionId === s.id) { S.sessionId = null; App.emit('session', null); }
    await load();
  }

  App.sessions = { load, select, create, render };

  App.on('ready', () => {
    App.$('#new-session').onclick = () => {
      // Reuse an untouched empty session instead of piling up blanks.
      const blank = S.sessions.find(s => s.title === 'New session');
      blank ? select(blank.id) : create();
      App.$('#input').focus();
    };
    App.$('#session-title').onclick = () => {
      const cur = S.sessions.find(s => s.id === S.sessionId);
      if (cur) rename(cur);
    };
    App.$('#side-tabs').onclick = e => {
      const b = e.target.closest('button');
      if (!b) return;
      App.$$('#side-tabs button').forEach(x => x.classList.toggle('on', x === b));
      App.$('#side-sessions').hidden = b.dataset.tab !== 'sessions';
      App.$('#side-memory').hidden = b.dataset.tab !== 'memory';
    };
  });
})();
