# LINAK Desk Plus

Home Assistant integration for LINAK Bluetooth desks (IKEA Idåsen and other
desks with a LINAK DPG controller). It is based on the core `idasen_desk`
integration and adds what that one is missing: the desk's **memory positions**.

## Features

| Entity | What it does |
|---|---|
| `cover.<desk>` | The desk as a cover (position = % of travel); open/close/stop/set position |
| `sensor.<desk>_height` | Current height in cm |
| `number.<desk>_target_height` | Slider; setting it moves the desk |
| `number.<desk>_memory_1…4` | Memory positions stored in the controller; editing one writes it to the desk |
| `button.<desk>_go_to_memory_1…4` | Move to a memory position |
| `button.<desk>_save_current_height_to_memory_1…4` | Store the current height in a slot |
| `button.<desk>_connect` / `_disconnect` | Hold or release the Bluetooth connection (the desk accepts only one) |

The number of memory slots and the desk's real base height are read from the
controller; all heights are absolute (cm), not percentages.

### Actions

All target the desk's cover entity.

```yaml
action: linak_desk_plus.move_to_height
target: { entity_id: cover.desk_0016 }
data: { height: 110 }        # cm

action: linak_desk_plus.goto_memory
target: { entity_id: cover.desk_0016 }
data: { slot: 2 }

action: linak_desk_plus.save_memory
target: { entity_id: cover.desk_0016 }
data: { slot: 1, height: 74.5 }   # height optional, default: current height
```

## Installation

Home Assistant **Marketplace** → ⋮ → *Custom repositories* → add this
repository (type *Integration*) → install *LINAK Desk Plus* → restart Home
Assistant.

Then put the desk into pairing mode (hold the Bluetooth button on the
controller until it blinks) and add it under *Settings → Devices & services*;
it is usually discovered automatically.

Do not run the core *IKEA Idasen Desk* integration for the same desk at the
same time: the desk accepts a single connection, the same goes for the LINAK
Desk Control phone app.

## Bluetooth

An ESPHome Bluetooth proxy near the desk is the most reliable way to connect.
Home Assistant picks the adapter itself; a local adapter that hears the desk
well but cannot hold a connection may cost a failed attempt (~20 s) before the
proxy is used.

## Protocol notes

Heights travel in tenths of a millimetre above the base height.

| Characteristic | Use |
|---|---|
| `99fa0002` | commands (wake up `FE 00`, stop `FF 00`) |
| `99fa0011` | DPG: read `7F <cmd> 00`, write `7F <cmd> 80 <data>`, reply `01 <len> <data>` by notification |
| `99fa0021` | height + speed (`<Hh`), notifies while moving |
| `99fa0031` | reference input: target height (`<H`) |

DPG commands: `0x80` capabilities (`byte0 & 7` = memory slots), `0x81` base
offset, `0x86` user id, `0x89`–`0x8C` memory positions 1–4 (`01 <uint16 LE> …`).
"Go to memory" is not a controller command: the slot is read and the desk is
driven there through the reference input.

Debug logging shows every DPG exchange:

```yaml
logger:
  logs:
    custom_components.linak_desk_plus: debug
```

## Development

Forgejo is the source of truth; `.forgejo/workflows/mirror-github.yaml`
mirrors every branch and tag to GitHub, where the Marketplace picks up
releases. Release: bump `version` in `manifest.json`, commit, tag `vX.Y.Z`
(same version) and push the tag; the workflow creates the GitHub release.
