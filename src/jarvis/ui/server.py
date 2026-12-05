"""Local dashboard server (127.0.0.1 only): static HUD, JSON snapshot, websocket event stream, actions."""
from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path

from aiohttp import WSMsgType, web

STATIC = Path(__file__).parent / "static"
ACTIONS = {"mute", "unmute", "interrupt", "palette", "show_dashboard", "hide_dashboard", "chat", "new_chat"}


def create_app(provider, port: int) -> web.Application:
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @web.middleware
    async def host_guard(request, handler):
        # Blocks DNS-rebinding: only our own origin may talk to the server.
        if request.host not in allowed and not request.host.startswith("127.0.0.1:"):
            return web.Response(status=403, text="forbidden")
        # Browsers send Origin on cross-site requests and WebSocket handshakes (no CORS for WS):
        # only our own pages (or non-browser clients without an Origin) may talk to us.
        origin = request.headers.get("Origin")
        if origin is not None and origin not in {f"http://{h}" for h in allowed}:
            return web.Response(status=403, text="forbidden origin")
        return await handler(request)

    async def index(_):
        return web.FileResponse(STATIC / "index.html")

    async def pill(_):
        return web.FileResponse(STATIC / "pill.html")

    async def arc(_):
        return web.FileResponse(STATIC / "arc.html")

    async def snapshot(_):
        return web.json_response(provider.snapshot(), dumps=lambda o: json.dumps(o, default=str))

    async def action(request):
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return web.json_response({"ok": False}, status=400)
        name = body.get("action")
        if name not in ACTIONS:
            return web.json_response({"ok": False, "error": "unknown action"}, status=400)
        ok = await provider.action(name, body.get("value"))
        return web.json_response({"ok": bool(ok)})

    async def ws_handler(request):
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        q = provider.subscribe()

        async def pump():
            while True:
                event = await q.get()
                await ws.send_str(json.dumps(event, default=str))
        task = asyncio.create_task(pump())
        try:
            async for msg in ws:
                if msg.type == WSMsgType.ERROR:
                    break
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
            provider.unsubscribe(q)
        return ws

    app = web.Application(middlewares=[host_guard])
    app.router.add_get("/", index)
    app.router.add_get("/pill", pill)
    app.router.add_get("/arc", arc)
    app.router.add_get("/api/snapshot", snapshot)
    app.router.add_post("/api/action", action)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/static/", STATIC)
    return app


async def start_server(provider, port: int) -> web.AppRunner:
    runner = web.AppRunner(create_app(provider, port))
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner
