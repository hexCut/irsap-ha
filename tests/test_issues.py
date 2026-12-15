"""Repairs (#63): offline radiator, errors, missing temperature, cloud."""

from homeassistant.components import persistent_notification
from homeassistant.helpers import issue_registry as ir

DOMAIN = "irsap_ha"
OFFLINE = "radiator_offline_env-1_PTO"
ERROR = "radiator_error_env-1_PTO"
MISSING = "missing_temperature_env-1_PTO"
CLOUD = "cloud_unreachable_env-1"


def _with_device(shadow, **values):
    shadow["state"]["desired"].update(
        {
            "PTO_STA": 2,
            "GkV_PLD": "PTO",
            "GkV_MID": "DRk",
            "DRk_STA": 2,
            "DRk_ERR": [],
            "DRk_LUP": "2026-11-11T14:47:00.000Z",
            **values,
        }
    )


def _go_offline(shadow):
    shadow["state"]["desired"].update(
        {
            "PTO_STA": 1,
            "DRk_STA": 1,
            "DRk_ERR": [{"code": "NoCommunicationError"}],
            "PTO_TMP": None,
        }
    )


async def _setup(hass, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _refresh(hass, entry, times=1):
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    for _ in range(times):
        await coordinator.async_refresh()
        await hass.async_block_till_done()


def _issue(hass, issue_id):
    return ir.async_get(hass).async_get_issue(DOMAIN, issue_id)


async def test_offline_radiator(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow)
    await _setup(hass, config_entry)
    assert _issue(hass, OFFLINE) is None

    _go_offline(shadow)
    await _refresh(hass, config_entry, times=3)

    issue = _issue(hass, OFFLINE)
    assert issue.translation_key == "radiator_offline"
    assert issue.severity is ir.IssueSeverity.WARNING
    assert not issue.is_fixable
    assert issue.translation_placeholders["name"] == "Bagno"
    assert issue.translation_placeholders["last_seen"] != "—"
    # Offline explains the error and the missing temperature: no other issue
    assert _issue(hass, ERROR) is None
    assert _issue(hass, MISSING) is None

    _with_device(shadow, PTO_TMP=212)
    await _refresh(hass, config_entry)
    assert _issue(hass, OFFLINE) is None


async def test_error_while_online(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow, DRk_ERR=[{"code": "SensorError"}])
    await _setup(hass, config_entry)

    issue = _issue(hass, ERROR)
    assert issue.translation_placeholders == {"name": "Bagno", "errors": "SensorError"}

    _with_device(shadow, DRk_ERR=[])
    await _refresh(hass, config_entry)
    assert _issue(hass, ERROR) is None


async def test_missing_temperature(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow)
    await _setup(hass, config_entry)

    shadow["state"]["desired"]["PTO_TMP"] = None
    await _refresh(hass, config_entry, times=2)
    assert _issue(hass, MISSING) is None
    await _refresh(hass, config_entry)

    issue = _issue(hass, MISSING)
    assert issue.translation_placeholders["name"] == "Bagno"
    assert issue.translation_placeholders["temperature"] == "21.5 °C"
    # The climate entity keeps the last reading
    assert hass.states.get("climate.bagno").attributes["current_temperature"] == 21.5
    # Replaces the persistent notification
    assert not persistent_notification._async_get_or_create_notifications(hass)

    shadow["state"]["desired"]["PTO_TMP"] = 210
    await _refresh(hass, config_entry)
    assert _issue(hass, MISSING) is None


async def test_cloud_unreachable(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    await _setup(hass, config_entry)

    good = mock_get_shadow.side_effect

    async def fail(hass_, token, envID):
        return None

    mock_get_shadow.side_effect = fail
    await _refresh(hass, config_entry, times=4)
    assert _issue(hass, CLOUD) is None
    await _refresh(hass, config_entry)

    issue = _issue(hass, CLOUD)
    assert issue.severity is ir.IssueSeverity.ERROR
    assert issue.translation_placeholders["home"] == "Casa"

    mock_get_shadow.side_effect = good
    await _refresh(hass, config_entry)
    assert _issue(hass, CLOUD) is None


async def test_unload_removes_issues(
    hass, config_entry, mock_login, mock_get_shadow, shadow
):
    _with_device(shadow)
    _go_offline(shadow)
    await _setup(hass, config_entry)
    assert _issue(hass, OFFLINE) is not None

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, OFFLINE) is None
