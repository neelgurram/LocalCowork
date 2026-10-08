# "Modify App" mode: the model reads this app's own source, proposes edits as a diff, and applies them with backups.
import ast
import difflib
import json
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from . import db, events, ollama
from .config import BACKUPS, CTX_CHOICES, ROOT

EDIT_DIRS = ("static", "app")
EDIT_EXT = {".html", ".css", ".js", ".py"}
FULL_REWRITE_MAX = 3500  # files up to this many chars are rewritten whole; larger ones get search/replace edits
MAX_FILES = 3

CHEATSHEET = """Facts about this app:
- Backend: FastAPI in app/ (main.py = HTTP routes, agent.py = chat loop, tools.py = workspace tools, memory.py = vector memory).
- Frontend: plain HTML/CSS/JS in static/, no framework, no build step. Scripts are classic <script> tags sharing one global `App`.
- App.state.settings, App.api(method, url, body) -> Promise<json>, App.on(event, fn), App.emit(event, data),
  App.el(htmlString) -> Element, App.$(selector) -> Element, App.esc(text), App.toast(text), App.icon(name).
- App.addTopbarButton({id, title, label, icon, onClick}) adds a button to the top bar and returns the button element.
  label is plain text. icon is optional, one of: plus, edit, trash, check, x, folder, file, refresh, undo, memory, moon, sun.
- Events: 'ready' (app booted), 'session' (session changed), 'settings' (settings changed), 'files-changed'.
- static/custom.js and static/custom.css load last. They are the right place for new, additive UI features.
  Code in custom.js must be wrapped in App.on('ready', () => { ... }).
- Theming: every colour is a CSS variable on :root in static/css/base.css. A light theme already exists:
  document.documentElement.dataset.theme = 'light' (or 'dark'). Persist choices with localStorage.
- Layout ids: #sidebar (left), #main (chat column), #topbar, #messages, #composer, #panel (right)."""

PLAN_PROMPT = """You maintain a small web app called "Local Cowork". The user wants to change the app itself.
Decide which source files have to change. Choose as few files as possible (at most 3).
- To change something that already exists (a text, a label, a colour, a layout, a behaviour), edit the file where it is defined. The search hits below show where.
- For a brand-new, additive UI feature, use static/custom.js (and static/custom.css for its styles).
- You may name a new file under static/ if one is needed.

{cheatsheet}

Source files:
{manifest}

Source lines that mention words from the request:
{hints}

Reply with JSON only:
{{"plan": "one or two sentences describing the change", "files": [{{"path": "<a path from the source file list>", "change": "exactly what to do in this file"}}]}}"""

EDIT_PROMPT = """You are editing one source file of the web app "Local Cowork". Make the smallest change that fulfils the request and keep all existing behaviour working. Write complete, working code with no placeholders.

{cheatsheet}"""

FULL_FORMAT = "Reply with ONLY the complete new content of the file inside one ``` code block. No explanations."
BLOCK_FORMAT = """Reply with ONLY one or more edit blocks in exactly this format:
<<<<<<< SEARCH
(a few exact lines copied from the current file)
=======
(the lines that replace them)
>>>>>>> REPLACE
To insert new code, SEARCH for one nearby existing line and repeat that line in the replacement together with the new code.
Keep every SEARCH short (1-5 lines) and copy it exactly. No explanations."""


class EditError(Exception):
    pass


def _safe_rel(path: str) -> str | None:
    rel = path.replace("\\", "/").lstrip("./")
    p = (ROOT / rel).resolve()
    ok = any((ROOT / d).resolve() in p.parents for d in EDIT_DIRS) and p.suffix in EDIT_EXT
    return rel if ok else None


def _read(rel: str) -> str:
    p = ROOT / rel
    return p.read_text(encoding="utf-8").replace("\r\n", "\n") if p.is_file() else ""


def manifest() -> list[dict]:
    out = []
    for d in EDIT_DIRS:
        for p in sorted((ROOT / d).rglob("*")):
            if p.is_file() and p.suffix in EDIT_EXT and "__pycache__" not in p.parts:
                first = _read(p.relative_to(ROOT).as_posix()).split("\n", 1)[0]
                desc = re.sub(r"^\s*(#|//|/\*|<!--)\s*|\s*(\*/|-->)\s*$", "", first) if re.match(r"\s*(#|//|/\*|<!--)", first) else ""
                out.append({"path": p.relative_to(ROOT).as_posix(), "size": p.stat().st_size, "desc": desc})
    return out


