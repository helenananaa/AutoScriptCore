"""One loopback listener. Each game's original HTTP and WebSocket guards remain in force."""

import json
from pathlib import Path

from alas_headless.webui import server as alas
from autoscript import server as apas
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from autoscript_core import AgentError

STATIC = Path(__file__).parent / "public"
GAMES = {"alas": alas, "apas": apas}


class NativeMount:
    """Restore the original /api path before the child checks its client header."""

    def __init__(self, app, game):
        self.app, self.prefix = app, "/" + game

    async def __call__(self, scope, receive, send):
        path = scope["path"].removeprefix(self.prefix)
        child = dict(scope, path=path, raw_path=path.encode(), root_path="")
        await self.app(child, receive, send)


def create_app(host, port, *, api_only=False):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(alas.LocalOnly, port=port)

    @app.get("/api/overview")
    def overview():
        return {**host.public(), "session": host.session}

    @app.post("/api/demo")
    async def demo(request: Request):
        if not host.demo or request.headers.get("x-alas-session") != host.session:
            return JSONResponse({"message": "演示会话已失效"}, 403)
        if request.headers.get("content-type", "").partition(";")[0] != "application/json":
            return JSONResponse({"message": "请使用 JSON"}, 415)
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 2048:
                return JSONResponse({"message": "请求过大"}, 413)
            raw.extend(chunk)
        try:
            data = json.loads(raw, object_pairs_hook=apas._unique)
            if (
                not isinstance(data, dict)
                or set(data) != {"id", "action", "revision", "confirmed"}
                or data["confirmed"] is not True
                or not all(type(data[k]) is str for k in ("id", "action", "revision"))
            ):
                raise ValueError
        except (ValueError, RecursionError):
            return JSONResponse({"message": "请确认操作"}, 422)
        try:
            return await run_in_threadpool(
                host.demo_action, data["id"], data["action"], data["revision"]
            )
        except AgentError as exc:
            return JSONResponse({"message": str(exc)}, 409)

    for game, hub in host.hubs.items():
        server = GAMES[game]
        child = server.create_app(hub, port, dist=None if api_only else server.DIST)
        app.mount("/" + game, NativeMount(child, game))
    if not api_only:
        app.mount("/", StaticFiles(directory=STATIC, html=True), name="overview")
    return app
