"""Loopback API and common static frontend. Native pages are optional extensions."""

import json
import re
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

from autoscript_core import AgentError

from . import assets
from .plugins import Registry, unique

STATIC = Path(__file__).parent / "public"


def application_html(package, prefix=""):
    ui = package.meta["frontend"]
    files = package.verify()
    if prefix:
        entry = assets.read(package.root, package.index, ui["entry"]).decode("utf-8-sig")
    else:
        entry = files[ui["entry"]].decode("utf-8-sig")
    bridge = (STATIC / "bridge.js").read_text(encoding="utf-8")
    style = ""
    if ui["mode"] == "components":
        style = "".join(
            (STATIC / f).read_text(encoding="utf-8") for f in ("ap-palette.css", "components.css")
        )
    injection = f"<style>{style}</style><script>{bridge}</script>"
    head = re.search(r"<head(?:\s[^>]*)?>", entry, flags=re.I) if prefix else None
    if head:
        html = entry[: head.end()] + injection + entry[head.end() :]
    else:
        html = (
            '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            + injection
            + entry
        )
    connect = prefix or "'none'"
    # Opaque origin even for top-level navigation. Only the active bundle can supply resources.
    return HTMLResponse(
        html,
        headers={
            "Content-Security-Policy": (
                "sandbox allow-scripts; default-src 'none'; "
                f"script-src 'unsafe-inline' 'wasm-unsafe-eval' {prefix}; "
                f"style-src 'unsafe-inline' {prefix}; img-src data: blob: {prefix}; font-src data: {prefix}; "
                f"connect-src {connect}; media-src blob: {prefix}; worker-src blob:; "
                "frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
            )
        },
    )