STOP = set("that this with from into have will when then them they your make change add adds added create remove should would could please there what where which button text page app the and for".split())


def grep_hints(request: str, limit: int = 14) -> str:
    """Find source lines mentioning words from the request, so the model sees where things live instead of guessing."""
    unquoted = re.sub(r"'[^']*'|\"[^\"]*\"", " ", request)  # quoted text is usually the new value, not something to find
    words = {w for w in re.findall(r"[a-z][a-z0-9_-]{3,}", unquoted.lower()) if w not in STOP}
    stems = {w[:-1] if w.endswith("s") else w for w in words}
    if not stems:
        return "(none)"
    hits = []
    for f in manifest():
        if f["path"].startswith("static/custom."):
            continue
        for i, line in enumerate(_read(f["path"]).split("\n"), 1):
            low = line.lower()
            n = sum(1 for s in stems if s in low)
            if n and len(line.strip()) > 3:
                hits.append((n, f["path"], i, line.strip()[:130]))
    hits.sort(key=lambda h: -h[0])
    return "\n".join(f"{p}:{i}: {t}" for _, p, i, t in hits[:limit]) or "(none)"


def apply_block(text: str, search: str, replace: str) -> str:
    if not search.strip():
        return text.rstrip("\n") + "\n\n" + replace.strip("\n") + "\n"
    if search in text:
        return text.replace(search, replace, 1)
    # Whitespace-tolerant match, line by line.
    indent = lambda s: s[: len(s) - len(s.lstrip())]
    tl = text.split("\n")
    raw = search.strip("\n").split("\n")
    sl = [ln.strip() for ln in raw]
    for i in range(len(tl) - len(sl) + 1):
        if [ln.strip() for ln in tl[i : i + len(sl)]] == sl:
            # Models often drop leading indentation; put back whatever the file had and the SEARCH lacked.
            have, want = indent(raw[0]), indent(tl[i])
            pad = want[len(have) :] if want.startswith(have) else ""
            rep = [pad + ln if ln.strip() else ln for ln in replace.strip("\n").split("\n")]
            return "\n".join(tl[:i] + rep + tl[i + len(sl) :])
    raise EditError(f"SEARCH text was not found in the file: {search.strip()[:100]!r}")


BLOCK_RX = re.compile(r"<{5,} *SEARCH *\n(.*?)\n?={5,} *\n(.*?)\n?>{5,} *REPLACE", re.S)


def apply_reply(old: str, reply: str, full: bool) -> str:
    blocks = BLOCK_RX.findall(reply)
    if blocks:
        new = old
        for search, replace in blocks:
            new = apply_block(new, search, replace)
        return new
    if not full:
        raise EditError("No SEARCH/REPLACE blocks found in the reply.")
    m = re.search(r"```[\w.+-]*\n(.*?)```", reply, re.S)
    new = (m.group(1) if m else reply).strip("\n") + "\n"
    if len(old) > 400 and len(new) < len(old) * 0.4:
        raise EditError("The rewritten file is much shorter than the original; existing code was dropped.")
    return new


def validate(rel: str, content: str) -> None:
    """Syntax-check a proposed file so a broken edit never reaches disk."""
    if rel.endswith(".py"):
        try:
            ast.parse(content)
        except SyntaxError as e:
            raise EditError(f"Python syntax error on line {e.lineno}: {e.msg}")
    elif rel.endswith(".js") and shutil.which("node"):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
            f.write(content)
        try:
            r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True, timeout=20)
            if r.returncode != 0:
                lines = [ln for ln in r.stderr.splitlines() if ln.strip()]
                raise EditError("JavaScript syntax error: " + " ".join(lines[1:5])[:300])
        finally:
            Path(f.name).unlink(missing_ok=True)


def _diff(rel: str, old: str, new: str) -> tuple[str, int, int]:
    lines = list(difflib.unified_diff(old.split("\n"), new.split("\n"), f"a/{rel}", f"b/{rel}", lineterm="", n=3))
    added = sum(1 for ln in lines[2:] if ln.startswith("+"))
    removed = sum(1 for ln in lines[2:] if ln.startswith("-"))
    return "\n".join(lines), added, removed


