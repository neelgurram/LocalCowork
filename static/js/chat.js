// Chat: renders the message stream (text, tool cards, approvals, memory recall, proposals) and streams replies.
(() => {
  const S = App.state;
  const box = () => App.$('#messages');
  const TOOL_LABEL = { list_dir: 'List', read_file: 'Read', search_files: 'Search', write_file: 'Write', edit_file: 'Edit', run_command: 'Run', edit_source: 'Edit source' };
  let abort = null;

  const nearBottom = () => box().scrollHeight - box().scrollTop - box().clientHeight < 140;
  const scroll = force => { if (force || nearBottom()) box().scrollTop = box().scrollHeight; };

  function welcome() {
    const w = App.el(`<div class="welcome"><h1>What are we working on?</h1>
      <p>Runs locally on ${App.esc(S.settings.model)} through Ollama. Remembers what you tell it across sessions.</p>
      <div class="suggest">
        <button data-mode="cowork" data-t="List the files in my workspace and summarise what is there.">Explore the workspace<small>List and summarise files</small></button>
        <button data-mode="cowork" data-t="Create a file called notes.md with a short to-do list for today.">Write a file<small>Create notes.md in the workspace</small></button>
        <button data-mode="chat" data-t="Remember that I prefer short answers and that I mostly write Python.">Teach it about you<small>Saved to long-term memory</small></button>
        <button data-mode="modify" data-t="Add a dark mode toggle button to the top bar.">Modify this app<small>Add a dark mode toggle</small></button>
      </div></div>`);
    w.onclick = async e => {
      const b = e.target.closest('button');
      if (!b) return;
      await App.saveSettings({ mode: b.dataset.mode });
      App.$('#input').value = b.dataset.t;
      App.$('#input').focus();
    };
    return w;
  }

  function addUser(text, meta) {
    const tag = meta && meta.mode === 'modify' ? '<span class="tag">Modify App</span>' : '';
    box().appendChild(App.el(`<div class="turn user"><div class="bubble">${tag}${App.esc(text)}</div></div>`));
  }

  function newTurn() {
    const root = App.el('<div class="turn assistant"></div>');
    box().appendChild(root);
    return { root, textEl: null, buf: '', tools: {}, queue: [], statusEl: null };
  }

  function setStatus(turn, text) {
    if (!text) { turn.statusEl && turn.statusEl.remove(); turn.statusEl = null; return; }
    if (!turn.statusEl) turn.statusEl = App.el('<div class="line"><span class="spin"></span><span></span></div>');
    turn.statusEl.lastChild.textContent = text;
    turn.root.appendChild(turn.statusEl);  // keep it last
  }

  function addText(turn, text) {
    if (!turn.textEl) { turn.textEl = App.el('<div class="txt"></div>'); turn.root.appendChild(turn.textEl); turn.buf = ''; }
    turn.buf += text;
    const el = turn.textEl;
    el.src = turn.buf;
    if (!el.raf) el.raf = requestAnimationFrame(() => { el.raf = 0; el.innerHTML = App.md(el.src); scroll(); });
  }

  function addLine(turn, text, cls = '') {
    turn.root.appendChild(App.el(`<div class="line ${cls}">${App.esc(text)}</div>`));
  }

  function addTool(turn, id, name, args) {
    const arg = args.path ?? args.command ?? args.pattern ?? '';
    const card = App.el(`<div class="tool" data-state="run">
      <button class="tool-head"><span class="dot"></span><span class="tool-name">${App.esc(TOOL_LABEL[name] || name)}</span>
      <span class="tool-arg">${App.esc(arg)}</span><span class="chev">${App.icon('chevron', 14)}</span></button>
      <div class="tool-body" hidden><div class="cap">Input</div><pre class="tool-in"></pre><div class="cap">Result</div><pre class="tool-out">Running</pre></div></div>`);
    card.querySelector('.tool-in').textContent = Object.entries(args).map(([k, v]) => `${k}: ${v}`).join('\n');
    card.querySelector('.tool-head').onclick = () => { card.classList.toggle('open'); card.querySelector('.tool-body').hidden = !card.classList.contains('open'); };
    card.toolName = name; card.toolArgs = args;
    turn.textEl = null;
    turn.root.appendChild(card);
    turn.tools[id] = card;
    turn.queue.push(card);
    return card;
  }

  function finishTool(card, ok, result) {
    card.dataset.state = ok ? 'ok' : 'err';
    card.querySelector('.tool-out').textContent = result;
    const bar = card.querySelector('.approve');
    if (bar) bar.remove();
    if (card.autoOpened) { card.autoOpened = false; card.classList.remove('open'); card.querySelector('.tool-body').hidden = true; }
  }

  function addApproval(turn, ev) {
    const card = turn.tools[ev.id];
    if (!card) return;
    card.dataset.state = 'ask';
    card.autoOpened = !card.classList.contains('open');
    card.classList.add('open');
    card.querySelector('.tool-body').hidden = false;
    card.querySelector('.tool-out').textContent = 'Waiting for your approval';
    const bar = App.el(`<div class="approve"><span>${App.esc(ev.reason)}</span>
      <button class="btn sm" data-a="0">Deny</button><button class="btn sm primary" data-a="1">Allow</button></div>`);
    bar.onclick = e => {
      const b = e.target.closest('button');
      if (!b) return;
      App.api('POST', '/api/approve', { id: ev.id, allow: b.dataset.a === '1' });
      bar.remove();
      card.dataset.state = 'run';
    };
    card.appendChild(bar);
    scroll(true);
  }

  function addRecall(turn, ev) {
    const items = [...ev.facts.map(f => f.text), ...ev.episodes.map(e => `Past conversation: ${e.text}`)];
    turn.root.appendChild(App.el(`<details class="recall"><summary>${App.icon('memory', 13)}Recalled ${items.length} ${items.length === 1 ? 'memory' : 'memories'}</summary>
      <ul>${items.map(t => `<li>${App.esc(t)}</li>`).join('')}</ul></details>`));
  }

  function addProposal(turn, p) {
    const added = p.files.reduce((n, f) => n + f.added, 0), removed = p.files.reduce((n, f) => n + f.removed, 0);
    const card = App.el(`<div class="proposal"><div class="info"><strong>Proposed change</strong>
      <small>${p.files.map(f => App.esc(f.path)).join(', ')} <span class="plus">+${added}</span> <span class="minus">-${removed}</span></small></div>
      <button class="btn sm primary">Review diff</button></div>`);
    card.querySelector('button').onclick = () => App.changes.open(p.id);
    turn.root.appendChild(card);
  }

  function handle(turn, ev) {
    if (ev.type !== 'status') setStatus(turn, null);
    switch (ev.type) {
      case 'delta': addText(turn, ev.text); break;
      case 'text_reset': if (turn.textEl) { turn.textEl.remove(); turn.textEl = null; } break;
      case 'status': setStatus(turn, ev.text); break;
      case 'notice': addLine(turn, ev.text); break;
      case 'error': addLine(turn, ev.text, 'err'); break;
      case 'recall': addRecall(turn, ev); break;
      case 'usage': App.composer.setUsage(ev); break;
      case 'tool_call': addTool(turn, ev.id, ev.name, ev.args); setStatus(turn, 'Working'); break;
      case 'approval': addApproval(turn, ev); break;
      case 'tool_result': {
        const card = turn.tools[ev.id];
        if (card) finishTool(card, ev.ok, ev.result);
        if (ev.ok && ['write_file', 'edit_file', 'run_command'].includes(ev.name)) App.emit('files-changed');
        if (ev.ok && ['write_file', 'edit_file'].includes(ev.name)) App.files.open(card.toolArgs.path);
        setStatus(turn, 'Thinking');
        break;
      }
      case 'proposal': addProposal(turn, ev.proposal); App.changes.open(ev.proposal.id); break;
    }
    scroll();
  }

  async function load(id) {
    box().innerHTML = '';
    App.composer.setUsage(null);
    const msgs = id ? await App.api('GET', `/api/sessions/${id}/messages`) : [];
    if (id !== S.sessionId) return;
    if (!msgs.length) { box().appendChild(welcome()); return; }
    let turn = null;
    for (const m of msgs) {
      if (m.role === 'user') { addUser(m.content, m.meta); turn = null; continue; }
      turn = turn || newTurn();
      if (m.role === 'assistant') {
        if (m.content) { turn.textEl = null; addText(turn, m.content); }
        (m.tool_calls || []).forEach((c, i) => addTool(turn, `h${turn.queue.length}${i}`, c.function.name, c.function.arguments || {}));
        if (m.meta && m.meta.proposal) {
          const t = turn;
          App.api('GET', `/api/proposals/${m.meta.proposal}`).then(p => addProposal(t, p)).catch(() => {});
        }
      } else if (m.role === 'tool') {
        const card = turn.queue.find(c => c.dataset.state === 'run');
        if (card) finishTool(card, m.ok !== false, m.content);
      }
    }
    App.$$('.tool[data-state="run"]', box()).forEach(c => finishTool(c, false, 'Interrupted'));
    requestAnimationFrame(() => scroll(true));
  }

  async function send(text) {
    text = text.trim();
    if (!text || S.busy) return;
    if (!S.sessionId) await App.sessions.create();
    const w = App.$('.welcome', box());
    if (w) w.remove();
    addUser(text, { mode: S.settings.mode });
    const turn = newTurn();
    setStatus(turn, S.settings.mode === 'modify' ? 'Planning the change' : 'Thinking');
    scroll(true);
    S.busy = true;
    App.composer.setBusy(true);
    abort = new AbortController();
    try {
      const res = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: S.sessionId, text }), signal: abort.signal });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `Request failed (${res.status})`);
      const reader = res.body.getReader(), dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf('\n')) >= 0) {
          const line = buf.slice(0, i);
          buf = buf.slice(i + 1);
          if (line.trim()) handle(turn, JSON.parse(line));
        }
      }
    } catch (e) {
      setStatus(turn, null);
      addLine(turn, e.name === 'AbortError' ? 'Stopped.' : e.message, e.name === 'AbortError' ? '' : 'err');
    } finally {
      setStatus(turn, null);
      App.$$('.tool[data-state="run"], .tool[data-state="ask"]', turn.root).forEach(c => finishTool(c, false, 'Interrupted'));
      S.busy = false;
      abort = null;
      App.composer.setBusy(false);
      App.sessions.load();
      App.emit('idle');
    }
  }

  App.chat = { load, send, stop: () => abort && abort.abort() };

  App.on('ready', () => {
    const input = App.$('#input');
    const grow = () => { input.style.height = 'auto'; input.style.height = `${Math.min(input.scrollHeight, 220)}px`; };
    const submit = () => {
      if (S.busy) return App.chat.stop();
      const text = input.value;
      if (!text.trim()) return;
      input.value = '';
      try { localStorage.removeItem('cowork.draft'); } catch {}
      grow();
      send(text);
    };
    try { input.value = localStorage.getItem('cowork.draft') || ''; } catch {}
    input.oninput = () => { grow(); try { localStorage.setItem('cowork.draft', input.value); } catch {} };
    input.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!S.busy) submit(); } };
    App.$('#send-btn').onclick = submit;
    App.on('session', load);
    grow();
  });
})();
