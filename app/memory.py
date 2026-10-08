# Persistent vector memory: extracts durable facts from user messages, stores embeddings in SQLite, recalls by similarity.
import hashlib
import json
import re
import time

import numpy as np

from . import db, events, ollama
from .config import EMBED_MODEL

HASH_DIM = 512
# (dedupe threshold, recall floor) per embedder; hashed vectors are much sparser than neural ones.
# nomic-embed-text scores are tightly bunched (unrelated ~0.40, related ~0.50+), hence the low floor.
THRESHOLDS = {"ollama": (0.90, 0.43), "hash": (0.80, 0.12)}
_embed_down_until = 0.0
# Extracted "memories" that are really just the current request or a non-fact; dropped before saving.
NOISE = re.compile(r"not specified|unknown|unclear|not mentioned|^user (wants|asked|requested|needs|would like) (a|an|the|to|me|you|it|this|that)\b", re.I)

EXTRACT_PROMPT = """You extract long-term memories about the USER from one message they wrote.
Save only durable information: preferences, personal facts (name, role, location), tools and tech stack they use, ongoing projects, standing instructions for how the assistant should behave.
Do NOT save: questions, greetings, file contents, anything about the assistant, or anything you are unsure about.
Do NOT save what the user wants done right now. A task or request ("write...", "fix...", "create...", "run...", "add...") is NOT a memory.
Most messages contain nothing worth remembering; an empty list is the usual answer.
Write each memory as one short standalone sentence starting with "User".
Reply with JSON only: {"memories": [{"text": "...", "kind": "preference|fact|project|instruction"}]}
If nothing is worth remembering reply {"memories": []}.

Examples:
Message: "hey can you list the files in src"
{"memories": []}
Message: "write a script in my favourite language that prints prime numbers, save it and run it"
{"memories": []}
Message: "add a dark mode toggle to the top bar"
{"memories": []}
Message: "I'm Dana, I mostly write Rust and I hate long explanations, keep answers short"
{"memories": [{"text": "User's name is Dana.", "kind": "fact"}, {"text": "User mostly writes Rust.", "kind": "fact"}, {"text": "User wants short answers without long explanations.", "kind": "instruction"}]}
Message: "fix the bug in parser.py, we're shipping the invoice exporter on Friday"
{"memories": [{"text": "User is working on an invoice exporter project.", "kind": "project"}]}"""


def _hash_embed(text: str) -> np.ndarray:
    """Dependency-free fallback embedding: hashed words + character trigrams."""
    v = np.zeros(HASH_DIM, dtype=np.float32)
    words = re.findall(r"[a-z0-9]+", text.lower())
    grams = words + [w[i : i + 3] for w in words for i in range(max(len(w) - 2, 0))]
    for g in grams:
        h = int(hashlib.md5(g.encode()).hexdigest()[:8], 16)
        v[h % HASH_DIM] += 1.0
    n = np.linalg.norm(v)
    return v / n if n else v


async def embed(texts: list[str], role: str) -> tuple[np.ndarray, str]:
    """Embed texts. role is 'query' or 'document' (nomic models want a task prefix)."""
    global _embed_down_until
    if time.time() >= _embed_down_until:
        vecs = await ollama.embed(EMBED_MODEL, [f"search_{role}: {t}" for t in texts])
        if vecs:
            arr = np.asarray(vecs, dtype=np.float32)
            arr /= np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9
            return arr, f"ollama:{EMBED_MODEL}"
        _embed_down_until = time.time() + 60
    return np.stack([_hash_embed(t) for t in texts]), "hash"


def _thresholds(embedder: str) -> tuple[float, float]:
    return THRESHOLDS["ollama" if embedder.startswith("ollama") else "hash"]


async def _rows(embedder: str, where: str = "", args=()) -> list[dict]:
    """Load memories, re-embedding any that were stored with a different embedder."""
    rows = db.q(f"SELECT * FROM memories {where} ORDER BY id", args)
    stale = [r for r in rows if r["embedder"] != embedder]
    if stale:
        vecs, name = await embed([r["text"] for r in stale], "document")
        for r, v in zip(stale, vecs):
            r["vec"], r["embedder"] = v.tobytes(), name
            db.x("UPDATE memories SET vec=?, embedder=? WHERE id=?", (r["vec"], name, r["id"]))
    for r in rows:
        r["v"] = np.frombuffer(r.pop("vec"), dtype=np.float32)
    return rows


def _log(action: str, text: str, session_id: str | None) -> None:
    db.x("INSERT INTO memory_log(action, text, session_id, created) VALUES(?,?,?,?)", (action, text, session_id, time.time()))
    events.broadcast({"type": "memory", "action": action, "text": text})


