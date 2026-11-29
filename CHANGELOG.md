# Changelog

## 0.4.0 - 2026-11-29
First public release (renamed from the internal "tvcontrol" prototype).
- Panasonic VIERA (incl. 2018+ encrypted models, PIN pairing), Philips JointSpace v5/v6 (PIN pairing, Ambilight), Samsung Tizen (token pairing, UPnP volume)
- Samsung The Frame: Art Mode on/off, full power-off via long press, `mode_num` status (0 off / 1 art / 2 TV)
- HTTP API for Loxone Virtual Outputs, Virtual HTTP Input templates, MQTT status + commands
- Web UI: discovery, pairing, command tester, per-TV command reference, log
- Paths derived from LoxBerry environment (no hard-coded `/opt/loxberry`), Python 3.9+ (Debian bullseye) supported
