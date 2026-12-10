// Core: the global App object with state, event bus, API helper, DOM helpers, icons and a small markdown renderer.
window.App = (() => {
  const handlers = {};
  let ready = false;

  const ICONS = {
    plus: '<path d="M12 5v14M5 12h14"/>',
    send: '<path d="M12 19V5M6 11l6-6 6 6"/>',
    stop: '<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" stroke="none"/>',
    chevron: '<path d="M6 9l6 6 6-6"/>',
    trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    edit: '<path d="M4 20h4L19 9l-4-4L4 16v4z"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    check: '<path d="M5 12l5 5 9-10"/>',
    folder: '<path d="M3 6h6l2 2h10v11H3z"/>',
    file: '<path d="M6 3h8l4 4v14H6zM14 3v4h4"/>',
    sidebar: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/>',
    refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
    undo: '<path d="M4 9h11a5 5 0 0 1 0 10H9M4 9l4-4M4 9l4 4"/>',
    back: '<path d="M15 6l-6 6 6 6"/>',
    memory: '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>',
    shield: '<path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.500-8-9V6z"/>',
    gauge: '<path d="M4 16a8 8 0 1 1 16 0M12 16l4-5"/>',
    moon: '<path d="M20 14.5A8 8 0 0 1 9.500 4a8 8 0 1 0 10.500 10.500z"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.900 4.900l2.100 2.100M17 17l2.100 2.100M4.900 19.100L7 17M17 7l2.100-2.100"/>',
    spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6.3 6.3l2.5 2.5M15.2 15.2l2.5 2.5M6.3 17.7l2.5-2.5M15.2 8.8l2.5-2.5"/>',
    chat: '<path d="M5 5h14v10H10l-5 4z"/>',
    code: '<path d="M9 8l-4 4 4 4M15 8l4 4-4 4"/>',
    cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  };

  const App = {
    state: { settings: {}, models: [], sessions: [], sessionId: null, busy: false, info: {} },

    on(ev, fn) {
      if (ev === 'ready' && ready) { fn(); return; }
      (handlers[ev] ||= []).push(fn);
    },
    emit(ev, data) {
      if (ev === 'ready') ready = true;
      (handlers[ev] || []).forEach(fn => { try { fn(data); } catch (e) { console.error(e); } });
    },

    $: (sel, root = document) => root.querySelector(sel),
    $$: (sel, root = document) => [...root.querySelectorAll(sel)],
    el(html) {
      const t = document.createElement('template');
      t.innerHTML = html.trim();
      return t.content.firstElementChild;
    },
    esc: s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])),
    icon: (name, size = 16) =>
      `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ''}</svg>`,

    async api(method, url, body) {
      const res = await fetch(url, {
        method,
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
      return data;
    },

    async saveSettings(patch) {
      App.state.settings = await App.api('PUT', '/api/settings', patch);
      App.emit('settings', App.state.settings);
    },

    timeAgo(ts) {
      const s = Date.now() / 1000 - ts;
      if (s < 60) return 'now';
      if (s < 3600) return `${Math.floor(s / 60)}m`;
      if (s < 86400) return `${Math.floor(s / 3600)}h`;
      return `${Math.floor(s / 86400)}d`;
    },
    fmtTokens: n => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n)),
    fmtSize(n) {
      if (n < 1024) return `${n} B`;
      if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
      return `${(n / 1048576).toFixed(1)} MB`;
    },

    // Minimal, safe markdown: fenced code, inline code, bold, italics, headings, lists, paragraphs.
    md(src) {
      const inline = t => App.esc(t)
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>');
      let html = '';
      String(src).split(/```/).forEach((part, i) => {
        if (i % 2) {
          html += `<pre><code>${App.esc(part.replace(/^[\w.+-]*\n/, '').replace(/\n$/, ''))}</code></pre>`;
          return;
        }
        let list = null, para = [];
        const flushPara = () => { if (para.length) { html += `<p>${para.join('<br>')}</p>`; para = []; } };
        const flushList = () => { if (list) { html += `</${list}>`; list = null; } };
        for (const line of part.split('\n')) {
          const h = line.match(/^#{1,4}\s+(.*)/), ul = line.match(/^\s*[-*]\s+(.*)/), ol = line.match(/^\s*\d+[.)]\s+(.*)/);
          if (h) { flushPara(); flushList(); html += `<h3>${inline(h[1])}</h3>`; }
          else if (ul || ol) {
            flushPara();
            const tag = ul ? 'ul' : 'ol';
            if (list !== tag) { flushList(); html += `<${tag}>`; list = tag; }
            html += `<li>${inline((ul || ol)[1])}</li>`;
          }
          else if (!line.trim()) { flushPara(); flushList(); }
          else { flushList(); para.push(inline(line)); }
        }
        flushPara(); flushList();
      });
      return html;
    },
  };
  return App;
})();
