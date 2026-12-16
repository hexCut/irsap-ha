"""Behaviour shared by the entities of a radiator."""

from .shadow import zone_offline


class OfflineUnavailableMixin:
    """Make the entity unavailable while its radiator is offline (#63).

    When a radiator loses power or Wi-Fi the IRSAP cloud keeps its last
    values and sets ``<zone>_STA`` to 1: the entity then shows as unavailable
    instead of showing those values as current. Put it before
    ``CoordinatorEntity`` in the bases. An entity that must stay available,
    like the Connection sensor, sets ``_available_when_offline``.
    """

    _available_when_offline = False

    @property
    def _availability_zone(self):
        """Shadow prefix of the entity's zone (e.g. ``PTO``)."""
        return self._radiator["zone"]

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        if self._available_when_offline:
            return True
        return not zone_offline(self.coordinator.desired, self._availability_zone)
