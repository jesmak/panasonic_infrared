# Panasonic Infrared

Home Assistant integration that controls an older Panasonic air-to-air heat pump through an infrared emitter, as its
remote does.

[![GitHub Release][releases-shield]][releases] [![GitHub Release Date][release-date-shield]][releases] [![Downloads][downloads-shield]][releases] [![Marketplace][marketplace-shield]][marketplace] [![License][license-shield]](LICENSE)

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/jesmak/panasonic_infrared/main/docs/images/heat-pump-dark.png">
    <img
      src="https://raw.githubusercontent.com/jesmak/panasonic_infrared/main/docs/images/heat-pump-light.png"
      width="500"
      alt="A heat pump heating to 21 degrees, with its modes, fan speed and air directions, and buttons for Powerful and Quiet"
    />
  </picture>
</p>

## What is it?

Many Panasonic heat pumps have no network connection, only an infrared remote. This integration sends the same messages
as the remote through any infrared emitter Home Assistant knows, such as a Broadlink remote or an ESPHome device. The
heat pump becomes a climate entity with its modes, temperature, fan speeds and both air directions, and the remote's
Powerful and Quiet buttons become buttons in Home Assistant.

The messages differ a little between Panasonic's series. The integration knows seven [message formats](#message-formats).
With an infrared receiver in Home Assistant, it recognises the right one from a press of the remote and can learn a new
one. Without a receiver, you choose the format by the heat pump's series. Some Panasonic remotes use altogether different
messages, and they don't work with this integration.

The integration is unofficial and not affiliated with or endorsed by Panasonic.

## Installation

You need Home Assistant 2026.11 or newer, and an infrared emitter in it with a clear view of the indoor unit.

### With the Marketplace

1. Open Settings › Marketplace, choose Add from link and paste `https://github.com/jesmak/panasonic_infrared`
2. Open Panasonic Infrared in the Marketplace and choose Install
3. Restart Home Assistant
4. Add the integration in Settings › Devices & services

### Manual

1. Download the source code from the latest release
2. Copy the `custom_components/panasonic_infrared` folder to your Home Assistant installation's
   `config/custom_components` folder
3. Restart Home Assistant
4. Add the integration in Settings › Devices & services

## Settings

Each heat pump is an entry of its own, with an emitter of its own. The same settings are behind **Reconfigure** in the
entry's menu afterwards.

| Name               | Type   | Description                                                                              | Default  |
| ------------------ | ------ | ---------------------------------------------------------------------------------------- | -------- |
| Infrared emitter   | entity | The device that sends the remote's messages to the heat pump                             | required |
| Temperature sensor | entity | A sensor in the same room, shown as the current temperature. The heat pump sends nothing |          |

The next step finds the message format, in one of three ways.

- **Recognise from one press.** You change the temperature once with the remote, and the integration recognises the
  format if it is a known one. This is the easiest way.
- **Choose the series.** For when nothing in Home Assistant can receive the remote. If your series isn't in the list or
  doesn't work, try the others, as several series share a format.
- **Teach from the remote.** For an unknown format. The integration asks for six to nine presses, one at a time, and
  checks after each that only the right setting changed.

Recognising and teaching need the heat pump's remote and an infrared receiver in Home Assistant, such as an ESPHome device
with one. The heat pump obeys those presses as usual if it sees the remote. A Broadlink remote can only send, as Home
Assistant has no receiver for it.

## Tested heat pumps

| Indoor unit | Remote   | Format |
| ----------- | -------- | ------ |
| CS-E9EKEB   | A75C2807 | EKE    |

