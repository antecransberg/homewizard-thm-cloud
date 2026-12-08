from __future__ import annotations

import asyncio

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.homewizard_thm_cloud.api import apply_patch
from custom_components.homewizard_thm_cloud.const import DOMAIN

from .conftest import DEVICE_ID, EMAIL, PASSWORD


async def _wait(hass, cond, timeout=5):
    for _ in range(int(timeout / 0.05)):
        await hass.async_block_till_done()
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met")


async def test_flow_ok(hass: HomeAssistant, fake_cloud) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert result["data"][CONF_EMAIL] == EMAIL
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_flow_bad_password(hass: HomeAssistant, fake_cloud) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMAIL: EMAIL, CONF_PASSWORD: "wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_flow_no_devices(hass: HomeAssistant, fake_cloud) -> None:
    fake_cloud.devices = [{"device_id": "p1dongle/x", "type": "p1dongle"}]
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD}
    )
    assert result["errors"] == {"base": "no_devices"}


async def test_setup_and_updates(hass: HomeAssistant, fake_cloud) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=EMAIL, data={CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    await _wait(hass, lambda: hass.states.get("sensor.badkamer_temperature") is not None
                and hass.states.get("sensor.badkamer_temperature").state == "20.6")
    print({s.entity_id: s.state for s in hass.states.async_all("sensor")})
    assert hass.states.get("sensor.badkamer_humidity").state == "55.2"
    assert hass.states.get("sensor.badkamer_battery_level").state == "medium"
    assert fake_cloud.subscribed == [DEVICE_ID]

    await fake_cloud.push({"type": "json_patch", "device": DEVICE_ID,
                           "patch": [{"op": "replace", "path": "/state/active_humidity_pct", "value": 71}]})
    await _wait(hass, lambda: hass.states.get("sensor.badkamer_humidity").state == "71.0")
    assert hass.states.get("sensor.badkamer_temperature").state == "20.6"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_identity_fallback(hass: HomeAssistant, fake_cloud) -> None:
    fake_cloud.reject_hello_for = {"android"}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=EMAIL, data={CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD})
    entry.add_to_hass(hass)
    from unittest.mock import patch
    with patch("custom_components.homewizard_thm_cloud.api.RECONNECT_DELAY_MIN", 0.01):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await _wait(hass, lambda: (s := hass.states.get("sensor.badkamer_temperature")) is not None and s.state == "20.6")
    assert fake_cloud.hellos[-1]["os"] == "homey"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_setup_bad_password_starts_reauth(hass: HomeAssistant, fake_cloud) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=EMAIL, data={CONF_EMAIL: EMAIL, CONF_PASSWORD: "old"})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert flows and flows[0]["context"]["source"] == "reauth"
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {CONF_PASSWORD: PASSWORD})
    assert result["reason"] == "reauth_successful"


def test_apply_patch_relative_path() -> None:
    msg = {"type": "thermohygrometer", "state": {"active_humidity_pct": 50}}
    apply_patch(msg, [{"op": "replace", "path": "/active_humidity_pct", "value": 60}])
    assert msg["state"]["active_humidity_pct"] == 60
    apply_patch(msg, [{"op": "replace", "path": "/online", "value": False}])
