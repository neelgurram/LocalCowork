# Chat/agent loop: builds the prompt with recalled memories, streams the model, runs tool calls with approvals.
import asyncio
import json
import re
import time
import uuid
from pathlib import Path

from . import db, memory, ollama, tools
from .config import EFFORT

PENDING: dict[str, asyncio.Future] = {}  # approval id -> future resolved by /api/approve
_background: set[asyncio.Task] = set()


def est(obj) -> int:
    """Rough token estimate (the real count comes back from Ollama after each call)."""
    return int(len(json.dumps(obj, ensure_ascii=False)) / 3.3) + 4


def to_wire(m: dict) -> dict:
    return {k: m[k] for k in ("role", "content", "tool_calls", "tool_name") if k in m}


def build_system(s: dict, mem: dict, ws: Path) -> str:
    parts = [
        f"You are Local Cowork, an AI assistant running entirely on the user's own machine through Ollama (model {s['model']}). "
        f"Be helpful, direct and concise. Today is {time.strftime('%A, %B %d, %Y')}."
    ]
    if s["mode"] == "cowork":
        parts.append(
            f"You work inside the user's workspace folder: {ws}\n"
            "You have tools to list, read, search, write and edit files there and to run shell commands "
            "(Windows PowerShell, working directory = workspace). All paths are relative to the workspace.\n"
            "Rules:\n"
            "- Use tools to look at real files instead of guessing their contents.\n"
            "- To create or change a file you MUST call write_file or edit_file. Never just print the file in chat.\n"
            "- Work one step at a time: call a tool, read its result, then continue.\n"
            "- When the task is done, reply briefly with what you did and where.\n"
            "- For plain questions or conversation, just answer. No tools needed."
        )
    if EFFORT[s["effort"]]["plan"]:
        parts.append("Before acting, think through a short numbered plan, then carry it out step by step and verify the result.")
    if mem["facts"]:
        parts.append(
            "## Memory: what you learned about the user in earlier sessions\n"
            + "\n".join(f"- {m['text']}" for m in mem["facts"])
            + "\nUse this naturally and follow any standing instructions in it."
        )
    if mem["episodes"]:
        parts.append("## Possibly relevant past conversations\n" + "\n".join(f"- {m['text']}" for m in mem["episodes"]))
    return "\n\n".join(parts)


def fit(system: str, history: list[dict], budget: int) -> tuple[list[dict], int]:
    """Trim history to the token budget. Always keeps the current turn; drops oldest turns first."""
    sys_msg = {"role": "system", "content": system}
    last_user = max((i for i, m in enumerate(history) if m["role"] == "user"), default=0)
    prev, cur = history[:last_user], [dict(m) for m in history[last_user:]]
    used = est(sys_msg) + sum(est(m) for m in cur)
    if used > budget:  # shrink old tool output inside the current turn
        for m in cur[:-2]:
            if m["role"] == "tool" and len(m["content"]) > 400:
                m["content"] = m["content"][:400] + "\n... (trimmed to save context)"
        used = est(sys_msg) + sum(est(m) for m in cur)
    kept: list[dict] = []
    for m in reversed(prev):
        t = est(m)
        if used + t > budget:
            break
        kept.append(m)
        used += t
    kept.reverse()
    while kept and kept[0]["role"] != "user":
        kept.pop(0)
    return [sys_msg, *kept, *cur], len(prev) - len(kept)


def extract_tool_calls(content: str) -> list[dict]:
    """Fallback for models that print tool calls as JSON text instead of structured calls."""
    text = content.strip()
    cands = re.findall(r"<tool_call>\s*(.*?)\s*</tool_call>", text, re.S)
    if not cands:
        cands = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    objs = []
    for c in cands:
        try:
            objs.append(json.loads(c))
        except json.JSONDecodeError:
            pass
    if not cands and text.startswith("{"):
        dec, i = json.JSONDecoder(), 0
        while i < len(text):
            try:
                obj, end = dec.raw_decode(text, i)
            except json.JSONDecodeError:
                break
            objs.append(obj)
            i = end
            while i < len(text) and text[i] in " \r\n\t,":
                i += 1
    calls = []
    for o in objs:
        if isinstance(o, dict) and o.get("name") in tools.TOOL_NAMES:
            args = o.get("arguments", o.get("parameters", {}))
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            calls.append({"function": {"name": o["name"], "arguments": args if isinstance(args, dict) else {}}})
    return calls


