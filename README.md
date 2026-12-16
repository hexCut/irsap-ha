# Home Assistant - Custom Components IRSAP Integration

[hacs]: https://github.com/hacs/integration
[githubrelease]: https://github.com/hexCut/irsap-ha/releases
[maintenancebadge]: https://img.shields.io/badge/Maintained%3F-Yes-brightgreen.svg
[maintenance]: https://github.com/hexCut/irsap-ha/graphs/commit-activity
[github issues]: https://github.com/hexCut/irsap-ha/issues

[![hacs][hacsbadge]][hacs] 

[![GitHub latest release]][githubrelease] ![GitHub Release Date] [![Maintenancebadge]][maintenance] [![GitHub issuesbadge]][github issues]

---

## Information

This custom integration for [Home Assistant](https://www.home-assistant.io) allows monitoring and controlling IRSAP radiators via AWS Cognito authentication and API requests. Radiator data is retrieved from the IRSAP API endpoint and displayed in Home Assistant as a climate entity


## Features

- **Temperature Monitoring**: Sensors display the current temperature of the installed radiators.
- **On/Off Control**: Switches allow you to turn radiators on or off directly from Home Assistant.
- **Real-time Updates**: Radiator data is updated periodically through API requests to IRSAP.

### Data Retrieved from the IRSAP API

The integration connects to the IRSAP API endpoint and retrieves a JSON payload containing various information about the radiators, including:

- **Current Temperature**: The current temperature of each radiator is displayed (normalized for Home Assistant).
- **HVAC Mode**: Switches control the on/off state of each radiator.

## Installation

Easiest install is via [HACS](https://hacs.xyz/):

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=hexCut&repository=irsap-ha&category=integration)

`HACS -> Integrations -> Explore & Add Repositories -> IRSAP NOW Integration`

OR

1. Click on HACS in the Home Assistant menu
2. Click on Add Custom Repositories
3. Add the following GitHub repo
```
https://github.com/hexCut/irsap-ha
```
4. Click on `Integrations`
5. Click the `EXPLORE & ADD REPOSITORIES` button
6. Search for `IRSAP NOW Integration`
7. Click the `INSTALL THIS REPOSITORY IN HACS` button
8. Restart Home Assistant

## Configuration

### Config flow

To configure this integration go to: `Configurations` -> `Integrations` -> `ADD INTEGRATIONS` button, search for `IRSAP NOW Integration` and configure the component.

You can also use following [My Home Assistant](http://my.home-assistant.io/) link

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=irsap-ha)

### Setup

Now the integration is added to HACS and available in the normal HA integration installation

1. In the HomeAssistant left menu, click `Configuration`
2. Click `Integrations`
3. Click `ADD INTEGRATION`
4. Type `IRSAP NOW Integration` and select it
5. Enter the details:
   1. **Username**: Your username to login via IRSAP Now App
   2. **Password**: Your password to login via IRSAP Now App

### Options

Open the integration and click `Configure` to change:

- **Username / Password**: the IRSAP Now credentials (they are checked before being saved).
- **Update interval**: how often the IRSAP cloud is read, in seconds (default `60`, range `30`-`3600`). All radiators, LEDs and diagnostic sensors share a single request per interval. Changes sent from Home Assistant are applied immediately regardless of this value.

If you prefer to drive updates yourself (e.g. from an automation calling `homeassistant.update_entity`), turn off *Enable polling for changes* in the integration's *System options*: the integration then stops its own timer, and `update_entity` on any IRSAP entity refreshes all of them.

Requires Home Assistant 2024.11.0 or newer.

### Heating activity (`hvac_action`)

Besides the mode (heat / off), each radiator reports what it is actually doing: *heating*, *idle* (setpoint reached) or *off*.

- **Radiators that report their heat call** (`<zone>_CLL`): the value is the radiator's own, read when the radiator itself wrote the cloud state last. With a single radiator in the home, the home's heat call (`E_CLL`) is used if the radiator's is missing.
- **Otherwise**, and right after a command from Home Assistant or the app until the radiator reports again, the action is *estimated* from the measured temperature and the setpoint, with the radiator's own hysteresis, read from the cloud (0.2 °C on firmware 3.22: it heats until the room is that much above the setpoint and starts again that much below it). It can differ from what the radiator is really doing.

The radiator updates its heat call within seconds, shown at the next update. It sends a new temperature reading only every few minutes (20 on firmware 3.22), so an estimated action can lag behind the real heating by that much.

### Diagnostic sensors

Each radiator also has diagnostic sensors (Wi-Fi signal, IP address, last update, hysteresis, temperature offset, open window, pilot wire, heating time and, on the models that have them, CO2, VOC and air quality). They are listed under *Diagnostic* on the device page and are refreshed with the rest of the data.

- Values have proper units: Wi-Fi in dBm, hysteresis and temperature offset in °C, open-window off time in minutes, CO2 in ppm.
- A measurement the radiator doesn't have (the cloud reports `65535` or nothing) is created **disabled**, so it doesn't clutter the UI. If the radiator later reports a real value, the sensor is enabled again automatically. A sensor you disabled yourself is never re-enabled.

### Radiator offline

When a radiator loses power or Wi-Fi, the IRSAP cloud marks it as disconnected within about 20 seconds, and keeps its last values. Then:

- Its **Connection** sensor (under *Diagnostic*) changes from *Connected* to *Disconnected*. The `errors` attribute lists what the cloud reports (e.g. `NoCommunicationError`), `last_update` when the radiator last wrote to the cloud.
- Its other entities become **unavailable**, instead of showing the last values as current. Automations that read them see `unavailable`.
- Other radiators are not affected. Everything comes back at the first update after the radiator reconnects.

Radiators that don't report their connection to the cloud (`<zone>_STA`) get the Connection sensor disabled, and their entities behave as before.

### Repairs

Problems you have to act on show up in *Settings → System → Repairs*, one entry per problem and radiator. Each entry goes away by itself when the problem is over.

- **Radiator offline**: not connected to the IRSAP cloud (see above), when it last reported, and what to check.
- **Radiator error**: the radiator is connected but reports an error; the entry shows its code.
- **Missing temperature**: the radiator is connected but hasn't reported the room temperature for 3 updates in a row. Home Assistant keeps showing the last reading.
- **IRSAP cloud not reachable**: no answer for 5 updates in a row (about 5 minutes with the default interval). A single timeout doesn't create it.

They replace the *"Device … Radiator Issue"* notification of earlier versions.

### Energy and power

Radiators that report their counters get two more sensors:

- **Energy**: the energy used by the radiator since it was made, in kWh. It can be added to the Energy dashboard under *Individual devices*.
- **Power**: the radiator's rated power while it is heating (the heat call it reports, `<zone>_CLL`, is on), `0` otherwise. It is an indication, read at each update: use Energy for consumption. A radiator that doesn't report the heat call gets this sensor disabled.

Both are **estimated by the radiator, not metered**: it counts how long the heating element has been on and multiplies by its rated power (`_X_CPW`, or `_NEP` if missing), shown as the `rated_power` attribute of the Power sensor. If the element draws more or less than its rating, the values are off in the same proportion. The time the element has been on is also available as the diagnostic sensor *Heating time*.

Tested on RE towel warmers, firmware 3.22. Owners of other models: please attach a diagnostics file (see below) to an issue, so we can check that the counters are the same.

### Radiator settings

Each radiator that reports them gets three switches, under *Configuration* on the device page:

- **Child Lock**: the radiator's +/− buttons stop working: pressing them only gives a series of beeps.
- **Standby**: the radiator is switched off to save energy (purple LED) and ignores the app and its own buttons until standby is turned off again.
- **Open Window Detection**: when the room temperature drops suddenly, the radiator switches off for 30 minutes.

It also gets a **Temperature offset** number, from −10 to +10 °C in 0.5 °C steps: a correction added to the temperature the radiator measures, for a radiator that reads too warm or too cold.

They change the same settings as the IRSAP NOW app, and changes made in the app show up in Home Assistant at the next update.

Radiators that support it also get an **Identify** button, under *Diagnostic*: the radiator's LED blinks (1 s on, 1 s off) for about 5 minutes, to tell which radiator is which.

Up to 1.6, read-only *Child Lock*, *Standby* and *Open Window Enabled* sensors showed the same settings. 1.7 removes them: an automation or dashboard that used them must use the switches instead.

The read-only *Temperature offset* sensor shows the same value as the number. It is kept in 1.7 and will be removed in 1.8: if an automation or dashboard uses it, switch it to the number.

### Renaming rooms

Radiators are identified by their room in the IRSAP cloud, not by the room's name: renaming a room in the IRSAP NOW app renames the device in Home Assistant at the next update, and keeps its entities, entity IDs, areas and settings.

Up to 1.6 they were identified by the name. The first start after updating moves the existing devices and entities to the new identifiers, keeping everything. A room renamed in the app **before** updating can't be matched any more: its old device and entities are left as they are (the log lists them) and new ones are created; remove the old ones by hand.

### Diagnostics

To report a problem, download the diagnostics file: *Settings → Devices & services → IRSAP NOW Integration → ⋮ → Download diagnostics*. It contains the integration's state and the data the IRSAP cloud reports for your radiators. Credentials, the token, your home's address and coordinates, MAC and IP addresses are removed.

## Development

```
pip install -r requirements_test.txt
pytest
```

Pull requests go against the `dev` branch. Please read [CONTRIBUTING.md](CONTRIBUTING.md) first: changes that write to the IRSAP cloud need debug logs from a real installation.

## Contributions are welcome

[!["Buy Me A Coffee"](https://www.buymeacoffee.com/assets/img/custom_images/yellow_img.png)](https://www.buymeacoffee.com/rsplab)

---

## Trademark Legal Notices

All product names, trademarks and registered trademarks in the images in this repository, are property of their respective owners.
All images in this repository are used by the author for identification purposes only.
The use of these names, trademarks and brands appearing in these image files, do not imply endorsement.

[hacs]: https://github.com/hacs/integration
[hacsbadge]: https://img.shields.io/badge/HACS-Custom-orange.svg
[github latest release]: https://img.shields.io/github/v/release/hexCut/irsap-ha
[githubrelease]: https://github.com/hexCut/irsap-ha/releases
[github release date]: https://img.shields.io/github/release-date/hexCut/irsap-ha
[maintenancebadge]: https://img.shields.io/badge/Maintained%3F-Yes-brightgreen.svg
[maintenance]: https://github.com/hexCut/irsap-ha/graphs/commit-activity
[github issuesbadge]: https://img.shields.io/github/issues/irsap-ha/issues
[github issues]: https://github.com/hexCut/irsap-ha/issues