class LocalOnly:
    def __init__(self, app, port):
        self.app = app
        self.host = f"127.0.0.1:{port}"

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        origins = headers.getlist("origin")
        asset = kind == "http" and scope["method"] == "GET" and scope["path"].startswith("/_assets/")
        allowed = headers.getlist("host") == [self.host] and (
            origins == ["http://" + self.host]
            or (not origins and kind == "http")
            or (asset and origins == ["null"])
        )
        if scope["path"].startswith("/api/") and kind == "http":
            allowed = allowed and headers.get("x-alas-client") == "1"
        if not allowed:
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await JSONResponse({"message": "仅允许本机同源访问"}, 403)(scope, receive, send)
            return

        async def secured(message):
            if message["type"] == "http.response.start":
                headers_out = message.setdefault("headers", [])
                custom = scope.get("app_frame") and message["status"] == 200
                cached = scope.get("app_asset") and message["status"] in (200, 304)
                headers_out.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"no-referrer"),
                        (
                            b"cache-control",
                            b"private, max-age=31536000, immutable" if cached else b"no-store",
                        ),
                    ]
                )
                if cached:
                    headers_out.extend(
                        [
                            (b"access-control-allow-origin", b"null"),
                            (
                                b"content-security-policy",
                                b"sandbox; default-src 'none'; frame-ancestors 'none'",
                            ),
                        ]
                    )
                elif not custom:
                    headers_out.append(
                        (
                            b"content-security-policy",
                            (
                                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                f"connect-src 'self' ws://{self.host}; frame-ancestors 'none'; "
                                "base-uri 'none'; object-src 'none'; form-action 'none'"
                            ).encode("ascii"),
                        )
                    )
            await send(message)

        return await self.app(scope, receive, secured)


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
    app.add_middleware(LocalOnly, port=port)
    management = Lock()
    native = {}

    @app.exception_handler(AgentError)
    async def rejected(request, exc):
        return JSONResponse({"message": str(exc)}, 409)

    @app.exception_handler(ValueError)
    @app.exception_handler(OSError)
    async def invalid(request, exc):
        return JSONResponse({"message": "无法读取或保存，请重新载入并核对实例状态"}, 409)

    cluster = getattr(host, "cluster", False)
    catalog = (
        {} if cluster else {r["id"]: r["name"] for r in host.registry.catalog() if r["id"] in host.plugins}
    )

    devices = {} if cluster else host.devices()
    policy = None
    if host.node is not None:
        current = host.node.policy
        policy = {
            "idle_release": current.idle_release,
            "prewarm": current.prewarm,
            "min_session": current.min_session,
            "max_session": current.max_session,
        }

    @app.get("/api/overview")
    def overview():
        if cluster:
            return host.public()
        return {
            **host.public(),
            "session": host.session,
            "games": catalog,
            "plugin_api": {game: plugin.version_api for game, plugin in host.plugins.items()},
            "native": native,
            "devices": devices,
            "policy": policy,
        }

    @app.get("/api/instance/{key}/{section}")
    def instance(key: str, section: str):
        return host.instance(key, section)

    if not api_only:
        cache = assets.AssetCache()

        @app.get("/_apps/{key}/{revision}")
        def app_frame(key: str, revision: str, request: Request):
            package = host.application(key)
            if revision != package.digest:
                raise AgentError("应用版本不一致")
            ui = package.meta["frontend"]
            if "root" in ui:
                return RedirectResponse(f"/_assets/{key}/{revision}/{ui['entry']}")
            response = application_html(package)
            request.scope["app_frame"] = True
            return response

        @app.get("/_assets/{key}/{revision}/{name:path}")
        def app_asset(key: str, revision: str, name: str, request: Request):
            package = host.application(key)
            ui = package.meta["frontend"]
            if revision != package.digest or "root" not in ui or name not in package.index:
                return Response(status_code=404)
            if name == ui["entry"]:
                response = application_html(package, f"http://127.0.0.1:{port}/_assets/{key}/{revision}/")
                request.scope["app_frame"] = True
                return response
            data, status = cache.get(package, name)
            etag = '"' + package.index[name][1] + '"'
            headers = {"ETag": etag, "X-AutoScript-Cache": status}
            request.scope["app_asset"] = True
            if etag in (v.strip() for v in request.headers.get("if-none-match", "").split(",")):
                return Response(status_code=304, headers=headers)
            return Response(data, media_type=assets.TYPES[Path(name).suffix.lower()], headers=headers)

    if cluster:

        @app.get("/api/events/{node}")
        def events(node: str, after: int = 0):
            return host.events(node, after)

    @app.get("/api/plugins")
    def plugins():
        if cluster:
            view = host.public()
            games = view["games"]
            return dict(
                cluster=True,
                manage=False,
                loaded=list(games),
                plugins=[
                    dict(
                        id=k,
                        name=v,
                        version=f"SDK {view['plugin_api'][k]}",
                        api=view["plugin_api"][k],
                        bundled=False,
                        available=True,
                        enabled=True,
                    )
                    for k, v in games.items()
                ],
            )
        registry = Registry(host.registry.root, v2=host.registry.v2)
        return {
            "plugins": registry.catalog(),
            "revision": registry.revision,
            "loaded": list(host.plugins),
            "manage": host.manage_plugins,
        }

    def update(command):
        require_fields(command, {"action", "id", "revision"})
        if command["action"] not in ("disable", "enable"):
            raise AgentError("网页仅可切换已安装插件")
        with management:
            registry = Registry(host.registry.root, v2=host.registry.v2)
            registry.update(command["action"], command["id"], command["revision"])
            return plugins()

    def require_fields(data, fields):
        if set(data) != fields or not all(isinstance(data[k], str) for k in fields - {"changes"}):
            raise AgentError("操作字段不正确")

    @app.post("/api/{operation}")
    async def command(operation: str, request: Request):
        if (operation != "move" or not cluster) and (
            operation not in {"demo", "settings", "plugins", "preview", "control", "compute"}
            or (operation == "control" and host.controls is None)
        ):
            return JSONResponse({"message": "未知操作"}, 404)
        if (
            request.headers.get("x-alas-session") != host.session
            or operation == "demo"
            and not host.demo
            or operation == "plugins"
            and not host.manage_plugins
        ):
            return JSONResponse({"message": "会话已失效或没有权限"}, 403)
        if request.headers.get("content-type", "").partition(";")[0] != "application/json":
            return JSONResponse({"message": "请使用 JSON"}, 415)
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > {"compute": 66560, "settings": 16384, "preview": 16384}.get(
                operation, 2048
            ):
                return JSONResponse({"message": "请求过大"}, 413)
            raw.extend(chunk)
        try:
            data = json.loads(raw, object_pairs_hook=unique)
            if not isinstance(data, dict) or data.pop("confirmed", None) is not True:
                raise ValueError
        except (ValueError, RecursionError):
            return JSONResponse({"message": "请确认操作"}, 422)
        if operation == "move":
            from .cluster.master import migrate

            require_fields(data, {"source", "target", "epoch"})
            return await run_in_threadpool(
                migrate, host.store, data["source"], data["target"], int(data["epoch"])
            )
        if operation == "plugins":
            return await run_in_threadpool(update, data)
        if operation == "compute":
            if set(data) != {"id", "revision", "request"} or not all(
                type(data[k]) is str for k in ("id", "revision")
            ):
                raise AgentError("应用请求无效")
            return await run_in_threadpool(host.compute, data["id"], data["revision"], data["request"])
        if operation in ("settings", "preview"):
            require_fields(data, {"id", "revision", "changes"})
            handler = host.preview if operation == "preview" else host.save
            return await run_in_threadpool(handler, data["id"], data["revision"], data["changes"])
        require_fields(data, {"id", "action", "revision"})
        handler = host.controls.execute if operation == "control" else host.demo_action
        return await run_in_threadpool(handler, data["id"], data["action"], data["revision"])

    for game, group in host.groups.items():
        server = group.native_server
        if not server:
            continue
        dist = None if api_only or not (server.DIST / "index.html").is_file() else server.DIST
        native[game] = bool(dist)
        child = server.create_app(group.native_hub, port, dist=dist)
        app.mount("/" + game, NativeMount(child, game))
    if not api_only:

        @app.get("/console.html")
        def legacy_workspace():
            return FileResponse(STATIC / "index.html")

        app.mount("/", StaticFiles(directory=STATIC, html=True), name="overview")
    return app
