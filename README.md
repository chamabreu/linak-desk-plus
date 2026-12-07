# LINAK Desk Plus

A Home Assistant integration for Bluetooth standing desks with a LINAK DPG
controller, such as the **IKEA Idåsen**. It builds on the core
[IKEA Idasen Desk](https://www.home-assistant.io/integrations/idasen_desk/)
integration and adds what that one lacks: the desk's **memory positions**.

> [!WARNING]
> **This integration is AI-driven.** Its code, protocol handling and
> documentation were written by an AI assistant (Claude by Anthropic) under
> human direction, and tested on a single desk. It has not had an
> independent code review. It moves a physical desk, so keep the area around
> the desk clear and use it at your own risk.
>
> Not affiliated with, endorsed by or supported by IKEA, LINAK or the Home
> Assistant project.

## Features

- Go to any of the desk's memory positions
- Edit memory positions from Home Assistant, or save the current height to one
- Move to an exact height in cm, not only a percentage
- Real heights: the base height and the number of memory slots are read from
  the controller
- Live height updates while the desk moves
- Automatic reconnect, plus buttons to release the connection for other
  devices

## Requirements

- Home Assistant 2026.11 or newer with Bluetooth set up
- A LINAK DPG desk within reach of a Bluetooth adapter. An
  [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html)
  near the desk is the most reliable option.

## Installation

1. Open **Marketplace** → ⋮ → **Custom repositories**.
2. Add `https://github.com/chamabreu/linak-desk-plus` as type **Integration**.
3. Install **LINAK Desk Plus** and restart Home Assistant.

## Setup

1. Put the desk into pairing mode: hold the Bluetooth button on the
   controller until its light blinks.
2. Go to **Settings → Devices & services**. The desk is usually discovered
   automatically; otherwise choose **Add integration → LINAK Desk Plus**.

The desk accepts only one Bluetooth connection at a time. Remove the core
*IKEA Idasen Desk* integration for this desk, and close the *LINAK Desk
Control* app, before adding it.

## Entities

Entity IDs below use `desk` for your desk's name.

| Entity | Description |
|---|---|
| `cover.desk` | The desk as a cover. Position is a percentage of travel; open, close, stop and set position. |
| `sensor.desk_height` | Current height in cm. |
| `number.desk_target_height` | Slider; changing it moves the desk. |
| `number.desk_memory_1` … `_4` | Memory positions in cm. Changing a value writes it to the controller. |
| `button.desk_go_to_memory_1` … `_4` | Moves the desk to a memory position. |
| `button.desk_save_current_height_to_memory_1` … `_4` | Stores the current height in a memory slot. |
| `button.desk_connect` / `button.desk_disconnect` | Takes or releases the Bluetooth connection. |

The cover entity also exposes `height_cm`, `min_height_cm`, `max_height_cm`
and `memory_N_cm` as attributes.

## Actions

All actions target the desk's cover entity.

| Action | Fields |
|---|---|
| `linak_desk_plus.move_to_height` | `height`: target height in cm |
| `linak_desk_plus.goto_memory` | `slot`: memory slot, 1–4 |
| `linak_desk_plus.save_memory` | `slot`: memory slot, 1–4; `height` (optional): height in cm, defaults to the current height |

```yaml
action: linak_desk_plus.goto_memory
target:
  entity_id: cover.desk
data:
  slot: 2
```

## Known limitations

- Writing memory positions has been tested less than reading and moving.
  After every write the integration reads the slot back and reports an
  error if the desk did not store the value.
- Home Assistant chooses the Bluetooth adapter. A local adapter that hears
  the desk but cannot hold a connection may cost a failed attempt (about
  20 seconds) before a proxy is used.
- The travel range is assumed to be 650 mm (Idåsen); the controller does not
  report its upper limit.

## Troubleshooting

**The desk cannot be added or keeps disconnecting.** Make sure no other
device (phone app, computer, the core integration) is connected to it, put it
into pairing mode, and keep it within range of a Bluetooth proxy.

**Debug logging.** Every message exchanged with the controller is logged:

```yaml
logger:
  logs:
    custom_components.linak_desk_plus: debug
```

## How it works

Heights are exchanged in tenths of a millimetre above the desk's base
height.

| Characteristic | Purpose |
|---|---|
| `99fa0002` | Commands: wake up (`FE 00`), stop (`FF 00`) |
| `99fa0011` | DPG: read with `7F <cmd> 00`, write with `7F <cmd> 80 <data>`; the reply `01 <len> <data>` arrives as a notification |
| `99fa0021` | Height and speed (`<Hh`); notifies while moving |
| `99fa0031` | Reference input: target height (`<H`) |

DPG commands used: `0x80` capabilities (`byte0 & 7` = number of memory
slots), `0x81` base height, `0x86` user ID, `0x89`–`0x8C` memory positions
1–4. Going to a memory position is not a controller command: the slot is
read, then the desk is driven there through the reference input.

## Development

Development happens on a self-hosted Forgejo instance; this GitHub repository is
a mirror (`.forgejo/workflows/mirror-github.yaml`), so please open issues
here rather than pull requests.

To release, bump `version` in `custom_components/linak_desk_plus/manifest.json`,
commit, then tag `vX.Y.Z` with the same version and push the tag. The
workflow mirrors the tag and creates the GitHub release that the Marketplace
offers as an update.

## Credits

- The core Home Assistant
  [`idasen_desk`](https://github.com/home-assistant/core/tree/dev/homeassistant/components/idasen_desk)
  integration and the [`idasen`](https://github.com/newAM/idasen) library,
  whose structure and movement logic this integration follows.
- [`linak-controller`](https://github.com/rhyst/linak-controller), for the
  DPG protocol details.

## License

[Apache License 2.0](LICENSE). Parts are derived from Home Assistant core
(Apache-2.0) and the `idasen` library (MIT); see [NOTICE](NOTICE).
