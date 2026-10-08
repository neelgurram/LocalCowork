# Paths, defaults and effort presets shared by the whole backend.
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
DATA = ROOT / "data"
BACKUPS = DATA / "backups"
DATA.mkdir(exist_ok=True)
BACKUPS.mkdir(exist_ok=True)

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.environ.get("COWORK_EMBED_MODEL", "nomic-embed-text")

DEFAULTS = {
    "model": "qwen2.5-coder:7b",
    "num_ctx": 8192,
    "effort": "medium",
    "permission": "ask",  # ask | accept_edits | auto
    "mode": "cowork",  # cowork | chat | modify
    "workspace": str(ROOT / "workspace"),
}

CTX_CHOICES = [4096, 8192, 16384, 32768]

# Effort = how much work the model may do per turn: tool steps, output budget, planning.
EFFORT = {
    "low": {"steps": 4, "num_predict": 1024, "temperature": 0.2, "plan": False},
    "medium": {"steps": 8, "num_predict": 2048, "temperature": 0.3, "plan": False},
    "high": {"steps": 16, "num_predict": 4096, "temperature": 0.3, "plan": True},
}
