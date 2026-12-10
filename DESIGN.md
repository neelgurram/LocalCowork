# Local Cowork design system

Dark, minimal, quiet chrome around one object: the composer. Everything else steps back.

## Rules

1. **One hero surface.** The composer (`#composer .composer-box`) is the only raised, shadowed, tactile
   object on the page. The sidebar and the right panel share one flat `--panel` surface, hairline
   borders and tertiary text, so they read as supporting tools.
2. **Value hierarchy, three tones.** `--text` (primary), `--muted` (secondary), `--faint` (tertiary).
   Headings are weight 500 to 600 with tight tracking (`--track-tight`). Nothing else is bold.
3. **One accent, spent once.** `--accent` (ember) is used only by the send button and by live state:
   the running-tool dot, the spinner, the streaming caret. Active tabs, the active mode, focus rings,
   ticks, folder icons, diff hunks and badges are all neutral. Buttons that confirm something inside
   the flow (Allow, Apply, Review diff, Save) are the neutral inverted `.btn.primary`, not accent.
4. **Tactile primary.** `.send` has two radial gradients, a 1 px inner highlight, a soft coloured glow,
   and sinks 1 px when pressed. Secondary buttons are flat ghost buttons.
5. **Glass only for floating things.** `.menu`, `.dialog`, `.toast` use `--glass` + `--glass-blur`.
   Pages and panels are solid.
6. **Live, not decorative.** Motion only shows real state: the stop button's sweeping ring and the
   streaming caret (driven by `#app.busy`, set in `App.composer.setBusy`), the shimmering status
   line, the pulsing dot on a running tool or a pending approval. `prefers-reduced-motion` turns all
   of it off.
7. **Keyboard-first.** Shortcuts render as `<kbd>` keycaps under the composer (Enter, Shift Enter).
8. **Inline chips.** Tool calls are compact chips (state dot, verb, mono argument) that expand on click.
   Memory recall, errors, status badges and the permission prompt are chips too. A pending approval
   is the one chip that grows into a card, because it needs a decision.
9. **Soft geometry.** Radii: `--r-control` 10 (buttons, inputs), `--r-panel` 16 (cards, approval,
   proposal), `--r-card` 22 (composer). Hairline borders, wide low-opacity shadows, 8 px grid.
10. **No emoji icons.** Icons are inline SVG from `App.icon()` (core.js) or CSS masks.

## Tokens (static/css/base.css)

| Token | Dark | Use |
| --- | --- | --- |
| `--bg` | `#0b0c0e` | chat column, code viewer |
| `--panel` | `#0e0f12` | sidebar, right panel |
| `--raised` / `--raised-2` | `#16171b` / `#1d1e23` | composer, bubbles, cards, active mode thumb |
| `--hover` | white 4.5% | hover and active tab fill |
| `--line` / `--line-strong` | white 7% / 12% | hairlines, focus |
| `--text` / `--muted` / `--faint` | `#ededef` / `#9a9ba3` / `#686972` | the three text tones |
| `--accent`, `--accent-hi`, `--accent-lo` | `#ff7a3d`, `#ffb07a`, `#e0501c` | send button and live state only |
| `--invert` / `--invert-ink` | `#ececee` / `#0b0c0e` | in-flow confirm buttons |
| `--ok` / `--warn` / `--err` | muted green / amber / coral | state dots, diff, errors |
| `--well` | black 30% | recessed mode switch |
| `--glass`, `--glass-blur` | 72% fill, blur 20 px | menus, dialogs, toasts |
| `--shadow`, `--shadow-hero` | | floating things / the composer |

Every colour is a variable on `:root`; `[data-theme="light"]` overrides the same names, so a theme
toggle added through Modify App keeps working.

## Files

- `css/base.css`: tokens, layout grid, sidebar, shared controls, glass overlays.
- `css/composer.css`: the hero (input, mode switch, pills, context ring, send, keycaps).
- `css/chat.css`: top bar, empty state, turns, tool chips, approval prompt, proposals.
- `css/panel.css`: files, viewer, preview frame, Changes diff.

Keep each file small: Modify App feeds a whole file to a 7B model.
