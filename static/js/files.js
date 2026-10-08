// Right panel: tab switching, workspace file browser, file viewer/editor, and the preview iframe.
(() => {
  let cwd = '.', current = null, editing = false;
  const PREVIEWABLE = /\.(html?|svg)$/i;

  function showTab(name) {
    App.$$('#panel-tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === name));
    ['files', 'preview', 'changes'].forEach(t => { App.$(`#tab-${t}`).hidden = t !== name; });
    App.$('#app').classList.remove('no-panel');
  }

  async function list(path = cwd) {
    let data;
    try { data = await App.api('GET', `/api/files?path=${encodeURIComponent(path)}`); }
    catch { if (path !== '.') return list('.'); return; }
    cwd = data.path || '.';
    const parts = cwd === '.' ? [] : cwd.split('/');
    const crumbs = App.$('#crumbs');
    crumbs.innerHTML = '';
    const crumb = (label, target) => { const b = App.el(`<button>${App.esc(label)}</button>`); b.onclick = () => list(target); crumbs.appendChild(b); };
    crumb('workspace', '.');
    parts.forEach((p, i) => { crumbs.appendChild(App.el('<i>/</i>')); crumb(p, parts.slice(0, i + 1).join('/')); });
    const box = App.$('#file-list');
    box.innerHTML = data.entries.length ? '' : '<div class="empty">This folder is empty. Ask the assistant to create something.</div>';
    for (const e of data.entries) {
      const full = cwd === '.' ? e.name : `${cwd}/${e.name}`;
      const row = App.el(`<button class="entry${e.dir ? ' dir' : ''}">${App.icon(e.dir ? 'folder' : 'file', 15)}
        <span class="name">${App.esc(e.name)}</span><span class="size">${e.dir ? '' : App.fmtSize(e.size)}</span></button>`);
      row.onclick = () => (e.dir ? list(full) : open(full));
      box.appendChild(row);
    }
  }

  function renderViewer() {
    const body = App.$('#viewer-body');
    App.$('#viewer-name').textContent = current.path;
    App.$('#viewer-preview').hidden = !PREVIEWABLE.test(current.path);
    App.$('#viewer-edit').hidden = current.kind !== 'text';
    App.$('#viewer-edit').textContent = editing ? 'Cancel' : 'Edit';
    App.$('#viewer-save').hidden = !editing;
    if (current.kind === 'image') body.innerHTML = `<img src="/ws/${encodeURI(current.path)}?t=${Date.now()}" alt="">`;
    else if (current.kind !== 'text') body.innerHTML = `<div class="empty">Binary file (${App.fmtSize(current.size)}); no preview.</div>`;
    else if (editing) {
      body.innerHTML = '<textarea spellcheck="false"></textarea>';
      body.firstChild.value = current.content;
    } else {
      body.innerHTML = `<pre class="code">${current.content.split('\n').map(l => `<span>${App.esc(l) || ' '}</span>`).join('')}</pre>`;
    }
  }

  async function open(path) {
    try { current = await App.api('GET', `/api/file?path=${encodeURIComponent(path)}`); }
    catch (e) { return App.toast(e.message); }
    editing = false;
    App.$('#browser').hidden = true;
    App.$('#viewer').hidden = false;
    showTab('files');
    renderViewer();
  }

  // desktopWidth: render the page at that width and scale it down to fit the panel (used for app previews).
  let desktopWidth = 0;
  function fitPreview() {
    const frame = App.$('#preview-frame'), wrap = App.$('#preview-wrap');
    const k = desktopWidth && wrap.clientWidth ? Math.min(1, wrap.clientWidth / desktopWidth) : 1;
    frame.style.width = k < 1 ? `${desktopWidth}px` : '100%';
    frame.style.height = k < 1 ? `${wrap.clientHeight / k}px` : '100%';
    frame.style.transform = k < 1 ? `scale(${k})` : 'none';
  }

  function preview(url, label, width = 0) {
    const frame = App.$('#preview-frame');
    frame.classList.remove('blank');
    frame.src = url;
    desktopWidth = width;
    App.$('#preview-label').textContent = label;
    showTab('preview');
    fitPreview();
  }

  App.files = { list, open, preview, showTab };

  App.on('ready', () => {
    App.$('#panel-tabs').onclick = e => { const b = e.target.closest('button'); if (b) showTab(b.dataset.tab); };
    App.$('#files-refresh').onclick = () => list();
    App.$('#viewer-back').onclick = () => { App.$('#viewer').hidden = true; App.$('#browser').hidden = false; current = null; list(); };
    App.$('#viewer-edit').onclick = () => { editing = !editing; renderViewer(); };
    App.$('#viewer-save').onclick = async () => {
      const content = App.$('#viewer-body textarea').value;
      try { await App.api('PUT', '/api/file', { path: current.path, content }); } catch (e) { return App.toast(e.message); }
      current.content = content;
      editing = false;
      renderViewer();
      App.toast(`Saved ${current.path}`);
    };
    App.$('#viewer-preview').onclick = () => preview(`/ws/${encodeURI(current.path)}`, current.path);
    App.$('#preview-reload').onclick = () => { const f = App.$('#preview-frame'); if (f.getAttribute('src')) f.src = f.src; };
    App.$('#preview-frame').classList.add('blank');
    new ResizeObserver(fitPreview).observe(App.$('#preview-wrap'));
    App.$('#toggle-sidebar').onclick = () => App.$('#app').classList.toggle('no-sidebar');
    App.$('#toggle-panel').onclick = () => App.$('#app').classList.toggle('no-panel');
    App.on('files-changed', () => { if (App.$('#viewer').hidden) list(); else list(cwd); });
    list('.');
  });
})();
