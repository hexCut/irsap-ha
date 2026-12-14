"""Repairs for problems the user has to act on (#63).

They replace the persistent notification about a missing temperature: one
issue per problem and radiator, translated, removed by itself when the
problem is over. None of them is fixable from Home Assistant: they say what
is wrong and what to check.

- ``radiator_offline``: the IRSAP cloud reports the radiator as disconnected
  (``<zone>_STA`` = 1, no power or Wi-Fi). The time shown is the radiator's
  last write (``_LUP``): it reports only every few minutes, so it went
  offline after that, not at that time.
- ``radiator_error``: the radiator is connected but its device reports
  errors in ``_ERR``.
- ``missing_temperature``: the radiator is connected but hasn't reported the
  room temperature for several updates in a row.
- ``cloud_unreachable``: the IRSAP cloud hasn't answered for several updates
  in a row (one timeout doesn't count).
"""

from datetime import datetime
import logging

from homeassistant.core import callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .ids import zone_key, zone_names
from .shadow import device_values, zone_offline

_LOGGER = logging.getLogger(__name__)

# Updates in a row without a temperature before raising the issue
MISSING_TEMPERATURE_AFTER = 3
# Failed updates in a row before raising the cloud issue (~5 min at the
# default 60 s interval)
CLOUD_UNREACHABLE_AFTER = 5

UNKNOWN = "—"


def _format_time(value):
    """Local date and time for a datetime or an ISO string from the shadow."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return UNKNOWN
    if not isinstance(value, datetime):
        return UNKNOWN
    return dt_util.as_local(value).strftime("%Y-%m-%d %H:%M")


def _error_codes(errors):
    if not isinstance(errors, list):
        return []
    return [
        str(error.get("code", error)) if isinstance(error, dict) else str(error)
        for error in errors
    ]


class RadiatorIssues:
    """Keep each radiator's issues in step with the shadow."""

    def __init__(self, hass, coordinator):
        self._hass = hass
        self._coordinator = coordinator
        self._env_id = coordinator.envID
        # issue_id -> placeholders, for the issues raised by this instance
        self._active = {}
        # zone -> updates in a row without a temperature
        self._missing = {}
        # zone -> first update without a temperature
        self._missing_since = {}
        # zone -> last temperature reported, in °C
        self._last_temperature = {}

    def _issue_id(self, kind, zone):
        return f"{kind}_{zone_key(self._env_id, zone)}"

    def _raise(self, kind, zone, placeholders):
        issue_id = self._issue_id(kind, zone)
        if self._active.get(issue_id) == placeholders:
            return
        if issue_id not in self._active:
            _LOGGER.info(f"Raising repair {issue_id}: {placeholders}")
        self._active[issue_id] = placeholders
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=kind,
            translation_placeholders=placeholders,
        )

    def _clear(self, kind, zone):
        issue_id = self._issue_id(kind, zone)
        if self._active.pop(issue_id, None) is not None:
            _LOGGER.info(f"Repair {issue_id} solved")
            ir.async_delete_issue(self._hass, DOMAIN, issue_id)

    @callback
    def async_update(self):
        """Coordinator listener: check every radiator in the last shadow."""
        # A failed update keeps the previous shadow: nothing new to check
        if not self._coordinator.last_update_success:
            return
        desired = self._coordinator.desired
        for zone, name in zone_names(desired).items():
            self._check_zone(desired, zone, name)

    def _check_zone(self, desired, zone, name):
        device = device_values(desired, zone, {"errors": "_ERR", "last_update": "_LUP"})
        tmp = desired.get(f"{zone}_TMP")
        if isinstance(tmp, (int, float)) and not isinstance(tmp, bool):
            self._last_temperature[zone] = tmp / 10

        if zone_offline(desired, zone):
            # The other problems follow from this one: no temperature, and
            # NoCommunicationError in _ERR
            self._raise(
                "radiator_offline",
                zone,
                {"name": name, "last_seen": _format_time(device.get("last_update"))},
            )
            self._clear("radiator_error", zone)
            self._clear("missing_temperature", zone)
            self._missing.pop(zone, None)
            self._missing_since.pop(zone, None)
            return
        self._clear("radiator_offline", zone)

        codes = _error_codes(device.get("errors"))
        if codes:
            self._raise(
                "radiator_error", zone, {"name": name, "errors": ", ".join(codes)}
            )
        else:
            self._clear("radiator_error", zone)

        if tmp is None:
            self._missing[zone] = self._missing.get(zone, 0) + 1
            self._missing_since.setdefault(zone, dt_util.now())
            _LOGGER.debug(
                f"Temperature is None for {name} ({self._missing[zone]} updates in a row)"
            )
            if self._missing[zone] >= MISSING_TEMPERATURE_AFTER:
                last = self._last_temperature.get(zone)
                self._raise(
                    "missing_temperature",
                    zone,
                    {
                        "name": name,
                        "since": _format_time(self._missing_since[zone]),
                        "temperature": UNKNOWN if last is None else f"{last} °C",
                    },
                )
        else:
            self._missing.pop(zone, None)
            self._missing_since.pop(zone, None)
            self._clear("missing_temperature", zone)

    @callback
    def async_clear_all(self):
        """Remove the issues raised by this instance (entry unloaded)."""
        for issue_id in self._active:
            ir.async_delete_issue(self._hass, DOMAIN, issue_id)
        self._active.clear()


def cloud_issue_id(env_id):
    return f"cloud_unreachable_{env_id}"


@callback
def async_raise_cloud_unreachable(hass, env_id, home, since):
    ir.async_create_issue(
        hass,
        DOMAIN,
        cloud_issue_id(env_id),
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key="cloud_unreachable",
        translation_placeholders={"home": home, "since": _format_time(since)},
    )


@callback
def async_clear_cloud_unreachable(hass, env_id):
    ir.async_delete_issue(hass, DOMAIN, cloud_issue_id(env_id))