async def _approve(call_id: str) -> bool:
    fut = asyncio.get_running_loop().create_future()
    PENDING[call_id] = fut
    try:
        return await asyncio.wait_for(fut, 600)
    except asyncio.TimeoutError:
        return False
    finally:
        PENDING.pop(call_id, None)


def resolve_approval(call_id: str, allow: bool) -> bool:
    fut = PENDING.get(call_id)
    if fut and not fut.done():
        fut.set_result(allow)
        return True
    return False


async def run(session_id: str, text: str, s: dict):
    """Async generator of UI events for one user turn."""
    eff = EFFORT[s["effort"]]
    ws = Path(s["workspace"])
    ws.mkdir(parents=True, exist_ok=True)
    db.add_message(session_id, {"role": "user", "content": text})
    final_text = ""
    try:
        mem = await memory.recall(text, session_id)
        if mem["facts"] or mem["episodes"]:
            yield {"type": "recall", "facts": mem["facts"], "episodes": mem["episodes"]}
        system = build_system(s, mem, ws)
        history = [to_wire(m) for m in db.get_messages(session_id) if m.get("role") in ("user", "assistant", "tool")]
        use_tools = tools.TOOLS if s["mode"] == "cowork" else None
        opts = {"num_ctx": s["num_ctx"], "temperature": eff["temperature"], "num_predict": eff["num_predict"]}
        budget = s["num_ctx"] - min(eff["num_predict"], s["num_ctx"] // 3) - 300 - (est(use_tools) if use_tools else 0)

        for step in range(eff["steps"] + 1):
            last = step == eff["steps"]
            msgs, dropped = fit(system, history, budget)
            if dropped and step == 0:
                yield {"type": "notice", "text": f"Context is full: {dropped} older messages were left out of this request."}
            if last:
                yield {"type": "notice", "text": "Step budget for this effort level reached; wrapping up."}
            content, calls = "", []
            async for ch in ollama.chat_stream(s["model"], msgs, opts, tools=None if last else use_tools):
                m = ch.get("message", {})
                if m.get("content"):
                    content += m["content"]
                    yield {"type": "delta", "text": m["content"]}
                if m.get("tool_calls"):
                    calls += m["tool_calls"]
                if ch.get("done"):
                    yield {"type": "usage", "prompt": ch.get("prompt_eval_count", 0), "completion": ch.get("eval_count", 0), "num_ctx": s["num_ctx"]}
            if not calls and use_tools and not last:
                calls = extract_tool_calls(content)
                if calls:
                    content = ""
                    yield {"type": "text_reset"}
            calls = [{"function": {"name": c["function"]["name"], "arguments": c["function"].get("arguments") or {}}} for c in calls]
            amsg = {"role": "assistant", "content": content}
            if calls:
                amsg["tool_calls"] = calls
            history.append(amsg)
            db.add_message(session_id, amsg)
            if not calls:
                final_text = content
                break

            for c in calls:
                name, args = c["function"]["name"], c["function"]["arguments"]
                cid = uuid.uuid4().hex[:10]
                yield {"type": "tool_call", "id": cid, "name": name, "args": args}
                verdict, reason = tools.classify(name, args, s["permission"])
                if verdict == "ask":
                    yield {"type": "approval", "id": cid, "reason": reason}
                    verdict = "allow" if await _approve(cid) else "denied"
                if verdict == "allow":
                    ok, result = await tools.execute(name, args, ws)
                elif verdict == "denied":
                    ok, result = False, "The user denied this action. Do not retry it; ask what they would like instead."
                else:
                    ok, result = False, f"Blocked: {reason}"
                yield {"type": "tool_result", "id": cid, "name": name, "ok": ok, "result": result}
                tmsg = {"role": "tool", "content": result, "tool_name": name}
                history.append(tmsg)
                db.add_message(session_id, {**tmsg, "ok": ok})
    finally:
        # Continuous learning runs after the reply so it never delays the answer.
        task = asyncio.create_task(memory.after_turn(text, final_text, s["model"], s["num_ctx"], session_id))
        _background.add(task)
        task.add_done_callback(_background.discard)
