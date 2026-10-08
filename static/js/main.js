// Boot: load state, restore the last session, connect the server event stream (memory updates + live reload).
(async () => {
  const S = App.state;
  App.$$('[data-icon]').forEach(e => { e.innerHTML = App.icon(e.dataset.icon); });

  function renderStatus() {
    const i = S.info;
    App.$('#status').innerHTML = i.ollama_ok
      ? `<div><span class="dot"></span>Ollama connected, ${S.models.length} models</div><div>Memory: ${App.esc(i.embedder === 'hash' ? 'built-in hash embeddings' : i.embed_model)}</div>`
      : '<div><span class="dot off"></span>Ollama not reachable</div><div>Start Ollama, then reload.</div>';
  }

  async function loadState() {
    const info = await App.api('GET', '/api/state');
    S.info = info; S.settings = info.settings; S.models = info.models;
    renderStatus();
  }

  function connectEvents() {
    const es = new EventSource('/api/events');
    es.onmessage = m => {
      const ev = JSON.parse(m.data);
      if (ev.type === 'hello') {
        // A different boot id means the Python backend restarted (e.g. after a self-edit): refresh.
        if (S.info.boot_id && ev.boot_id !== S.info.boot_id) location.reload();
      } else if (ev.type === 'reload') {
        // Never interrupt a reply that is still streaming; reload as soon as it finishes.
        if (!S.busy) location.reload();
        else App.on('idle', () => location.reload());
      } else {
        App.emit(`server:${ev.type}`, ev);
      }
    };
  }

  try {
    await loadState();
  } catch (e) {
    App.$('#messages').innerHTML = `<div class="welcome"><h1>Cannot reach the server</h1><p>${App.esc(e.message)}</p></div>`;
    return;
  }
  await App.sessions.load();
  App.emit('ready');

  let saved = null;
  try { saved = localStorage.getItem('cowork.session'); } catch {}
  const start = S.sessions.find(s => s.id === saved) || S.sessions[0];
  if (start) await App.sessions.select(start.id);
  else await App.sessions.create();

  connectEvents();
  App.$('#input').focus();
})();
