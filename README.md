# Terneo Thermostat
[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/custom-components/hacs)

Home Assistant integration for [terneo](https://terneo.ua/) Wi-Fi thermostats, using their
local network API. No cloud account needed.

It implements the [official local API](https://github.com/my-terneo/terneo-api): parameters,
telemetry, schedule and device discovery.

## Before you start: allow local control (`bLc`)

From firmware 2.3 on, thermostats ship with changes over the local network **blocked**. Home Assistant
can read the thermostat but anything you change is silently ignored.

To allow it, set the menu item **`bLc`** to **`oFF`** on the thermostat:

* 3+ button models (ax, sx, …): press the middle **≡** button repeatedly until `bLc` appears, then
  use **+**/**–** to select `oFF`.
* 2 button models: hold the menu button until `bLc` appears, release, select `oFF`.

`bLc` values: `oFF` – no block, `cLd` – block cloud changes, `LAn` – block local network changes
(factory default), `on` – buttons only. A factory reset may restore `LAn`.

If the block is on, the integration shows a repair notice in Settings → Repairs.

## Installation

* HACS: add this repository as a custom repository (category *Integration*), install
  **Terneo Thermostat**, restart Home Assistant.
* Manual: copy `custom_components/terneo` into your `custom_components` folder and restart.

Then go to **Settings → Devices & services → Add integration → Terneo Thermostat**. Thermostats on
your network are found automatically (they announce themselves on UDP port 23500 a few times a
minute); you can also enter the IP address. The serial number is read from the device.

### Upgrading from 1.x (YAML)

Your existing `climate: - platform: terneo` entries are imported automatically on the first start,
keeping their entity ids. After that, remove them from `configuration.yaml` (a repair notice reminds
you) and restart.

## What you get

All entities are created only if your model reports the corresponding value, so a model without an
air sensor won't get air entities.

| Platform | Entities |
|---|---|
| Climate | Off / manual (heat, or cool in cooling mode) / schedule (auto); target temperature, using the device's step and limits. Current temperature is floor or air depending on the control type. The weekly schedule is in the `schedule` attribute. |
| Sensor | Floor and air temperature, operating mode (schedule / manual / away / temporary), network block state; diagnostics: internal and controller temperature, Wi-Fi signal, last restart reason, schedule period |
| Binary sensor | Heating relay, floor limit active, preheating, open window detected; problems: floor/air sensor disconnected or shorted, internal overheat, clock, overheat protection, mains zero crossing; local control blocked |
| Switch | Power, child lock, preheat, open window detection, night brightness, cooling mode, inverted relay (NC), block cloud control |
| Number | Hysteresis, floor/air sensor correction, min/max floor and air temperature, extended mode floor limits, away temperatures, display brightness, proportional mode on-time, connected load power |
| Select | Floor sensor type (4.7–47 kΩ), control by floor / air / air with floor limits |
| Time | Night brightness start/end |
| Date/time | Away period start/end |

The local network block (`bLc` = `LAn`) is shown but deliberately not switchable: turning it on would
lock Home Assistant out.

Setting a temperature switches the thermostat to manual mode but does **not** turn it on, so it can't
undo an automation that switched it off.

### Services

* `terneo.get_schedule` – returns the weekly schedule.
* `terneo.set_schedule` – replaces the schedule of one or more days:

```yaml
action: terneo.set_schedule
data:
  entity_id: climate.bathroom_floor
  day: [mon, tue, wed, thu, fri]
  periods:
    - time: "06:00"
      temperature: 28
    - time: "09:00"
      temperature: 22
    - time: "18:00"
      temperature: 28
    - time: "23:00"
      temperature: 22
```

## Notes

* Firmware 2.x reports temperatures as whole degrees; newer firmware (for example sx 24.x) uses
  tenths. The integration follows the data type each device reports.
* The device is polled every 30 seconds, never faster than one request per second.
* If a thermostat gets a new IP address (e.g. after a power cut), the integration finds it again from
  its broadcast.
* Translations: English, Ukrainian.
