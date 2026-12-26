"""One process serves everything: REST API, MCP server at /mcp, web app and the order simulator."""
import asyncio
import contextlib
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import api, mcp_server, seed, simulator
from .db import init_db

logging.basicConfig(level=logging.INFO)
STATIC = Path(__file__).resolve().parent.parent / "static"


def create_app() -> FastAPI:
    server, mcp_app = mcp_server.build_app()     # fresh each time: a session manager can only run once

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        init_db()
        seed.seed_if_empty()
        task = asyncio.create_task(simulator.run())
        async with server.session_manager.run():
            yield
        task.cancel()

    app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
    app.include_router(api.router)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/", mcp_app)                       # provides /mcp; must be mounted last
    return app


app = create_app()
