# Workspace tools the model can call: list/read/search/write/edit files and run shell commands, with permission checks.
import asyncio
import os
import re
import subprocess
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next"}
MAX_OUT = 6000


class ToolError(Exception):
    pass


def _fn(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {"name": name, "description": desc, "parameters": {"type": "object", "properties": props, "required": required}},
    }


_S = {"type": "string"}
TOOLS = [
    _fn("list_dir", "List files and folders in a workspace directory.", {"path": {**_S, "description": "Directory relative to the workspace. Use '.' for the root."}}, ["path"]),
    _fn("read_file", "Read a text file from the workspace.", {"path": _S, "offset": {"type": "integer", "description": "First line to read (1-based). Optional."}, "limit": {"type": "integer", "description": "Max lines to read. Optional."}}, ["path"]),
    _fn("search_files", "Search file contents in the workspace for a regex or plain text.", {"pattern": _S, "path": {**_S, "description": "Directory to search. Optional, defaults to the root."}}, ["pattern"]),
    _fn("write_file", "Create or overwrite a file in the workspace with the full content.", {"path": _S, "content": _S}, ["path", "content"]),
    _fn("edit_file", "Replace one exact piece of text in an existing workspace file.", {"path": _S, "old_text": {**_S, "description": "Exact text currently in the file."}, "new_text": _S}, ["path", "old_text", "new_text"]),
    _fn("run_command", "Run a shell command (Windows PowerShell) with the workspace as working directory. Returns stdout and stderr.", {"command": _S}, ["command"]),
]
TOOL_NAMES = {t["function"]["name"] for t in TOOLS}


def resolve(ws: Path, path: str) -> Path:
    """Resolve a workspace-relative path and refuse anything outside the workspace."""
    ws = ws.resolve()
    p = (ws / (path or ".")).resolve()
    if p != ws and ws not in p.parents:
        raise ToolError(f"Path '{path}' is outside the workspace.")
    return p


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def list_dir(ws: Path, path: str = ".") -> str:
    p = resolve(ws, path)
    if not p.is_dir():
        raise ToolError(f"Not a directory: {path}")
    entries = sorted(p.iterdir(), key=lambda e: (e.is_file(), e.name.lower()))
    lines = [f"{e.name}/" if e.is_dir() else f"{e.name}  ({_size(e.stat().st_size)})" for e in entries[:200]]
    if len(entries) > 200:
        lines.append(f"... {len(entries) - 200} more")
    return "\n".join(lines) or "(empty directory)"


def read_text(p: Path) -> str:
    data = p.read_bytes()
    if b"\x00" in data[:4096]:
        raise ToolError("Binary file; cannot show as text.")
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n")


def read_file(ws: Path, path: str, offset: int = 1, limit: int = 250) -> str:
    p = resolve(ws, path)
    if not p.is_file():
        raise ToolError(f"File not found: {path}")
    lines = read_text(p).split("\n")
    start = max(int(offset or 1), 1) - 1
    chunk = lines[start : start + max(int(limit or 250), 1)]
    out = "\n".join(chunk)
    if len(out) > MAX_OUT:
        out = out[:MAX_OUT] + "\n... (truncated; use offset/limit to read more)"
    elif start + len(chunk) < len(lines):
        out += f"\n... ({len(lines) - start - len(chunk)} more lines; use offset={start + len(chunk) + 1})"
    return out or "(empty file)"


def search_files(ws: Path, pattern: str, path: str = ".") -> str:
    root = resolve(ws, path)
    try:
        rx = re.compile(pattern, re.I)
    except re.error:
        rx = re.compile(re.escape(pattern), re.I)
    hits, scanned = [], 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            fp = Path(dirpath) / f
            scanned += 1
            if scanned > 3000 or fp.stat().st_size > 1_000_000:
                continue
            try:
                text = read_text(fp)
            except (ToolError, OSError):
                continue
            for i, line in enumerate(text.split("\n"), 1):
                if rx.search(line):
                    hits.append(f"{fp.relative_to(ws.resolve()).as_posix()}:{i}: {line.strip()[:160]}")
                    if len(hits) >= 50:
                        return "\n".join(hits) + "\n... (more matches not shown)"
    return "\n".join(hits) or "No matches."


def write_file(ws: Path, path: str, content: str) -> str:
    p = resolve(ws, path)
    if p.is_dir():
        raise ToolError(f"{path} is a directory.")
    p.parent.mkdir(parents=True, exist_ok=True)
    existed = p.exists()
    p.write_text(content, encoding="utf-8", newline="\n")
    return f"{'Updated' if existed else 'Created'} {path} ({len(content.splitlines())} lines)."


