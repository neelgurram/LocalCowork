// UI primitives: popover menus, dialogs (ask / confirm), toasts, and the top-bar button helper.
(() => {
  const overlay = () => App.$('#overlay');
  let openMenu = null;

  function closeMenu() {
    if (openMenu) { openMenu.remove(); openMenu = null; }
  }
  document.addEventListener('mousedown', e => { if (openMenu && !openMenu.contains(e.target)) closeMenu(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeMenu(); });

  // items: [{value, label, hint}], opts: {title, selected, onPick}
  App.menu = (anchor, items, opts = {}) => {
    const wasOpen = openMenu && openMenu.anchor === anchor;
    closeMenu();
    if (wasOpen) return;
    const menu = App.el('<div class="menu"></div>');
    if (opts.title) menu.appendChild(App.el(`<div class="menu-title">${App.esc(opts.title)}</div>`));
    for (const it of items) {
      const row = App.el(`<button class="menu-item">
        <span class="tick">${it.value === opts.selected ? App.icon('check', 14) : ''}</span>
        <span class="lbl">${App.esc(it.label)}${it.hint ? `<span class="hint">${App.esc(it.hint)}</span>` : ''}</span></button>`);
      row.onclick = () => { closeMenu(); opts.onPick && opts.onPick(it.value); };
      menu.appendChild(row);
    }
    overlay().appendChild(menu);
    const r = anchor.getBoundingClientRect(), m = menu.getBoundingClientRect();
    const above = r.top > window.innerHeight / 2;
    menu.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - m.width - 8))}px`;
    menu.style.top = above ? `${Math.max(8, r.top - m.height - 6)}px` : `${r.bottom + 6}px`;
    menu.anchor = anchor;
    openMenu = menu;
  };

  // Text prompt dialog. Resolves to the entered string, or null when cancelled.
  App.ask = ({ title, text = '', value = '', placeholder = '', multiline = false, ok = 'Save' }) => new Promise(resolve => {
    const field = multiline
      ? `<textarea class="input" rows="3" placeholder="${App.esc(placeholder)}">${App.esc(value)}</textarea>`
      : `<input class="input" value="${App.esc(value)}" placeholder="${App.esc(placeholder)}">`;
    const scrim = App.el(`<div class="scrim"><form class="dialog"><h3>${App.esc(title)}</h3>${text ? `<p>${App.esc(text)}</p>` : ''}${field}
      <div class="acts"><button type="button" class="btn" data-x>Cancel</button><button class="btn primary">${App.esc(ok)}</button></div></form></div>`);
    const input = scrim.querySelector('.input');
    const done = v => { scrim.remove(); resolve(v); };
    scrim.querySelector('form').onsubmit = e => { e.preventDefault(); done(input.value.trim() || null); };
    scrim.querySelector('[data-x]').onclick = () => done(null);
    scrim.onmousedown = e => { if (e.target === scrim) done(null); };
    scrim.onkeydown = e => { if (e.key === 'Escape') done(null); };
    overlay().appendChild(scrim);
    input.focus(); input.select && input.select();
  });

  App.confirm = ({ title, text = '', ok = 'Confirm' }) => new Promise(resolve => {
    const scrim = App.el(`<div class="scrim"><div class="dialog"><h3>${App.esc(title)}</h3>${text ? `<p>${App.esc(text)}</p>` : ''}
      <div class="acts"><button class="btn" data-x>Cancel</button><button class="btn primary" data-ok>${App.esc(ok)}</button></div></div></div>`);
    const done = v => { scrim.remove(); resolve(v); };
    scrim.querySelector('[data-x]').onclick = () => done(false);
    scrim.querySelector('[data-ok]').onclick = () => done(true);
    scrim.onmousedown = e => { if (e.target === scrim) done(false); };
    overlay().appendChild(scrim);
    scrim.querySelector('[data-ok]').focus();
  });

  App.toast = (text, ms = 3200) => {
    let box = App.$('.toasts');
    if (!box) { box = App.el('<div class="toasts"></div>'); overlay().appendChild(box); }
    const t = App.el(`<div class="toast">${App.esc(text)}</div>`);
    box.appendChild(t);
    setTimeout(() => t.remove(), ms);
  };

  // Adds a button to the top bar (extension point for custom.js). Returns the button element.
  // `label` is plain text; `icon` is an optional App.icon name shown before it.
  App.addTopbarButton = ({ id, title = '', label = '', icon = '', onClick }) => {
    const text = String(label).replace(/<svg[\s\S]*?<\/svg>/g, '').trim();  // tolerate an icon pasted into the label
    const btn = App.el(`<button class="btn sm" title="${App.esc(title)}">${icon ? App.icon(icon, 14) : ''}${App.esc(text)}</button>`);
    if (id) btn.id = id;
    btn.onclick = e => onClick && onClick(e, btn);
    App.$('#topbar-extra').appendChild(btn);
    return btn;
  };
})();
