"""Radiator settings exposed as numbers: temperature offset.

Verified on a real radiator (fw 3.22): the radiator accepts the offset from
the cloud and rewrites the shadow itself within seconds, keeping the value.
The IRSAP NOW app offers −10 to +10 °C in 0.5 °C steps.
"""

import logging
import time

from homeassistant.components.number import NumberEntity
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import async_write_device_setting, serialize_writes
from .const import DOMAIN, WRITE_SETTLE_TIME
from .entity import OfflineUnavailableMixin
from .hvac_action import written_by_device
from .ids import device_identifier, unique_id
from .shadow import device_key

_LOGGER = logging.getLogger(__name__)

OFFSET_SUFFIX = "_X_temperatureSensorOffset"
OFFSET_SCALE = 10  # the shadow stores tenths of a degree


async def async_setup_entry(hass, config_entry, async_add_entities):
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]
    desired = coordinator.desired

    entities = []
    for key, name in desired.items():
        if not key.endswith("_NAM") or key.startswith("E_"):
            continue
        zone = key[: -len("_NAM")]
        # Only radiators that report the setting
        if device_key(desired, zone, OFFSET_SUFFIX) is None:
            continue
        entities.append(TemperatureOffsetNumber(coordinator, name, zone))
    async_add_entities(entities)


class TemperatureOffsetNumber(OfflineUnavailableMixin, CoordinatorEntity, NumberEntity):
    """Correction added to the temperature the radiator measures."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_has_entity_name = True
    _attr_translation_key = "temperature_offset"
    _attr_icon = "mdi:thermometer"
    # A temperature difference: no device class, so HA doesn't convert it
    # as if it were an absolute temperature (same as the sensor)
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = -10.0
    _attr_native_max_value = 10.0
    _attr_native_step = 0.5

    def __init__(self, coordinator, serial, zone):
        super().__init__(coordinator)
        self._zone = zone
        self._log_name = f"{serial} temperature offset"
        self._attr_unique_id = unique_id(
            coordinator.envID, zone, "temperature_offset_number"
        )
        self._attr_native_value = self._read(coordinator.desired)
        # After a command the shadow can still be the old one for a moment
        self._ignore_updates_until = 0.0

    @property
    def _availability_zone(self):
        return self._zone

    @property
    def device_info(self):
        return {"identifiers": {device_identifier(self.coordinator.envID, self._zone)}}

    def _read(self, desired):
        key = device_key(desired, self._zone, OFFSET_SUFFIX)
        value = desired.get(key) if key else None
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return None
        return value / OFFSET_SCALE

    @callback
    def _handle_coordinator_update(self) -> None:
        if time.monotonic() < self._ignore_updates_until:
            return
        desired = self.coordinator.desired
        self._attr_native_value = self._read(desired)
        key = device_key(desired, self._zone, OFFSET_SUFFIX)
        _LOGGER.debug(
            f"{self._log_name}: {key}={desired.get(key) if key else None} "
            f"written_by="
            f"{'device' if written_by_device(self.coordinator.data) else 'app'}"
        )
        self.async_write_ha_state()

    @serialize_writes
    async def async_set_native_value(self, value: float) -> None:
        # Nearest 0.5 °C, in tenths: 0.5 °C steps as in the app
        raw = round(value * 2) * 5
        await async_write_device_setting(
            self.hass,
            self.coordinator.envID,
            self._zone,
            OFFSET_SUFFIX,
            raw,
            self._log_name,
        )
        self._attr_native_value = raw / OFFSET_SCALE
        self._ignore_updates_until = time.monotonic() + WRITE_SETTLE_TIME
        self.async_write_ha_state()