def edit_file(ws: Path, path: str, old_text: str, new_text: str) -> str:
    p = resolve(ws, path)
    if not p.is_file():
        raise ToolError(f"File not found: {path}")
    text = read_text(p)
    n = text.count(old_text)
    if n == 0:
        raise ToolError("old_text was not found in the file. Read the file and copy the exact text.")
    if n > 1:
        raise ToolError(f"old_text matches {n} places. Include more surrounding text so it is unique.")
    p.write_text(text.replace(old_text, new_text, 1), encoding="utf-8", newline="\n")
    return f"Edited {path}."


# ---- shell ----
# Never run, in any permission mode.
BLOCKED = [
    r"\brm\s+(-\w+\s+)*-\w*r\w*\s+(/|~|\*)", r"\bformat(\.com)?\s+[a-z]:", r"\b(shutdown|restart-computer|stop-computer|logoff)\b",
    r"\b(diskpart|bcdedit|mkfs|fdisk|takeown|icacls|cacls)\b", r"\breg(\.exe)?\s+(delete|add)\b", r"\b(del|erase)\s+.*/[sq]\b",
    r"\b(rd|rmdir)\s+.*/s\b", r"\bset-executionpolicy\b", r"\bcipher\s+/w", r"\b(invoke-expression|iex)\b", r"\bnet\s+(user|localgroup)\b",
    r"\b(format-volume|clear-disk|remove-partition|initialize-disk)\b", r"-verb\s+runas", r"\bdd\s+if=", r":\(\)\s*\{",
    r"remove-item\b.*-recurse\b.*(\s[a-z]:\\|\s~|\$env:|\$home|\.\.[\\/])", r"\b(schtasks|sc\.exe|sc)\s+(create|delete|config)\b",
    r"-encodedcommand|-enc\s", r"\bsudo\b",
]
# Read-only commands that run without asking when there is no chaining or redirection.
SAFE = {
    "ls", "dir", "pwd", "cat", "type", "echo", "tree", "whoami", "hostname", "date", "get-childitem", "get-content",
    "get-location", "get-date", "where", "where.exe", "findstr", "select-string", "rg", "test-path", "gci", "gc",
}
SAFE_PREFIX = ("git status", "git log", "git diff", "git branch", "git show", "python --version", "python -v", "pip list", "pip --version", "node -v", "node --version", "npm -v")


def blocked_reason(command: str) -> str | None:
    low = command.lower()
    for pat in BLOCKED:
        if re.search(pat, low):
            return "This command matches the destructive-command blocklist and will not be run."
    return None


def is_readonly(command: str) -> bool:
    c = command.strip().lower()
    if re.search(r"[;&|><`]|\$\(", c):
        return False
    return c.split(" ", 1)[0] in SAFE or c.startswith(SAFE_PREFIX)


def classify(name: str, args: dict, permission: str) -> tuple[str, str]:
    """Return ('allow'|'ask'|'deny', reason)."""
    if name in ("list_dir", "read_file", "search_files"):
        return "allow", ""
    if name in ("write_file", "edit_file"):
        return ("allow", "") if permission in ("accept_edits", "auto") else ("ask", f"Allow writing {args.get('path', '')}?")
    if name == "run_command":
        cmd = str(args.get("command", ""))
        reason = blocked_reason(cmd)
        if reason:
            return "deny", reason
        if is_readonly(cmd) or permission == "auto":
            return "allow", ""
        return "ask", "Allow running this command?"
    return "deny", f"Unknown tool: {name}"


def run_command(ws: Path, command: str, timeout: int = 60) -> str:
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            cwd=ws, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return f"Command timed out after {timeout}s."
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    text = out + (f"\n[stderr]\n{err}" if err else "")
    if len(text) > MAX_OUT:
        text = text[: MAX_OUT // 2] + "\n... (output truncated) ...\n" + text[-MAX_OUT // 2 :]
    return f"{text or '(no output)'}\n[exit code {r.returncode}]"


async def execute(name: str, args: dict, ws: Path) -> tuple[bool, str]:
    """Run a tool. Returns (ok, result_text)."""
    funcs = {"list_dir": list_dir, "read_file": read_file, "search_files": search_files, "write_file": write_file, "edit_file": edit_file, "run_command": run_command}
    try:
        return True, await asyncio.to_thread(funcs[name], ws, **args)
    except ToolError as e:
        return False, f"Error: {e}"
    except TypeError as e:
        return False, f"Error: bad arguments for {name}: {e}"
    except OSError as e:
        return False, f"Error: {e}"