**Does yours work? Tell about it.** Fill in the
[heat pump report](https://github.com/jesmak/panasonic_infrared/issues/new?template=heat_pump.yml), and it is added to the
list. The form asks for a text from Home Assistant. Choose **Reconfigure** in the heat pump's menu, continue to the next
step and choose **Tell that the heat pump works**. The text has the format and, if you taught it, the remote's messages,
but nothing about you or your home. The same form is for a taught format, which can then be added for everyone, and for a
remote that couldn't be taught.

## Message formats

| Format | Left and right air direction | Also reported for    |
| ------ | ---------------------------- | -------------------- |
| DKE    | yes                          | CS-E7PKR, CS-E12QKEW |
| EKE    | yes                          |                      |
| JKE    | no                           | CS-YW9MKD            |
| LKE    | no                           |                      |
| NKE    | no                           |                      |
| PKE    | no                           | CS-NE9PKE            |
| RKR    | yes                          | CS-Z9RKR, CS-Z24RKR  |

The formats are named by series. Only EKE is tested with this integration. The others come from
[infrared-protocols](https://github.com/home-assistant-libs/infrared-protocols), the library Home Assistant itself uses,
and so does the model CS-NE9PKE. The other models are from
[IRremoteESP8266](https://github.com/crankyoldgit/IRremoteESP8266)'s list. The messages of Powerful and Quiet are the same
for every format here, and tested only with EKE, so the two buttons may do nothing on other heat pumps.

The CKP series is missing, as its remote only toggles the power, so Home Assistant couldn't be sure to turn the heat pump
off.

## The heat pump

The climate entity has these settings.

| Setting                  | Values                                                        |
| ------------------------ | ------------------------------------------------------------- |
| Mode                     | `off`, `heat_cool` (the remote's Auto), `heat`, `cool`, `dry` |
| Temperature              | 16 to 30 °C, in whole degrees                                 |
| Fan mode                 | `auto`, `low`, `medium_low`, `medium`, `medium_high`, `high`  |
| Swing mode (up and down) | `auto`, `highest`, `high`, `middle`, `low`, `lowest`          |
| Horizontal swing mode    | `auto`, `far_left`, `left`, `middle`, `right`, `far_right`    |

The horizontal swing mode is there only when the message format has it.

Left and right are as seen facing the heat pump.

**Home Assistant shows what it last sent.** The heat pump never answers, so a change made with its own remote isn't
seen, and neither is a message that didn't reach it. Every message carries all the settings, so the next change made in
Home Assistant puts everything right again.

While the heat pump is off, a new temperature, fan speed or direction is kept and sent when it is started. A restart of
Home Assistant sends nothing.

### Powerful and Quiet

The two buttons do what the remote's buttons do. The same message turns the function on and off, so Home Assistant can't
know which one a press did. That is why they are buttons and not switches.

## Examples

### Heat the guest room when it gets cold

```yaml
triggers:
    - trigger: numeric_state
      entity_id: sensor.guest_room_temperature
      below: 16
      for: "00:10:00"
actions:
    - action: climate.set_temperature
      target:
          entity_id: climate.guest_room_heat_pump
      data:
          hvac_mode: heat
          temperature: 19
```

## Upgrading from 1.0

A format can no longer be recognised or taught with a Broadlink remote, only with an infrared receiver. A heat pump that is
already added works as before, a taught format included, and a Broadlink remote still sends its messages.

## Translating

The texts are in `custom_components/panasonic_infrared/translations/`, a file per language. To add a language, copy
`en.json`, name it by the language's code and translate the values. A translation needs every key that `en.json` has.

| Language | State      |
| -------- | ---------- |
| English  | Up to date |
| Finnish  | Up to date |

## Development

Requires Python 3.14.

```
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
.venv/bin/ruff check .
```

| Path                           | What it contains                                       |
| ------------------------------ | ------------------------------------------------------ |
| `__init__.py`                  | Setup                                                  |
| `config_flow.py`               | Adding a heat pump, its settings and format            |
| `protocol.py`                  | The remote's messages, their formats and their pulses  |
| `teaching.py`                  | Recognising or learning a format from presses          |
| `receiving.py`                 | Receiving a press                                      |
| `diagnostics.py`               | The format and what was taught                         |
| `entity.py`                    | What the entities share                                |
| `climate.py`                   | The heat pump, and remembering its state over restarts |
| `button.py`                    | Powerful and Quiet                                     |
| `translations/<language>.json` | Home Assistant UI texts                                |

The tests compare the messages with ones captured from a real remote.

## Contributing

Pull requests are welcome. Open them against the `dev` branch, where the work for the next release is collected.
`main` holds the latest release and moves only when a new one is made, so this README always describes the released
version.

## Support

Hey dude! Help me out for a couple of :beers: or a :coffee:!

<a href="https://www.buymeacoffee.com/jesmak"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-black.png" height="40" alt="Buy me a coffee"></a>

## Thanks

To [IRremoteESP8266](https://github.com/crankyoldgit/IRremoteESP8266), whose documentation of Panasonic's messages told
the values of the air directions, and to Home Assistant's
[infrared-protocols](https://github.com/home-assistant-libs/infrared-protocols), where the other formats come from.

## License

MIT, see [LICENSE](LICENSE).

[releases-shield]: https://img.shields.io/github/release/jesmak/panasonic_infrared.svg?style=for-the-badge
[release-date-shield]: https://img.shields.io/github/release-date/jesmak/panasonic_infrared?style=for-the-badge
[releases]: https://github.com/jesmak/panasonic_infrared/releases
[downloads-shield]: https://img.shields.io/github/downloads/jesmak/panasonic_infrared/total.svg?style=for-the-badge
[marketplace-shield]: https://img.shields.io/badge/Marketplace-Custom-orange.svg?style=for-the-badge
[marketplace]: https://my.home-assistant.io/redirect/marketplace_repository/?owner=jesmak&repository=panasonic_infrared&category=integration
[license-shield]: https://img.shields.io/github/license/jesmak/panasonic_infrared.svg?style=for-the-badge
