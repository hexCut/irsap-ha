"""Helpers to navigate the IRSAP shadow."""


def linked_device(desired_payload, zone):
    """Prefix of the device serving a zone, or None.

    Zone values (name, temperature, setpoint, `_ENB`, `_AIQ`) live under the
    zone's prefix, device values (MAC, firmware, Wi-Fi, IP, hysteresis…) under
    the device's. The shadow links them through a group whose ``_PLD`` is the
    zone and ``_MID`` the device, e.g. ``GkV_PLD = "PcC"``, ``GkV_MID = "DRk"``.
    """
    for key, value in desired_payload.items():
        if key.endswith("_PLD") and value == zone:
            device = desired_payload.get(f"{key[: -len('_PLD')]}_MID")
            if isinstance(device, str) and device:
                return device
    return None


def device_key(desired, zone, suffix):
    """Shadow key holding a device setting for a zone, or None.

    Follows the zone -> device link; without it, falls back to the only key
    with that suffix when the home has a single one.
    """
    device = linked_device(desired, zone)
    if device is not None and f"{device}{suffix}" in desired:
        return f"{device}{suffix}"
    keys = [key for key in desired if key.endswith(suffix)]
    return keys[0] if len(keys) == 1 else None


def device_values(desired_payload, zone, fields):
    """Read device fields for a zone through its linked device.

    ``fields`` maps the name used by the integration to the key suffix, e.g.
    ``{"firmware": "_FWV"}``. Returns only the fields present under the linked
    device; an empty dict when the zone has no linked device, so callers keep
    their previous values.
    """
    device = linked_device(desired_payload, zone)
    if device is None:
        return {}
    return {
        name: desired_payload[f"{device}{suffix}"]
        for name, suffix in fields.items()
        if f"{device}{suffix}" in desired_payload
    }


# `<zone>_STA` values seen on a radiator (RE, fw 3.22, issue #63): 2 while it
# is connected to the IRSAP cloud, 1 when it has lost power or Wi-Fi. The
# cloud writes 1 itself within about 20 s, and 2 again when the radiator
# reconnects.
STATUS_CONNECTED = 2
STATUS_DISCONNECTED = 1


def zone_offline(desired, zone):
    """True when the IRSAP cloud reports the zone's radiator as disconnected.

    Only ``<zone>_STA == 1`` counts: a zone without ``_STA``, or with another
    value, is not treated as offline.
    """
    return desired.get(f"{zone}_STA") == STATUS_DISCONNECTED
