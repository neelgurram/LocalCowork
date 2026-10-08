# FastAPI app: HTTP routes for chat, sessions, memory, workspace files, self-edit proposals, and static serving.
import asyncio
import json
import logging
import mimetypes
import traceback
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse

from . import agent, db, events, memory, ollama, selfedit, tools
from .config import CTX_CHOICES, EFFORT, EMBED_MODEL, ROOT, STATIC

class _QuietReload(logging.Filter):
    """Open event-stream connections are cancelled on every reload; that is expected, so keep it out of the log."""

    def filter(self, r: logging.LogRecord) -> bool:
        if "timeout graceful shutdown exceeded" in r.getMessage():
            return False
        return not (r.exc_info and isinstance(r.exc_info[1], asyncio.CancelledError))


logging.getLogger("uvicorn.error").addFilter(_QuietReload())
mimetypes.add_type("application/javascript", ".js")
NO_CACHE = {"Cache-Control": "no-store"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp"}


def _static_stamp() -> float:
    return max((p.stat().st_mtime for p in STATIC.rglob("*") if p.is_file()), default=0)


async def _watch_static():
    """Live reload: tell open pages to refresh whenever a frontend file changes on disk."""
    stamp = _static_stamp()
    while True:
        await asyncio.sleep(1)
        now = _static_stamp()
        if now != stamp:
            stamp = now
            events.broadcast({"type": "reload"})


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_watch_static())
    yield
    task.cancel()


app = FastAPI(title="Local Cowork", lifespan=lifespan)


def _ws() -> Path:
    p = Path(db.get_settings()["workspace"])
    p.mkdir(parents=True, exist_ok=True)
    return p


def _bad(e: Exception):
    raise HTTPException(400, str(e))


# ---- state & settings ----
@app.get("/api/state")
async def state():
    models = await ollama.models()
    _, embedder = await memory.embed(["ping"], "query")
    return {
        "settings": db.get_settings(), "models": models or [], "ollama_ok": models is not None, "embedder": embedder,
        "embed_model": EMBED_MODEL, "boot_id": events.BOOT_ID, "ctx_choices": CTX_CHOICES, "efforts": EFFORT, "app_root": str(ROOT),
    }


@app.put("/api/settings")
async def put_settings(patch: dict = Body(...)):
    if "num_ctx" in patch and patch["num_ctx"] not in CTX_CHOICES:
        raise HTTPException(400, "Unsupported context size.")
    if "effort" in patch and patch["effort"] not in EFFORT:
        raise HTTPException(400, "Unknown effort level.")
    if "permission" in patch and patch["permission"] not in ("ask", "accept_edits", "auto"):
        raise HTTPException(400, "Unknown permission mode.")
    if "mode" in patch and patch["mode"] not in ("cowork", "chat", "modify"):
        raise HTTPException(400, "Unknown mode.")
    if "workspace" in patch:
        p = Path(str(patch["workspace"]).strip().strip('"')).expanduser()
        if not p.is_absolute():
            raise HTTPException(400, "Workspace must be an absolute folder path.")
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise HTTPException(400, f"Cannot use that folder: {e}")
        patch["workspace"] = str(p.resolve())
    return db.set_settings(patch)


@app.get("/api/events")
async def sse():
    return StreamingResponse(events.stream(), media_type="text/event-stream", headers=NO_CACHE)


# ---- sessions ----
@app.get("/api/sessions")
async def sessions():
    return db.list_sessions()


@app.post("/api/sessions")
async def new_session():
    return db.create_session()


@app.patch("/api/sessions/{sid}")
async def patch_session(sid: str, body: dict = Body(...)):
    db.rename_session(sid, str(body.get("title", "")).strip()[:80] or "Untitled")
    return db.get_session(sid)


@app.delete("/api/sessions/{sid}")
async def del_session(sid: str):
    db.delete_session(sid)
    return {"ok": True}


@app.get("/api/sessions/{sid}/messages")
async def session_messages(sid: str):
    return db.get_messages(sid)


# ---- chat ----
@app.post("/api/chat")
async def chat(body: dict = Body(...)):
    sid, text = body.get("session_id"), str(body.get("text", "")).strip()
    sess = db.get_session(sid) if sid else None
    if not sess or not text:
        raise HTTPException(400, "session_id and text are required.")
    if sess["title"] == "New session":
        db.rename_session(sid, text.split("\n")[0][:52])
    s = db.get_settings()
    gen = selfedit.propose(sid, text, s) if s["mode"] == "modify" else agent.run(sid, text, s)

    async def out():
        try:
            async for ev in gen:
                yield json.dumps(ev) + "\n"
        except ollama.OllamaError as e:
            yield json.dumps({"type": "error", "text": str(e)}) + "\n"
        except Exception as e:
            traceback.print_exc()
            yield json.dumps({"type": "error", "text": f"{type(e).__name__}: {e}"}) + "\n"
        yield json.dumps({"type": "done"}) + "\n"

    return StreamingResponse(out(), media_type="application/x-ndjson", headers=NO_CACHE)