def _ctx_for(prompt_chars: int, user_ctx: int) -> int:
    need = int(prompt_chars / 3.0) + 2600
    return max(user_ctx, next((c for c in CTX_CHOICES if c >= need), CTX_CHOICES[-1]))


def public(p: dict) -> dict:
    """Proposal without the full file bodies (the browser only needs the diffs)."""
    return {**p, "files": [{k: v for k, v in f.items() if k not in ("old", "new")} for f in p["files"]]}


async def propose(session_id: str, request: str, s: dict):
    """Async generator of UI events: plan -> per-file edits -> proposal with diff."""
    db.add_message(session_id, {"role": "user", "content": request, "meta": {"mode": "modify"}})
    files = manifest()
    yield {"type": "status", "text": f"Reading app source ({len(files)} files)"}
    listing = "\n".join(f"- {f['path']} ({f['size']} bytes): {f['desc']}" for f in files)
    hints = grep_hints(request)
    plan_sys = PLAN_PROMPT.format(cheatsheet=CHEATSHEET, manifest=listing, hints=hints)
    ctx = _ctx_for(len(plan_sys) + len(request), s["num_ctx"])
    raw = await ollama.chat(
        s["model"], [{"role": "system", "content": plan_sys}, {"role": "user", "content": f"Change request: {request}"}],
        {"num_ctx": ctx, "temperature": 0.1, "num_predict": 500}, fmt="json",
    )
    try:
        plan = json.loads(raw)
    except json.JSONDecodeError:
        plan = {}
    targets = []
    for f in plan.get("files", []) if isinstance(plan.get("files"), list) else []:
        rel = _safe_rel(str(f.get("path", ""))) if isinstance(f, dict) else None
        if rel and rel not in [t["path"] for t in targets]:
            targets.append({"path": rel, "change": str(f.get("change", request))})
    if not targets:
        targets = [{"path": "static/custom.js", "change": request}]
    targets = targets[:MAX_FILES]
    plan_text = str(plan.get("plan") or request)
    yield {"type": "delta", "text": f"**Plan:** {plan_text}\n\n"}

    done, failures = [], []
    for t in targets:
        rel, old = t["path"], _read(t["path"])
        full = len(old) <= FULL_REWRITE_MAX
        cid = uuid.uuid4().hex[:10]
        yield {"type": "tool_call", "id": cid, "name": "edit_source", "args": {"path": rel, "change": t["change"]}}
        lang = Path(rel).suffix.lstrip(".")
        user = (
            f"Change request: {request}\nOverall plan: {plan_text}\n"
            + (f"Already edited in this change: {', '.join(d['path'] for d in done)}\n" if done else "")
            + f"Your job for this file ({rel}): {t['change']}\n"
            + f"Related lines elsewhere in the app (use real ids and class names from here, do not invent selectors):\n{hints}\n\n"
            + (f"Current content of {rel}:\n```{lang}\n{old}```\n\n" if old else f"{rel} does not exist yet; create it.\n\n")
            + (FULL_FORMAT if full else BLOCK_FORMAT)
        )
        msgs = [{"role": "system", "content": EDIT_PROMPT.format(cheatsheet=CHEATSHEET)}, {"role": "user", "content": user}]
        ctx = _ctx_for(len(msgs[0]["content"]) + len(user), s["num_ctx"])
        if ctx > s["num_ctx"]:
            yield {"type": "notice", "text": f"{rel} needs more room than {s['num_ctx']} tokens; using a {ctx}-token context for this edit."}
        new, err = None, ""
        for attempt in range(2):
            reply = ""
            async for ch in ollama.chat_stream(s["model"], msgs, {"num_ctx": ctx, "temperature": 0.15, "num_predict": 3000}):
                reply += ch.get("message", {}).get("content", "")
                yield {"type": "status", "text": f"Writing {rel} ({len(reply)} chars)"}
                if ch.get("done"):
                    yield {"type": "usage", "prompt": ch.get("prompt_eval_count", 0), "completion": ch.get("eval_count", 0), "num_ctx": ctx}
            try:
                new = apply_reply(old, reply, full)
                validate(rel, new)
                break
            except EditError as e:
                new, err = None, str(e)
                msgs += [{"role": "assistant", "content": reply}, {"role": "user", "content": f"That did not work: {err}\nTry again. " + (FULL_FORMAT if full else BLOCK_FORMAT)}]
        if new is None or new == old:
            reason = err or "The model made no change to this file."
            failures.append(f"{rel}: {reason}")
            yield {"type": "tool_result", "id": cid, "name": "edit_source", "ok": False, "result": reason}
            continue
        diff, added, removed = _diff(rel, old, new)
        done.append({"path": rel, "old": old, "new": new, "diff": diff, "added": added, "removed": removed, "is_new": not old})
        yield {"type": "tool_result", "id": cid, "name": "edit_source", "ok": True, "result": f"+{added} -{removed} lines\n\n{diff}"}

    if not done:
        text = "I could not produce a valid change.\n" + "\n".join(f"- {f}" for f in failures) + "\nTry rephrasing the request or making it smaller."
        yield {"type": "delta", "text": text}
        db.add_message(session_id, {"role": "assistant", "content": f"**Plan:** {plan_text}\n\n{text}"})
        return
    prop = {"id": uuid.uuid4().hex[:10], "request": request, "plan": plan_text, "files": done, "status": "pending", "session_id": session_id, "created": time.time()}
    db.save_proposal(prop)
    summary = f"Proposed a change to {len(done)} file{'s' if len(done) != 1 else ''}. Review the diff in the Changes tab, then apply or discard it."
    if failures:
        summary += "\n\nSkipped:\n" + "\n".join(f"- {f}" for f in failures)
    yield {"type": "delta", "text": summary}
    yield {"type": "proposal", "proposal": public(prop)}
    db.add_message(session_id, {"role": "assistant", "content": f"**Plan:** {plan_text}\n\n{summary}", "meta": {"proposal": prop["id"]}})


