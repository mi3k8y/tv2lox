# TV2Lox

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-jan__hajek-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/jan_hajek)

A [LoxBerry](https://wiki.loxberry.de) plugin ([LoxWiki page](https://wiki.loxberry.de/plugins/tv2lox/start)) that connects **Panasonic**, **Philips** and **Samsung** smart TVs to a **Loxone Miniserver** – local network only, no cloud.

| Brand | Protocol | Pairing | Status | Control |
|---|---|---|---|---|
| Panasonic VIERA (2012+, encrypted 2018+) | SOAP :55000 | PIN on TV | online, power, volume, mute | power, volume, mute, keys, HDMI 1–4 / TV, apps |
| Philips (JointSpace API v5/v6 – Android/Google TV, Saphi) | HTTPS :1926 / HTTP :1925 | PIN on TV | online, power, volume, mute, Ambilight, current app | power, volume, mute, keys, apps, Ambilight on/off/style/colour |
| Samsung Tizen (2016+) | WebSocket :8002/:8001, REST, UPnP | “Allow” prompt on TV | online, power, volume, mute | power, volume (UPnP), mute, keys, HDMI, apps |
| Samsung **The Frame** | + Art Mode API | | + `artmode`, `mode_num` (0 off / 1 art / 2 TV) | + Art Mode on/off, full power-off (long press) |

Tested with Panasonic TX-55GZ950E, Philips 75PML9506/12 and Samsung QE43LS03A (The Frame 2021).

## Features
- TV discovery in the local network, pairing from the web UI
- **HTTP API** for Loxone Virtual Outputs (`GET /api/cmd/<tv>/<command>/<value>`) + downloadable Virtual Output / Virtual HTTP Input templates
- **MQTT** status topics and commands via the LoxBerry MQTT Gateway
- Per-TV command reference (commands, values, key lists, Ambilight styles, MQTT topics) and a command tester
- Wake-on-LAN, optional API key

## Requirements
- LoxBerry 3.0 or newer (Python 3.9+), MQTT Gateway recommended
- TVs with fixed IP addresses in the same subnet as LoxBerry

## Installation
1. LoxBerry → **Plugin Management** → install the ZIP from the [latest release](https://github.com/mi3k8y/tv2lox/releases/latest) (or “Install from URL”). The installer creates a Python virtualenv – the first install takes a few minutes on a Raspberry Pi.
2. Open the plugin → **Search TVs** → check name / MAC → **Save**.
3. Switch the TV on and press **Pair**: enter the PIN shown on the TV (Panasonic, Philips) or accept the prompt (Samsung).

### Coming from "TV Control"?
Install TV2Lox **before** uninstalling the old TV Control plugin: the installer imports all TVs, settings and pairing keys, keeps the old MQTT topic (Loxone stays unchanged) and stops the old service. Then uninstall TV Control.

### TV settings
- **Panasonic**: Network → TV Remote App Settings → enable; enable networked standby / “Power on by apps”; keep DMR (renderer) enabled – the plugin reads volume and power state from it.
- **Philips**: enable “Switch on with Wi-Fi (WoWLAN)” to wake the TV from deep standby.
- **Samsung**: General → External Device Manager → Device Connection Manager → allow access; enable “Power On with Mobile” for Wake-on-LAN. Samsung refuses WebSocket connections across subnets/VLANs.

## Loxone
### Commands – Virtual HTTP Output
Address `http://<loxberry>:8077`, commands (GET):

| Command | Example |
|---|---|
| power on/off/toggle | `/api/cmd/<id>/power/on` |
| volume 0–100 % (analog) | `/api/cmd/<id>/volume/<v>` |
| volume ± | `/api/cmd/<id>/volume_up`, `/volume_down` |
| mute | `/api/cmd/<id>/mute/on\|off\|toggle` |
| input | `/api/cmd/<id>/input/hdmi1` … `hdmi4`, `tv` (Panasonic, Samsung) |
| app | `/api/cmd/<id>/app/Netflix` |
| key | `/api/cmd/<id>/key/<KEY>` (Panasonic `NRC_…` or shortcuts, Philips `Home`…, Samsung `KEY_…`) |
| Ambilight (Philips) | `/ambilight/on\|off`, `/ambilight_style/FOLLOW_VIDEO:STANDARD`, `/ambilight_color/<v>` (Loxone RGB, `#ff8800`, `255,136,0`) |
| Art Mode (The Frame) | `/api/cmd/<id>/art/on\|off` – `art/on` wakes the TV (Wake-on-LAN, waits for port 8002) and shows art; `art/off` blanks the screen (long press) or switches to the TV picture (setting); `power/off` = always full power-off |

The complete list per TV is in the plugin (**Command reference**) and as JSON at `/api/commands/<id>`.

**Answer at once.** A command is only accepted and answered immediately with `{"ok":true,"queued":true}`; the TV is
handled in the background and commands for one TV run one after another. This is what a Loxone Virtual Output needs:
it waits only a few seconds for the answer, while waking a TV can take 20-60 s (before 0.5.3 Loxone reported the output
as "Device Offline"). A command that fails later is reported in the TV status (`last_error`, MQTT topic `error`).
Append `?wait=1` if a script needs the result: the answer then waits for the TV and carries the result or the error
(HTTP 400, or 409 when pairing is required).

### Status
- **MQTT**: `tv2lox/<id>/online|power|volume|mute|paired|ambilight|app|artmode|mode_num|error` (0/1, %). Subscribe `tv2lox/+/+` in the MQTT Gateway. Full JSON: `tv2lox/json/<id>`.
- **Without MQTT**: Virtual HTTP Input on `http://<loxberry>:8077/api/tv/<id>` (template in the plugin) or a single value as text: `/api/tv/<id>/power`.
- **MQTT commands**: `tv2lox/<id>/cmd/<command>` with the value as payload, or `tv2lox/<id>/cmd` with `{"command":"volume","value":20}`.

## Limitations
- Philips JointSpace cannot switch HDMI inputs – use the `Source` key or apps.
- Waking a TV from deep standby needs Wake-on-LAN (MAC) and the corresponding TV setting.
- Philips fixed Ambilight colour is experimental (model dependent); Samsung absolute volume uses UPnP and may not work on every model.
- Samsung Art Mode API availability depends on firmware (missing in some 2022–2023 firmwares) – the plugin falls back to a short Power key press.
- The Frame has no "screen off, network on" state: Samsung only offers Art ↔ TV (short press) and full power-off (long press). `art/off` therefore powers the Frame off and `art/on` wakes it with Wake-on-LAN – set the MAC address and enable "Power On with Mobile" on the TV.

## Development
`tests/test_integration.py` runs the service against emulated Panasonic / Philips / Samsung (incl. The Frame) TVs and an MQTT broker (see `.github/workflows/test.yml`). `./build.sh` builds the plugin ZIP; publishing a GitHub release (tag `vX.Y.Z`) attaches the built ZIP automatically.

## Disclaimer
Unofficial community project, **not affiliated with, endorsed by or supported by Panasonic, Philips/TP Vision or Samsung**. It uses local, partly undocumented TV interfaces that may change with firmware updates. Trademarks belong to their owners. Use at your own risk.

## Credits
Uses [panasonic-viera](https://github.com/florianholzapfel/panasonic-viera), [samsungtvws](https://github.com/xchwarze/samsung-tv-ws-api) and [paho-mqtt](https://github.com/eclipse/paho.mqtt.python); Philips pairing follows the community-documented JointSpace v6 protocol ([pylips](https://github.com/eslavnov/pylips), [ha-philipsjs](https://github.com/danielperna84/ha-philipsjs)).

## Support the project
If the plugin saves you time, you can [buy me a coffee](https://buymeacoffee.com/jan_hajek).

## License
MIT, see [LICENSE](LICENSE).
