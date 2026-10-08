// Changes tab: shows a self-edit proposal as a coloured diff with Preview / Apply / Discard, plus undo history.
(() => {
  let current = null;

  function diffHtml(diff) {
    return diff.split('\n').slice(2).map(l => {
      const cls = l.startsWith('@@') ? 'h' : l.startsWith('+') ? 'a' : l.startsWith('-') ? 'd' : '';
      return `<span class="${cls}">${App.esc(l) || ' '}</span>`;
    }).join('');
  }

  async function render() {
    const body = App.$('#changes-body');
    body.innerHTML = '';
    const p = current;
    App.$('#changes-count').textContent = p && p.status === 'pending' ? '1' : '';
    if (!p) {
      body.appendChild(App.el('<div class="empty">No pending change. Switch the composer to Modify App and describe what you want changed; the diff shows up here for review.</div>'));
    } else {
      const pending = p.status === 'pending';
      const canPreview = pending && p.files.some(f => f.path.startsWith('static/'));
      const head = App.el(`<div class="change-head"><div class="req">${App.esc(p.request)}</div><div class="plan">${App.esc(p.plan)}</div>
        <div class="acts"><span class="badge ${App.esc(p.status)}">${App.esc(p.status)}</span><div class="spacer"></div>
        ${canPreview ? '<button class="btn sm" data-a="preview">Preview</button>' : ''}
        ${pending ? '<button class="btn sm danger" data-a="discard">Discard</button><button class="btn sm primary" data-a="apply">Apply</button>' : ''}</div></div>`);
      head.onclick = e => { const b = e.target.closest('[data-a]'); if (b) act(b.dataset.a); };
      body.appendChild(head);
      for (const f of p.files) {
        body.appendChild(App.el(`<div class="diff"><div class="diff-name"><span>${App.esc(f.path)}${f.is_new ? ' (new file)' : ''}</span>
          <span class="plus">+${f.added}</span><span class="minus">-${f.removed}</span></div><pre>${diffHtml(f.diff)}</pre></div>`));
      }
    }
    const backups = await App.api('GET', '/api/app/backups').catch(() => []);
    if (backups.length) {
      const hist = App.el('<div class="history"><div class="side-label" style="margin:0">Applied changes</div></div>');
      const firstLive = backups.find(b => !b.undone);
      for (const b of backups.slice(0, 8)) {
        const row = App.el(`<div class="row"><span title="${App.esc(b.request)}">${App.esc(b.request)}</span>
          ${b.undone ? '<span class="badge" style="flex:none">undone</span>' : b === firstLive ? `<button class="btn sm">${App.icon('undo', 13)}Undo</button>` : ''}</div>`);
        const btn = row.querySelector('button');
        if (btn) btn.onclick = undo;
        hist.appendChild(row);
      }
      body.appendChild(hist);
    }
  }

  async function act(action) {
    if (action === 'preview') return App.files.preview(`/preview/${current.id}/`, `Preview of: ${current.request}`, 1360);
    try {
      current = await App.api('POST', `/api/proposals/${current.id}/${action}`);
      App.toast(action === 'apply' ? 'Change applied. Reloading' : 'Change discarded.');
    } catch (e) { App.toast(e.message); }
    render();
  }

  async function undo() {
    if (!await App.confirm({ title: 'Undo the last applied change?', text: 'The previous versions of the edited files are restored from backup.', ok: 'Undo' })) return;
    try { await App.api('POST', '/api/app/undo'); App.toast('Change undone. Reloading'); } catch (e) { App.toast(e.message); }
    render();
  }

  async function open(id) {
    try { current = await App.api('GET', `/api/proposals/${id}`); } catch { current = null; }
    await render();
    App.files.showTab('changes');
  }

  App.changes = { open, render };
  App.on('ready', render);
})();
