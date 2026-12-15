"""Temperature offset number (#73)."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant.const import STATE_UNAVAILABLE, EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

OFFSET = "number.bagno_temperature_offset"


def _with_device(shadow, **values):
    shadow["state"]["desired"].update(
        {
            "GkV_PLD": "PTO",
            "GkV_MID": "DRk",
            "DRk_X_temperatureSensorOffset": -30,
            **values,
        }
    )


async def _setup(hass, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _set(hass, value):
    with patch(
        "custom_components.irsap_ha.api.async_update_shadow", return_value=True
    ) as update:
        await hass.services.async_call(
            "number", "set_value", {"entity_id": OFFSET, "value": value}, blocking=True
        )
    return update.call_args.args[3]


async def test_offset_state(hass, config_entry, mock_login, mock_get_shadow, shadow):
    _with_device(shadow)
    await _setup(hass, config_entry)
    state = hass.states.get(OFFSET)
    assert state.state == "-3.0"
    assert state.attributes["unit_of_measurement"] == "°C"
    assert state.attributes["min"] == -10
    assert state.attributes["max"] == 10
    assert state.attributes["step"] == 0.5
    assert er.async_get(hass).async_get(OFFSET).entity_category is EntityCategory.CONFIG

    # changed from the app: followed on the next refresh
    shadow["state"]["desired"]["DRk_X_temperatureSensorOffset"] = 15
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert hass.states.get(OFFSET).state == "1.5"


async def test_set_value_writes_tenths(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow)
    await _setup(hass, config_entry)

    sent = await _set(hass, -2.5)
    assert sent["state"]["desired"]["DRk_X_temperatureSensorOffset"] == -25
    assert sent["clientId"].startswith("app-")
    assert hass.states.get(OFFSET).state == "-2.5"

    # the shadow still says -30 for a moment: not reverted during the settle time
    coordinator = hass.data["irsap_ha"][config_entry.entry_id]["coordinator"]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(OFFSET).state == "-2.5"


async def test_value_rounded_to_half_degree(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow)
    await _setup(hass, config_entry)
    sent = await _set(hass, 1.3)
    assert sent["state"]["desired"]["DRk_X_temperatureSensorOffset"] == 15


async def test_not_created_without_the_setting(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    shadow["state"]["desired"].update({"GkV_PLD": "PTO", "GkV_MID": "DRk"})
    await _setup(hass, config_entry)
    assert hass.states.get(OFFSET) is None


async def test_unavailable_when_offline(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow, PTO_STA=2)
    await _setup(hass, config_entry)
    assert hass.states.get(OFFSET).state == "-3.0"
    shadow["state"]["desired"]["PTO_STA"] = 1
    coordinator = hass.data["irsap_ha"][config_entry.entry_id]["coordinator"]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(OFFSET).state == STATE_UNAVAILABLE


async def test_write_failure_raises(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow)
    await _setup(hass, config_entry)
    with (
        patch("custom_components.irsap_ha.api.async_update_shadow", return_value=False),
        pytest.raises(HomeAssistantError),
    ):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": OFFSET, "value": 2}, blocking=True
        )
    assert hass.states.get(OFFSET).state == "-3.0"
