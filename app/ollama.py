# Thin async client for the local Ollama HTTP API (chat streaming, embeddings, model list).
import json

import httpx

from .config import OLLAMA_URL

_client = httpx.AsyncClient(base_url=OLLAMA_URL, timeout=httpx.Timeout(None, connect=5.0))
KEEP_ALIVE = "30m"


class OllamaError(Exception):
    pass


async def chat_stream(model: str, messages: list[dict], options: dict, tools=None, fmt=None):
    """Yield raw Ollama chat chunks. The last chunk has done=True and token counts."""
    body = {"model": model, "messages": messages, "options": options, "stream": True, "keep_alive": KEEP_ALIVE}
    if tools:
        body["tools"] = tools
    if fmt:
        body["format"] = fmt
    try:
        async with _client.stream("POST", "/api/chat", json=body) as r:
            if r.status_code != 200:
                detail = (await r.aread()).decode(errors="replace")[:400]
                raise OllamaError(f"Ollama returned {r.status_code}: {detail}")
            async for line in r.aiter_lines():
                if line.strip():
                    yield json.loads(line)
    except httpx.ConnectError:
        raise OllamaError(f"Cannot reach Ollama at {OLLAMA_URL}. Is it running?")


async def chat(model: str, messages: list[dict], options: dict, fmt=None) -> str:
    out = ""
    async for ch in chat_stream(model, messages, options, fmt=fmt):
        out += ch.get("message", {}).get("content", "")
    return out


async def embed(model: str, texts: list[str]) -> list[list[float]] | None:
    """Return embeddings, or None if the embedding model is unavailable."""
    try:
        r = await _client.post("/api/embed", json={"model": model, "input": texts, "keep_alive": KEEP_ALIVE}, timeout=60)
        if r.status_code != 200:
            return None
        return r.json().get("embeddings")
    except httpx.HTTPError:
        return None


async def models() -> list[dict] | None:
    try:
        r = await _client.get("/api/tags", timeout=5)
        r.raise_for_status()
    except httpx.HTTPError:
        return None
    out = []
    for m in r.json().get("models", []):
        caps = m.get("capabilities") or []
        if "completion" not in caps and caps:
            continue  # embedding-only models
        d = m.get("details", {})
        out.append(
            {
                "name": m["name"],
                "size": d.get("parameter_size", ""),
                "quant": d.get("quantization_level", ""),
                "tools": "tools" in caps,
                "max_ctx": d.get("context_length"),
            }
        )
    return sorted(out, key=lambda m: m["name"])
