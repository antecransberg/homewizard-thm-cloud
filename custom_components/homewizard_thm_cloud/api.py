"""Small async client for the (unofficial) HomeWizard cloud API.

Only what is needed to read Temperature Humidity Meters:
- log in with the HomeWizard account (HTTP Basic -> bearer token)
- list the devices in the account's locations
- keep one websocket open, subscribe to the meters and follow their state
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import copy
from dataclasses import dataclass
import logging
import time
from typing import Any

import aiohttp

from .const import (
    AUTH_URL,
    DEVICE_TYPE,
    HELLO_IDENTITIES,
    LOCATIONS_URL,
    MAIN_WS_URL,
    RECONNECT_DELAY_MAX,
    RECONNECT_DELAY_MIN,
    REQUEST_TIMEOUT,
    WS_IDLE_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


class HomeWizardCloudError(Exception):
    """Generic cloud error (network, unexpected answer)."""


class HomeWizardAuthError(HomeWizardCloudError):
    """The account credentials were rejected."""


@dataclass(slots=True)
class CloudDevice:
    """A device in the HomeWizard account."""

    device_id: str
    name: str
    type: str
    location_name: str
    raw: dict[str, Any]


class HomeWizardCloudClient:
    """Client for the HomeWizard cloud."""

    def __init__(self, session: aiohttp.ClientSession, email: str, password: str) -> None:
        self._session = session
        self._email = email
        self._password = password
        self._token: str | None = None
        self._token_expires: float = 0.0
        self._message_id = 0
        self._identity_index = 0

    # ------------------------------------------------------------------ auth

    async def async_authenticate(self) -> None:
        """Get a fresh access token."""
        auth = aiohttp.BasicAuth(self._email, self._password)
        try:
            async with self._session.get(
                AUTH_URL,
                auth=auth,
                headers={"Content-Type": "application/json"},
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as resp:
                if resp.status in (400, 401, 403):
                    raise HomeWizardAuthError(f"Login rejected (HTTP {resp.status})")
                if resp.status != 200:
                    raise HomeWizardCloudError(f"Login failed (HTTP {resp.status})")
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeWizardCloudError(f"Login request failed: {err}") from err

        token = data.get("access_token") if isinstance(data, dict) else None
        if not token:
            raise HomeWizardAuthError("No access token in login answer")
        self._token = token
        expires_in = data.get("expires_in") or 3600
        try:
            expires_in = float(expires_in)
        except (TypeError, ValueError):
            expires_in = 3600.0
        # Renew five minutes before the token runs out.
        self._token_expires = time.monotonic() + max(expires_in - 300, 60)

    async def _async_token(self) -> str:
        if not self._token or time.monotonic() >= self._token_expires:
            await self.async_authenticate()
        assert self._token is not None
        return self._token

    # ------------------------------------------------------------- devices

    async def async_get_devices(self, device_type: str | None = DEVICE_TYPE) -> list[CloudDevice]:
        """Return the devices in all locations of the account."""
        token = await self._async_token()
        try:
            async with self._session.get(
                LOCATIONS_URL,
                headers={"Authorization": f"Bearer {token}"},
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as resp:
                if resp.status in (401, 403):
                    # Token may have been revoked: try once with a new one.
                    self._token = None
                    raise HomeWizardAuthError(f"Locations rejected (HTTP {resp.status})")
                if resp.status != 200:
                    raise HomeWizardCloudError(f"Locations failed (HTTP {resp.status})")
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeWizardCloudError(f"Locations request failed: {err}") from err

        if not isinstance(data, list):
            raise HomeWizardCloudError("Unexpected locations answer")

        devices: list[CloudDevice] = []
        for location in data:
            if not isinstance(location, dict):
                continue
            for raw in location.get("devices") or []:
                if not isinstance(raw, dict):
                    continue
                if device_type is not None and raw.get("type") != device_type:
                    continue
                device_id = raw.get("device_id")
                if not device_id:
                    continue
                devices.append(
                    CloudDevice(
                        device_id=str(device_id),
                        name=raw.get("name") or "Temperature Humidity Meter",
                        type=str(raw.get("type")),
                        location_name=str(location.get("name") or ""),
                        raw=raw,
                    )
                )
        return devices

    # ------------------------------------------------------------ websocket

    def _next_id(self) -> int:
        self._message_id += 1
        return self._message_id

    async def _async_hello(self, ws: aiohttp.ClientWebSocketResponse) -> bool:
        """Send hello; return True when the cloud accepts it."""
        token = await self._async_token()
        identity = HELLO_IDENTITIES[self._identity_index % len(HELLO_IDENTITIES)]
        await ws.send_json(
            {"type": "hello", "message_id": self._next_id(), "token": token, **identity}
        )
        # The answer to hello is the first "response" message.
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            msg = await ws.receive(timeout=max(deadline - time.monotonic(), 0.1))
            if msg.type != aiohttp.WSMsgType.TEXT:
                return False
            data = msg.json()
            if data.get("type") == "response":
                if data.get("status") == 200:
                    return True
                _LOGGER.debug("Hello rejected: %s", data)
                return False
            if data.get("type") == "error":
                _LOGGER.debug("Hello error: %s", data)
                return False
        return False

    async def async_run(
        self,
        device_ids: list[str],
        on_update: Callable[[str, dict[str, Any]], None],
        on_connection: Callable[[bool], None],
    ) -> None:
        """Follow the given devices until cancelled.

        ``on_update`` gets (device_id, full device message) every time a
        device's state changes. Raises HomeWizardAuthError when the account
        is no longer accepted.
        """
        states: dict[str, dict[str, Any]] = {}
        delay = RECONNECT_DELAY_MIN
        hello_failures = 0

        while True:
            try:
                async with self._session.ws_connect(
                    MAIN_WS_URL, heartbeat=55, timeout=aiohttp.ClientWSTimeout(ws_close=10)
                ) as ws:
                    if not await self._async_hello(ws):
                        hello_failures += 1
                        # Try a fresh token, then the next client identity.
                        self._token = None
                        if hello_failures % 2 == 0:
                            self._identity_index += 1
                        if hello_failures >= 2 * len(HELLO_IDENTITIES) + 2:
                            raise HomeWizardCloudError("Cloud keeps refusing the websocket login")
                        await asyncio.sleep(RECONNECT_DELAY_MIN)
                        continue
                    hello_failures = 0
                    for device_id in device_ids:
                        await ws.send_json(
                            {
                                "type": "subscribe_device",
                                "device": device_id,
                                "message_id": self._next_id(),
                            }
                        )
                    on_connection(True)
                    delay = RECONNECT_DELAY_MIN
                    idle_strikes = 0

                    while True:
                        try:
                            msg = await ws.receive(timeout=WS_IDLE_TIMEOUT)
                        except TimeoutError:
                            idle_strikes += 1
                            if idle_strikes >= 2:
                                _LOGGER.debug("No data for a long time, reconnecting")
                                break
                            _LOGGER.debug("No data for a while, resubscribing")
                            for device_id in device_ids:
                                await ws.send_json(
                                    {
                                        "type": "subscribe_device",
                                        "device": device_id,
                                        "message_id": self._next_id(),
                                    }
                                )
                            continue
                        if msg.type in (
                            aiohttp.WSMsgType.CLOSE,
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.CLOSING,
                            aiohttp.WSMsgType.ERROR,
                        ):
                            break
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        idle_strikes = 0
                        try:
                            data = msg.json()
                        except ValueError:
                            continue
                        self._handle_message(data, states, on_update)
                        if data.get("type") == "error" and "uthenticat" in str(
                            data.get("message", "")
                        ):
                            self._token = None
                            break
            except asyncio.CancelledError:
                raise
            except HomeWizardAuthError:
                on_connection(False)
                raise
            except (aiohttp.ClientError, TimeoutError, HomeWizardCloudError) as err:
                _LOGGER.debug("Cloud connection problem: %s", err)
                if isinstance(err, HomeWizardCloudError) and "keeps refusing" in str(err):
                    hello_failures = 0
            on_connection(False)
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_DELAY_MAX)

    @staticmethod
    def _handle_message(
        data: dict[str, Any],
        states: dict[str, dict[str, Any]],
        on_update: Callable[[str, dict[str, Any]], None],
    ) -> None:
        msg_type = data.get("type")
        device_id = data.get("device")
        if msg_type == "json_patch":
            if not device_id or device_id not in states:
                return
            apply_patch(states[device_id], data.get("patch") or [])
            on_update(device_id, copy.deepcopy(states[device_id]))
            return
        if msg_type in ("response", "error"):
            if msg_type == "error":
                _LOGGER.debug("Cloud error message: %s", data)
            return
        # Full device message: {"type": "thermohygrometer", "device": ..., "state": {...}}
        if device_id and isinstance(data.get("state"), dict):
            states[device_id] = data
            _LOGGER.debug("Full state for %s: %s", device_id, data.get("state"))
            on_update(device_id, copy.deepcopy(data))


def apply_patch(message: dict[str, Any], patch: list[Any]) -> None:
    """Apply json_patch 'replace'/'add' operations to a stored device message.

    Paths are relative to the whole message (e.g. ``/state/active_humidity_pct``).
    A path that does not start with a known top-level key is applied to ``state``.
    """
    for op in patch:
        if not isinstance(op, dict) or op.get("op") not in ("replace", "add"):
            continue
        parts = [p.replace("~1", "/").replace("~0", "~") for p in str(op.get("path", "")).split("/") if p]
        if not parts:
            continue
        if parts[0] not in message and isinstance(message.get("state"), dict):
            parts = ["state", *parts]
        target: Any = message
        for part in parts[:-1]:
            if isinstance(target, list):
                try:
                    target = target[int(part)]
                except (ValueError, IndexError):
                    target = None
                    break
            else:
                target = target.setdefault(part, {})
        if isinstance(target, dict):
            target[parts[-1]] = op.get("value")
        elif isinstance(target, list):
            try:
                target[int(parts[-1])] = op.get("value")
            except (ValueError, IndexError):
                pass
