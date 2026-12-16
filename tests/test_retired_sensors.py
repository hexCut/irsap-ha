"""Read-only Child lock, Standby and Open window enabled sensors (#70)."""

import logging

from homeassistant.helpers import entity_registry as er

from custom_components.irsap_ha.const import DOMAIN

RETIRED = {
    "env-1_PTO_lock": "bagno_child_lock_status",
    "env-1_PTO_standby": "bagno_standby_status",
    "env-1_PTO_openwindow_enabled": "bagno_open_window_enabled",
}


async def test_retired_sensors_removed_from_registry(
    hass, config_entry, mock_login, mock_get_shadow, shadow, caplog
):
    """Sensors left by an older version are deleted at setup, and not created
    again; the switches that replace them stay."""
    shadow["state"]["desired"].update(
        {"GkV_PLD": "PTO", "GkV_MID": "DRk", "DRk_X_lock": 0, "DRk_X_standby": 0}
    )
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for unique_id, object_id in RETIRED.items():
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            unique_id,
            config_entry=config_entry,
            suggested_object_id=object_id,
        )

    caplog.set_level(logging.INFO, logger="custom_components.irsap_ha")
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    for unique_id, object_id in RETIRED.items():
        assert registry.async_get_entity_id("sensor", DOMAIN, unique_id) is None
        assert hass.states.get(f"sensor.{object_id}") is None
        assert (
            f"Removing sensor.{object_id}: replaced by a switch in 1.7" in caplog.text
        )
    assert hass.states.get("switch.bagno_child_lock") is not None
    assert hass.states.get("switch.bagno_standby") is not None
    assert hass.states.get("sensor.bagno_ip_address") is not None