def apply(pid: str) -> dict:
    prop = db.get_proposal(pid)
    if not prop or prop["status"] != "pending":
        raise EditError("This proposal is no longer pending.")
    for f in prop["files"]:
        if _read(f["path"]) != f["old"]:
            raise EditError(f"{f['path']} changed on disk since this proposal was made. Ask for the change again.")
    bdir = BACKUPS / f"{time.strftime('%Y%m%d-%H%M%S')}_{pid}"
    for f in prop["files"]:
        target = ROOT / f["path"]
        if target.is_file():
            (bdir / f["path"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, bdir / f["path"])
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / "manifest.json").write_text(json.dumps({"id": pid, "request": prop["request"], "files": [{"path": f["path"], "is_new": f["is_new"]} for f in prop["files"]], "undone": False}))
    for f in prop["files"]:
        target = ROOT / f["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f["new"], encoding="utf-8", newline="\n")
    prop["status"] = "applied"
    db.save_proposal(prop)
    events.broadcast({"type": "reload"})
    return public(prop)


def discard(pid: str) -> dict:
    prop = db.get_proposal(pid)
    if not prop:
        raise EditError("Proposal not found.")
    if prop["status"] == "pending":
        prop["status"] = "discarded"
        db.save_proposal(prop)
    return public(prop)


def backups() -> list[dict]:
    out = []
    for d in sorted(BACKUPS.iterdir(), reverse=True):
        mf = d / "manifest.json"
        if mf.is_file():
            out.append({"dir": d.name, **json.loads(mf.read_text())})
    return out


def undo() -> dict:
    """Restore the most recent applied change that has not been undone yet."""
    for b in backups():
        if b["undone"]:
            continue
        bdir = BACKUPS / b["dir"]
        for f in b["files"]:
            target = ROOT / f["path"]
            if f["is_new"]:
                target.unlink(missing_ok=True)
            else:
                shutil.copy2(bdir / f["path"], target)
        (bdir / "manifest.json").write_text(json.dumps({k: v for k, v in {**b, "undone": True}.items() if k != "dir"}))
        prop = db.get_proposal(b["id"])
        if prop:
            prop["status"] = "undone"
            db.save_proposal(prop)
        events.broadcast({"type": "reload"})
        return b
    raise EditError("Nothing to undo.")
