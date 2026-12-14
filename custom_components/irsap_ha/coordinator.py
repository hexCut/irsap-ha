"""Shared data update coordinator for the IRSAP integration."""

from datetime import timedelta
import logging

from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import async_fetch_shadow
from .auth import IrsapAuthError
from .const import CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN
from .issues import (
    CLOUD_UNREACHABLE_AFTER,
    async_clear_cloud_unreachable,
    async_raise_cloud_unreachable,
)

_LOGGER = logging.getLogger(__name__)


def get_scan_interval(config_entry) -> timedelta:
    """Return the update interval chosen in the integration options."""
    seconds = config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    return timedelta(seconds=int(seconds))


class IrsapCoordinator(DataUpdateCoordinator):
    """Fetch the environment shadow once per interval for all entities.

    ``data`` is the decoded GetShadow payload; every climate and light entity
    reads its own device from ``data["state"]["desired"]``. When the
    integration's "Enable polling for changes" system option is off, Home
    Assistant does not schedule refreshes and ``homeassistant.update_entity``
    triggers one instead.
    """

    def __init__(self, hass, config_entry):
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=get_scan_interval(config_entry),
        )
        self.envID = config_entry.data["envID"]
        # Failed updates in a row, and when the first one failed: the
        # "cloud unreachable" repair is raised only after several (#63)
        self._failures = 0
        self._failing_since = None

    async def _async_update_data(self):
        try:
            _token, payload = await async_fetch_shadow(self.hass, self.envID)
        except IrsapAuthError as err:
            # Home Assistant shows a "Re-authenticate" notification
            raise ConfigEntryAuthFailed(str(err)) from err
        if payload is None:
            self._failures += 1
            if self._failing_since is None:
                self._failing_since = dt_util.now()
            if self._failures == CLOUD_UNREACHABLE_AFTER:
                _LOGGER.warning(
                    f"IRSAP cloud unreachable for {self._failures} updates in a row"
                )
                async_raise_cloud_unreachable(
                    self.hass,
                    self.envID,
                    self.desired.get("E_NAM") or self.config_entry.title,
                    self._failing_since,
                )
            raise UpdateFailed("Unable to retrieve data from the IRSAP cloud")
        if self._failures >= CLOUD_UNREACHABLE_AFTER:
            _LOGGER.info("IRSAP cloud reachable again")
            async_clear_cloud_unreachable(self.hass, self.envID)
        self._failures = 0
        self._failing_since = None
        return payload

    @property
    def desired(self):
        """The ``state.desired`` part of the last payload."""
        return (self.data or {}).get("state", {}).get("desired", {})