async def add(text: str, kind: str = "fact", session_id: str | None = None) -> dict | None:
    """Store a memory unless a near-duplicate already exists. Returns the row or None."""
    text = " ".join(text.split())
    if len(text) < 4:
        return None
    vecs, embedder = await embed([text], "document")
    v = vecs[0]
    dedupe, _ = _thresholds(embedder)
    scope = "WHERE kind='episode'" if kind == "episode" else "WHERE kind!='episode'"
    for r in await _rows(embedder, scope):
        if float(r["v"] @ v) >= dedupe:
            return None
    now = time.time()
    mid = db.x(
        "INSERT INTO memories(text, kind, embedder, vec, session_id, created) VALUES(?,?,?,?,?,?)",
        (text, kind, embedder, v.tobytes(), session_id, now),
    )
    if kind != "episode":
        _log("saved", text, session_id)
    return {"id": mid, "text": text, "kind": kind, "created": now}


async def recall(query: str, session_id: str | None = None, k: int = 6) -> dict:
    """Return {'facts': [...], 'episodes': [...]} relevant to the query."""
    if not db.q("SELECT 1 FROM memories LIMIT 1"):
        return {"facts": [], "episodes": []}
    qv, embedder = await embed([query], "query")
    _, floor = _thresholds(embedder)
    rows = await _rows(embedder)
    for r in rows:
        r["score"] = float(r["v"] @ qv[0])
    facts = [r for r in rows if r["kind"] != "episode"]
    ranked = sorted(facts, key=lambda r: -r["score"])
    # With a small store just carry everything. Otherwise: standing instructions always apply,
    # plus the top-k most similar memories above the floor.
    if len(facts) <= 10:
        picked = ranked
    else:
        always = [r for r in ranked if r["kind"] == "instruction"][:6]
        picked = always + [r for r in ranked if r not in always and r["score"] >= floor][:k]
    episodes = sorted(
        (r for r in rows if r["kind"] == "episode" and r["session_id"] != session_id and r["score"] >= floor + 0.15),
        key=lambda r: -r["score"],
    )[:2]
    for r in picked + episodes:
        db.x("UPDATE memories SET hits=hits+1 WHERE id=?", (r["id"],))
    if picked or episodes:
        _log("recalled", f"{len(picked)} memories, {len(episodes)} past conversations for: {query[:80]}", session_id)
    clean = lambda r: {"id": r["id"], "text": r["text"], "kind": r["kind"], "score": round(r["score"], 3)}
    return {"facts": [clean(r) for r in picked], "episodes": [clean(r) for r in episodes]}


async def search(query: str, limit: int = 30) -> list[dict]:
    qv, embedder = await embed([query], "query")
    rows = [r for r in await _rows(embedder) if r["kind"] != "episode"]
    for r in rows:
        r["score"] = float(r["v"] @ qv[0]) + (0.5 if query.lower() in r["text"].lower() else 0)
    rows.sort(key=lambda r: -r["score"])
    return [{k: r[k] for k in ("id", "text", "kind", "created", "hits")} for r in rows[:limit]]


def list_all() -> list[dict]:
    return db.q("SELECT id, text, kind, created, hits FROM memories WHERE kind!='episode' ORDER BY id DESC")


def log(limit: int = 40) -> list[dict]:
    return db.q("SELECT action, text, created FROM memory_log ORDER BY id DESC LIMIT ?", (limit,))


def delete(mid: int) -> None:
    db.x("DELETE FROM memories WHERE id=?", (mid,))
    events.broadcast({"type": "memory", "action": "deleted", "text": ""})


async def extract(user_text: str, model: str, num_ctx: int, session_id: str) -> list[dict]:
    """Ask the model for durable facts in a user message and store the new ones."""
    if len(user_text.strip()) < 6:
        return []
    msgs = [{"role": "system", "content": EXTRACT_PROMPT}, {"role": "user", "content": f'Message: "{user_text[:2000]}"'}]
    # Same num_ctx as chat so Ollama does not reload the model between requests.
    raw = await ollama.chat(model, msgs, {"num_ctx": num_ctx, "temperature": 0, "num_predict": 300}, fmt="json")
    try:
        items = json.loads(raw).get("memories", [])
    except (json.JSONDecodeError, AttributeError):
        return []
    saved = []
    for it in items[:5] if isinstance(items, list) else []:
        if isinstance(it, dict) and isinstance(it.get("text"), str) and not NOISE.search(it["text"]):
            kind = it.get("kind") if it.get("kind") in ("preference", "fact", "project", "instruction") else "fact"
            row = await add(it["text"], kind, session_id)
            if row:
                saved.append(row)
    return saved


async def after_turn(user_text: str, assistant_text: str, model: str, num_ctx: int, session_id: str) -> None:
    """Background learning step run after every exchange."""
    try:
        await extract(user_text, model, num_ctx, session_id)
        if assistant_text.strip():
            await add(f"User asked: {user_text[:300]} | Assistant answered: {assistant_text[:400]}", "episode", session_id)
    except Exception as e:  # never let background learning break the app
        print(f"[memory] after_turn failed: {e!r}")
