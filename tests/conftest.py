"""Fixtures: a fake HomeWizard cloud."""
from __future__ import annotations

import asyncio
import json
from unittest.mock import patch

from aiohttp import web
import pytest

pytest_plugins = "pytest_homeassistant_custom_component"

EMAIL = "test@example.com"
PASSWORD = "secret"
DEVICE_ID = "thermohygrometer/abc123"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


class FakeCloud:
    def __init__(self) -> None:
        self.app = web.Application()
        self.app.router.add_get("/auth", self.auth)
        self.app.router.add_get("/locations", self.locations)
        self.app.router.add_get("/ws", self.ws)
        self.reject_hello_for = set()  # os values to reject
        self.hellos = []
        self.subscribed = []
        self.sockets = []
        self.devices = [
            {"device_id": DEVICE_ID, "type": "thermohygrometer", "name": "Badkamer"},
            {"device_id": "p1dongle/x", "type": "p1dongle", "name": "P1"},
        ]

    async def auth(self, request):
        if request.headers.get("Authorization") != "Basic dGVzdEBleGFtcGxlLmNvbTpzZWNyZXQ=":
            return web.json_response({"error": "bad"}, status=401)
        return web.json_response({"access_token": "tok", "expires_in": 3600})

    async def locations(self, request):
        if request.headers.get("Authorization") != "Bearer tok":
            return web.json_response({}, status=401)
        return web.json_response([{"id": 1, "name": "Thuis", "devices": self.devices}])

    async def ws(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.sockets.append(ws)
        async for msg in ws:
            data = json.loads(msg.data)
            if data["type"] == "hello":
                self.hellos.append(data)
                ok = data.get("token") == "tok" and data.get("os") not in self.reject_hello_for
                await ws.send_json({"type": "response", "status": 200 if ok else 401, "message_id": data["message_id"]})
            elif data["type"] == "subscribe_device":
                self.subscribed.append(data["device"])
                await ws.send_json({"type": "response", "status": 200, "message_id": data["message_id"]})
                await ws.send_json({
                    "type": "thermohygrometer", "device": data["device"], "online": True,
                    "state": {"active_temperature_ext_c": 20.63, "active_humidity_pct": 55.2, "battery": "medium"},
                })
        return ws

    async def push(self, message):
        for ws in self.sockets:
            if not ws.closed:
                await ws.send_json(message)


@pytest.fixture
async def fake_cloud(aiohttp_server, socket_enabled):
    cloud = FakeCloud()
    server = await aiohttp_server(cloud.app)
    base = f"http://{server.host}:{server.port}"
    with patch.multiple(
        "custom_components.homewizard_thm_cloud.api",
        AUTH_URL=f"{base}/auth",
        LOCATIONS_URL=f"{base}/locations",
        MAIN_WS_URL=f"{base}/ws",
    ):
        yield cloud
