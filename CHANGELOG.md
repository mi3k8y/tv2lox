# Changelog

## 0.5.0 - 2026-11-30
Samsung The Frame: reliable Art Mode.
- `art/on` wakes a TV in standby or deep sleep: Wake-on-LAN (repeated, broadcast + unicast), waits up to `wake_timeout` (20 s) until port 8002 and the REST API answer, then switches to Art Mode; from the normal TV picture it switches straight to Art. One retry after `art_retry_delay` (5 s); the error is reported in `last_error` / MQTT `error`.
- `art/off` (new setting `frame_art_off`): `off` (default) blanks the screen with a long Power press - the only dark state The Frame offers; `art/on` wakes it again. `tv` leaves Art Mode to the TV picture.
- `power/off` is always the full power-off (long press) and no longer calls the Art API (fixes "set_artmode failed: Websocket Time out").
- `power/on` also wakes the Frame from deep sleep and leaves Art Mode.
- Art channel: one persistent connection with websocket keep-alive pings, timeout raised to 15 s (`art_timeout`).
- Status: `artmode` 0/1 and `power` = 1 only in TV mode; a TV is reported offline / Art status dropped only after 3 consecutive failed queries.
- Samsung remote-control socket is reopened after 30 s idle (TVs silently drop idle sockets).
- Wake-on-LAN also sent unicast to the TV's IP; configurable `wol_port`.
- Removed `frame_off_mode` (replaced by `frame_art_off`).

## 0.4.0 - 2026-11-29
First public release (renamed from the internal "tvcontrol" prototype).
- Panasonic VIERA (incl. 2018+ encrypted models, PIN pairing), Philips JointSpace v5/v6 (PIN pairing, Ambilight), Samsung Tizen (token pairing, UPnP volume)
- Samsung The Frame: Art Mode on/off, full power-off via long press, `mode_num` status (0 off / 1 art / 2 TV)
- HTTP API for Loxone Virtual Outputs, Virtual HTTP Input templates, MQTT status + commands
- Web UI: discovery, pairing, command tester, per-TV command reference, log
- Paths derived from LoxBerry environment (no hard-coded `/opt/loxberry`), Python 3.9+ (Debian bullseye) supported
