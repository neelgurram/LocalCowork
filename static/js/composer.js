// Composer controls: mode switch, permission mode, model picker, effort level, context window meter.
(() => {
  const PERMS = [
    { value: 'ask', label: 'Ask permissions', hint: 'Ask before writing files or running commands' },
    { value: 'accept_edits', label: 'Accept edits', hint: 'Write files freely, ask before commands' },
    { value: 'auto', label: 'Auto', hint: 'Run everything except blocked destructive commands' },
  ];
  const EFFORTS = [
    { value: 'low', label: 'Low', hint: 'Up to 4 tool steps, short answers' },
    { value: 'medium', label: 'Medium', hint: 'Up to 8 tool steps' },
    { value: 'high', label: 'High', hint: 'Up to 16 tool steps, plans before acting' },
  ];
  const PLACEHOLDER = {
    cowork: 'Describe a task for your workspace, or ask anything',
    chat: 'Ask anything',
    modify: 'Describe a change to this app, e.g. "add a dark mode toggle"',
  };
  let usage = null;

  const label = (list, v) => (list.find(i => i.value === v) || {}).label || v;

  function ring(frac) {
    const c = 2 * Math.PI * 6;
    return `<svg class="ring${frac > 0.85 ? ' hot' : ''}" width="16" height="16" viewBox="0 0 16 16">
      <circle class="track" cx="8" cy="8" r="6"/><circle class="fill" cx="8" cy="8" r="6" stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - Math.min(frac, 1))}"/></svg>`;
  }

  function render() {
    const s = App.state.settings;
    App.$('#app').dataset.mode = s.mode;
    App.$$('#mode-seg button').forEach(b => b.classList.toggle('on', b.dataset.mode === s.mode));
    App.$('#input').placeholder = PLACEHOLDER[s.mode];
    App.$('#perm-btn').innerHTML = `${App.icon('shield', 14)}<b>${label(PERMS, s.permission)}</b>`;
    App.$('#perm-btn').hidden = s.mode !== 'cowork';
    App.$('#model-btn').innerHTML = `${App.icon('cpu', 14)}<b>${App.esc(s.model)}</b>`;
    App.$('#effort-btn').innerHTML = `${App.icon('gauge', 14)}<b>${label(EFFORTS, s.effort)}</b>`;
    App.$('#effort-btn').hidden = s.mode === 'modify';
    const limit = usage ? usage.num_ctx : s.num_ctx;
    const used = usage ? usage.prompt + usage.completion : 0;
    App.$('#ctx-btn').innerHTML = `${ring(used / limit)}<b>${App.fmtTokens(used)}</b> / ${App.fmtTokens(limit)}`;
    App.$('#ctx-btn').title = `Context: ${used} of ${limit} tokens used by the last request`;
    App.$('#composer-hint').textContent = s.mode === 'modify'
      ? 'Modify App: the model edits this app\'s own source. You review a diff before anything is written.'
      : s.mode === 'cowork' ? `Tools enabled in ${s.workspace}` : 'Chat only: no tools, memory still applies.';
    App.$('#workspace-chip').innerHTML = `${App.icon('folder', 14)}<span>${App.esc(s.workspace)}</span>`;
  }

  App.composer = {
    render,
    setUsage(u) { usage = u; render(); },
    setBusy(busy) {
      const b = App.$('#send-btn');
      b.innerHTML = App.icon(busy ? 'stop' : 'send', 16);
      b.title = busy ? 'Stop' : 'Send (Enter)';
      App.$('#app').classList.toggle('busy', busy);  // drives the live states in CSS (stop ring, caret)
    },
  };

  App.on('ready', () => {
    const S = () => App.state.settings;
    App.$('#mode-seg').onclick = e => {
      const b = e.target.closest('button');
      if (b) App.saveSettings({ mode: b.dataset.mode });
    };
    App.$('#perm-btn').onclick = e => App.menu(e.currentTarget, PERMS, { title: 'Permission mode', selected: S().permission, onPick: v => App.saveSettings({ permission: v }) });
    App.$('#effort-btn').onclick = e => App.menu(e.currentTarget, EFFORTS, { title: 'Effort', selected: S().effort, onPick: v => App.saveSettings({ effort: v }) });
    App.$('#model-btn').onclick = e => App.menu(e.currentTarget,
      App.state.models.map(m => ({ value: m.name, label: m.name, hint: [m.size, m.quant, m.tools ? 'tools' : 'no tool calling'].filter(Boolean).join(' · ') })),
      { title: 'Ollama models', selected: S().model, onPick: v => { usage = null; App.saveSettings({ model: v }); } });
    App.$('#ctx-btn').onclick = e => App.menu(e.currentTarget,
      App.state.info.ctx_choices.map(c => ({ value: c, label: `${App.fmtTokens(c)} tokens`, hint: c === 8192 ? 'Default' : c > 8192 ? 'More history, more memory and slower' : 'Fastest' })),
      { title: 'Context window (num_ctx)', selected: S().num_ctx, onPick: v => { usage = null; App.saveSettings({ num_ctx: v }); } });
    App.$('#workspace-chip').onclick = async () => {
      const v = await App.ask({ title: 'Workspace folder', text: 'The model can only read and write files inside this folder.', value: S().workspace, placeholder: 'C:\\path\\to\\project' });
      if (!v) return;
      try { await App.saveSettings({ workspace: v }); App.emit('files-changed'); } catch (err) { App.toast(err.message); }
    };
    App.on('settings', render);
    render();
    App.composer.setBusy(false);
  });
})();
