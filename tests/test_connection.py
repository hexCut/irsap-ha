"""Radiator offline (#63): Connection sensor and unavailable entities."""

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import STATE_UNAVAILABLE, EntityCategory
from homeassistant.helpers import entity_registry as er

CONNECTION = "sensor.bagno_connection"
# One entity per platform, plus a radiator sensor
RADIATOR_ENTITIES = (
    "climate.bagno",
    "light.bagno_led",
    "switch.bagno_child_lock",
    "button.bagno_identify",
    "sensor.bagno_ip_address",
)


def _with_device(shadow, **values):
    shadow["state"]["desired"].update(
        {
            "PTO_STA": 2,
            "GkV_PLD": "PTO",
            "GkV_MID": "DRk",
            "DRk_STA": 2,
            "DRk_ERR": [],
            "DRk_LUP": "2026-11-11T14:47:00.000Z",
            "DRk_X_lock": 0,
            "DRk_X_identify": 0,
            **values,
        }
    )


def _go_offline(shadow):
    """What the IRSAP cloud writes ~20 s after the radiator loses power."""
    shadow["state"]["desired"].update(
        {
            "PTO_STA": 1,
            "DRk_STA": 1,
            "DRk_ERR": [{"code": "NoCommunicationError"}],
            "DRk_SLV": -1,
            "PTO_TMP": None,
        }
    )


async def _setup(hass, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _refresh(hass, entry):
    coordinator = hass.data["irsap_ha"][entry.entry_id]["coordinator"]
    await coordinator.async_refresh()
    await hass.async_block_till_done()


async def test_connection_sensor(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow)
    await _setup(hass, config_entry)

    state = hass.states.get(CONNECTION)
    assert state.state == "connected"
    assert state.attributes["device_class"] == SensorDeviceClass.ENUM
    assert state.attributes["options"] == ["connected", "disconnected"]
    assert state.attributes["errors"] == []
    assert state.attributes["last_update"] == "2026-11-11T14:47:00.000Z"
    entry = er.async_get(hass).async_get(CONNECTION)
    assert entry.entity_category is EntityCategory.DIAGNOSTIC
    assert entry.unique_id == "env-1_PTO_connection"


async def test_offline_radiator(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow)
    await _setup(hass, config_entry)
    for entity_id in RADIATOR_ENTITIES:
        assert hass.states.get(entity_id).state != STATE_UNAVAILABLE, entity_id

    _go_offline(shadow)
    await _refresh(hass, config_entry)

    for entity_id in RADIATOR_ENTITIES:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE, entity_id
    # The Connection sensor stays available, to say why
    state = hass.states.get(CONNECTION)
    assert state.state == "disconnected"
    assert state.attributes["status_code"] == 1
    assert state.attributes["errors"] == ["NoCommunicationError"]


async def test_back_online(hass, config_entry, mock_login, mock_get_shadow, shadow):
    _with_device(shadow)
    _go_offline(shadow)
    await _setup(hass, config_entry)
    assert hass.states.get("climate.bagno").state == STATE_UNAVAILABLE

    _with_device(shadow, PTO_TMP=212)
    await _refresh(hass, config_entry)

    assert hass.states.get(CONNECTION).state == "connected"
    climate = hass.states.get("climate.bagno")
    assert climate.state == "heat"
    assert climate.attributes["current_temperature"] == 21.2


async def test_without_status(hass, config_entry, mock_login, mock_get_shadow, shadow):
    """A radiator that doesn't report _STA behaves as before: always
    available, and its Connection sensor is created disabled."""
    await _setup(hass, config_entry)

    assert hass.states.get("climate.bagno").state != STATE_UNAVAILABLE
    assert hass.states.get(CONNECTION) is None
    entry = er.async_get(hass).async_get(CONNECTION)
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_other_radiator_unaffected(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow, PTX_NAM="Cucina", PTX_STA=2, PTX_TMP=200, PTX_ENB=1)
    await _setup(hass, config_entry)

    _go_offline(shadow)
    await _refresh(hass, config_entry)

    assert hass.states.get("climate.bagno").state == STATE_UNAVAILABLE
    assert hass.states.get("climate.cucina").state != STATE_UNAVAILABLE
    assert hass.states.get("sensor.cucina_connection").state == "connected"