@app.post("/api/approve")
async def approve(body: dict = Body(...)):
    return {"ok": agent.resolve_approval(str(body.get("id")), bool(body.get("allow")))}


# ---- memory ----
@app.get("/api/memories")
async def memories(q: str = ""):
    items = await memory.search(q) if q.strip() else memory.list_all()
    return {"items": items, "log": memory.log(), "total": len(memory.list_all())}


@app.post("/api/memories")
async def add_memory(body: dict = Body(...)):
    row = await memory.add(str(body.get("text", "")), str(body.get("kind", "fact")))
    if not row:
        raise HTTPException(400, "Empty, or already remembered.")
    return row


@app.delete("/api/memories/{mid}")
async def del_memory(mid: int):
    memory.delete(mid)
    return {"ok": True}


# ---- workspace files ----
@app.get("/api/files")
async def files(path: str = "."):
    ws = _ws()
    try:
        p = tools.resolve(ws, path)
    except tools.ToolError as e:
        _bad(e)
    if not p.is_dir():
        raise HTTPException(404, "Not a directory.")
    entries = sorted(p.iterdir(), key=lambda e: (e.is_file(), e.name.lower()))
    return {
        "path": p.relative_to(ws.resolve()).as_posix(), "root": str(ws),
        "entries": [{"name": e.name, "dir": e.is_dir(), "size": e.stat().st_size if e.is_file() else 0} for e in entries[:500]],
    }


@app.get("/api/file")
async def get_file(path: str):
    ws = _ws()
    try:
        p = tools.resolve(ws, path)
    except tools.ToolError as e:
        _bad(e)
    if not p.is_file():
        raise HTTPException(404, "File not found.")
    try:
        if p.suffix.lower() in IMAGE_EXT - {".svg"}:
            return {"path": path, "kind": "image", "size": p.stat().st_size}
        if p.stat().st_size > 800_000:
            return {"path": path, "kind": "binary", "size": p.stat().st_size}
        return {"path": path, "kind": "text", "size": p.stat().st_size, "content": tools.read_text(p)}
    except tools.ToolError:
        return {"path": path, "kind": "binary", "size": p.stat().st_size}


@app.put("/api/file")
async def put_file(body: dict = Body(...)):
    try:
        return {"ok": True, "result": tools.write_file(_ws(), str(body["path"]), str(body["content"]))}
    except tools.ToolError as e:
        _bad(e)


@app.get("/ws/{path:path}")
async def workspace_file(path: str):
    """Raw workspace files, used by the preview iframe and image viewer."""
    try:
        p = tools.resolve(_ws(), path)
    except tools.ToolError as e:
        _bad(e)
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers=NO_CACHE)


# ---- self-edit proposals ----
@app.get("/api/proposals/{pid}")
async def get_proposal(pid: str):
    p = db.get_proposal(pid)
    if not p:
        raise HTTPException(404)
    return selfedit.public(p)


@app.post("/api/proposals/{pid}/{action}")
async def act_proposal(pid: str, action: str):
    try:
        if action == "apply":
            return selfedit.apply(pid)
        if action == "discard":
            return selfedit.discard(pid)
    except selfedit.EditError as e:
        _bad(e)
    raise HTTPException(404)


@app.get("/api/app/backups")
async def app_backups():
    return selfedit.backups()


@app.post("/api/app/undo")
async def app_undo():
    try:
        return selfedit.undo()
    except selfedit.EditError as e:
        _bad(e)


def _static_file(path: str) -> Path:
    p = (STATIC / (path or "index.html")).resolve()
    if STATIC.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404)
    return p


@app.get("/preview/{pid}/{path:path}")
async def preview(pid: str, path: str = ""):
    """Serve the app with a pending proposal overlaid, so a change can be tried before it is written."""
    prop = db.get_proposal(pid)
    if not prop:
        raise HTTPException(404)
    rel = "static/" + (path or "index.html")
    for f in prop["files"]:
        if f["path"] == rel:
            return Response(f["new"], media_type=mimetypes.guess_type(rel)[0] or "text/plain", headers=NO_CACHE)
    return FileResponse(_static_file(path), headers=NO_CACHE)


@app.get("/{path:path}")
async def static(path: str = ""):
    return FileResponse(_static_file(path), headers=NO_CACHE)
