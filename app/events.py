# Server-sent event hub: pushes memory updates and live-reload signals to every open page.
import asyncio
import json
import uuid

BOOT_ID = uuid.uuid4().hex[:8]  # changes on every server (re)start; pages reload when it changes
_subs: set[asyncio.Queue] = set()


def _sse(ev: dict) -> str:
    return f"data: {json.dumps(ev)}\n\n"


def broadcast(ev: dict) -> None:
    for q in list(_subs):
        try:
            q.put_nowait(ev)
        except asyncio.QueueFull:
            pass


async def stream():
    q: asyncio.Queue = asyncio.Queue(maxsize=200)
    _subs.add(q)
    try:
        yield _sse({"type": "hello", "boot_id": BOOT_ID})
        while True:
            try:
                yield _sse(await asyncio.wait_for(q.get(), 20))
            except asyncio.TimeoutError:
                yield ": ping\n\n"
    finally:
        _subs.discard(q)
