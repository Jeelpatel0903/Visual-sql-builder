"""Packaged Windows entrypoint for the API and exported Next.js UI."""
from __future__ import annotations

import logging
import os
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

from main import app


def _mount_desktop_frontend() -> None:
    configured = os.getenv("VSB_FRONTEND_DIR", "").strip()
    if not configured:
        return
    frontend_dir = Path(configured).resolve()
    index_file = frontend_dir / "index.html"
    if not frontend_dir.is_dir() or not index_file.is_file():
        raise RuntimeError(
            f"Packaged frontend is missing or incomplete: {frontend_dir}"
        )
    # Registered after every API/docs route, so StaticFiles is a safe SPA/file
    # fallback and cannot shadow the existing HTTP API contract.
    app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="desktop-ui")


def main() -> None:
    host = os.getenv("VSB_HOST", "127.0.0.1")
    port = int(os.getenv("VSB_PORT", "0"))
    if host not in {"127.0.0.1", "localhost"}:
        raise RuntimeError("The desktop backend may bind only to loopback.")
    if not 1 <= port <= 65535:
        raise RuntimeError("VSB_PORT must be an allocated TCP port.")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    config = uvicorn.Config(
        app=app,
        host="127.0.0.1",
        port=port,
        access_log=False,
        log_level="info",
    )
    server = uvicorn.Server(config)

    async def desktop_shutdown() -> dict[str, str]:
        # The desktop-token middleware protects this frozen-host-only route.
        # Asking Uvicorn to exit runs the normal FastAPI lifespan cleanup.
        server.should_exit = True
        return {"status": "stopping"}

    app.add_api_route(
        "/api/desktop/shutdown",
        desktop_shutdown,
        methods=["POST"],
        include_in_schema=False,
    )
    _mount_desktop_frontend()
    server.run()


if __name__ == "__main__":
    main()
