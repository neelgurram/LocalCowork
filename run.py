# Start Local Cowork. Usage: python run.py [--port 8010]   (or set COWORK_PORT)
import os
import socket
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def pick_port() -> int:
    if "--port" in sys.argv:
        return int(sys.argv[sys.argv.index("--port") + 1])
    if os.environ.get("COWORK_PORT"):
        return int(os.environ["COWORK_PORT"])
    for port in (8000, 8010, 8020, 8030):
        if port_free(port):
            return port
        print(f"Port {port} is already in use, trying the next one.")
    sys.exit("No free port found. Set COWORK_PORT.")


if __name__ == "__main__":
    port = pick_port()
    print(f"\n  Local Cowork  ->  http://localhost:{port}\n")
    # Bound to 127.0.0.1 only: this app can run shell commands, so it must never be reachable from the network.
    uvicorn.run(
        "app.main:app", host="127.0.0.1", port=port, reload=True, reload_dirs=[str(ROOT / "app")],
        timeout_graceful_shutdown=1, log_level="warning",
    )
