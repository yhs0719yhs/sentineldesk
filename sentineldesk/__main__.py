"""Run SentinelDesk with ``python -m sentineldesk``."""

from __future__ import annotations

import argparse
import os

from .config import DEFAULT_HOST, DEFAULT_PORT, PROJECT_NAME, __version__


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{PROJECT_NAME} — human-in-the-loop security desk")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--reset-memory", action="store_true", help="clear learned policies before starting")
    parser.add_argument("--version", action="version", version=f"{PROJECT_NAME} {__version__}")
    args = parser.parse_args()

    os.environ.setdefault("SENTINEL_HOST", str(args.host))
    os.environ.setdefault("SENTINEL_PORT", str(args.port))

    if args.reset_memory:
        from .memory import PolicyStore
        from .config import default_memory_path

        store = PolicyStore(default_memory_path())
        cleared = store.reset()
        print(f"[SentinelDesk] reset {cleared} learned policies")

    import uvicorn

    print(f"[SentinelDesk] http://{args.host}:{args.port}")
    uvicorn.run("sentineldesk.server:app", host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
