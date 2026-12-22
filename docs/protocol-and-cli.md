# Altice Amplify Protocol Reference & `amplifyctl` CLI Guide

This document summarizes the local control and Wi-Fi provisioning protocol reverse-engineered from `com.alticeusa.amplify.apk` (v1.3.0.6, `versionCode=31`) and documents how to use `amplifyctl`.

> **See also:** [provisioning-lockout-report.md](provisioning-lockout-report.md) for packet-capture evidence and diagnostic logs covering the backend servers (`pod.bpe.ott.alticeusa.net:443` and `pod.alticeplatform.com:443`), strict TLS validation (`fatal unknown_ca`), and the setup-mode audio gate.

## 1. Transport, Certificate & Discovery

| Property | Value | Source |
| --- | --- | --- |
| Protocol | JSON-RPC 2.0 over Secure WebSocket (`wss://`) | `WebSocketController.java:36-71` |
| WebSocket path | `/ws-proxy/` | `WebSocketController.java:237` |
| SoftAP SSID prefix | `amplify` | `PodConstant.java:25` |
| SoftAP endpoint | `wss://192.168.99.45:12345/ws-proxy/` | `WebSocketController.java:36` |
| LAN discovery | mDNS / DNS-SD `_wss._tcp.` containing `amplify` | `NSDHelper.java:14-73` |
| Upgrade auth header | `Authorization: Basic YWRtaW46YWRtaW4=` (`admin:admin`) | `WebSocketController.java:69` |
| Bundled CA cert | `assets/icepony.cer` (Sagemcom Broadband SAS, CN=ISS, valid Jul 27 2018 – Apr 22 2021) | `assets/icepony.cer` |
| Keepalive ping interval | 10 seconds | `HttpUtils.java:202` |

Because the bundled Sagemcom certificate expired on **April 22, 2021**, standard TLS clients reject the speaker's certificate unless configured to skip expiry/hostname validation on the local link. `amplifyctl` disables expiry/hostname validation by default for local speaker connections and supports `--pin-sha256 <fingerprint>` for pinning the speaker's certificate, as well as `--strict-tls` / `--ca-file` / `--legacy-tls` (`DEFAULT:@SECLEVEL=1`).

## 2. JSON-RPC 2.0 Envelope

Requests (`PodCommandBean.java`):
```json
{
  "jsonrpc": "2.0",
  "id": 1003,
  "method": "network.information"
}
```
Include `"params"` when sending arguments. Responses and notifications follow `PodWSMsgBean.java` (`result` / `error` for responses; `method` + `params` for server-pushed notifications).

## 3. Complete Method & Notification Catalog

All methods below are defined in `SocketCommand.java` and `WebSocketController.java:309-311`.

| ID | Method | Kind | UI Exposed | Description |
| ---: | --- | --- | --- | --- |
| 1001 | `network.getWirelessScanResult` | request | yes | Scan nearby Wi-Fi networks (`ssid`, `bssid`, `secured`, `quality`, `status`) |
| 1002 | `network.getWirelessProfiles` | request | no | List stored Wi-Fi profiles on the speaker |
| 1003 | `network.information` | request | yes | Interface (`address`, `netmask`, `gateway`, `dns`, `hwaddress`), wireless, `internet` |
| 1004 | `network.setWirelessProfile` | request | yes | Configure & join Wi-Fi (`{"ssid", "bssid", "key", "security"}`) |
| 1005 | `network.enableWirelessProfile` | request | no | Enable a stored Wi-Fi profile |
| 1006 | `network.forgetWirelessProfile` | request | no | Delete a stored Wi-Fi profile |
| 1234 | `device.reset` | request | no | Selective reset (`{"all": bool, "network": bool, "bluetooth": bool}`) |
| 2001 | `device.information` | request | yes | `id`, `name`, `friendlyName`, `serialNumber`, `provisionState` |
| 2002 | `device.version` | request | yes | `api`, `audio`, `boot`, `firmware` |
| 2003 | `device.updateInformation` | request | yes | Firmware upgrade status (`idle`, `Downloading firmware`, `flashed`, etc.) |
| 2004 | `device.upgrade` | request | no | Trigger firmware upgrade check/install |
| 2005 | `device.reboot` | request | yes | Reboot the speaker |
| 2006 | `device.system` | request | no | Query system diagnostics/state |
| 3001 | `network.onWirelessStatusChanged` | notification | yes | `status`: `busy`, `connecting`, `connected`, `error` |
| 3002 | `device.onSetupStateChanged` | notification | no | Device setup state change |
| 3003 | `avs.onConnectionStateChanged` | notification | yes | Alexa (`avs`) connection state change |
| 3004 | `network.onWirelessScanResultChanged` | notification | no | Wi-Fi scan result list updated |
| 4001 | `avs.login` | request | yes | Submit Alexa LWA authorization (`client_id`, `code`, `redirect_uri`) |
| 4002 | `avs.state` | request | yes | Alexa auth & connection state |
| 4003 | `avs.logout` | request | yes | Log out of Alexa |
| 5001 | `audio.volume` | request | yes | Get volume (no params) or set (`{"speaker": 0-100, "alerts": 0-100}`) |
| 5002 | `audio.onVolumeChanged` | notification | yes | Volume changed (`speaker`) |

### Additional Methods Discovered on Live Speaker Hardware

Probing a live Amplify (`SBDV01`, firmware `3.2.107-p1`, API `1.5.1`) revealed additional local JSON-RPC 2.0 methods not listed in the Android APK:

| ID | Method | Category | Notes |
| ---: | --- | --- | --- |
| 2007 | `device.setup` | Device | Valid `state` enum: `started`, `connected`, `stopped` (firmware rejects `started` → `stopped`/`connected` with `-1001 Invalid state transition`) |
| 2008 | `device.properties` | Device | Standby/analytics settings (`{"lowEnergyDelay": 60, "analytics": true}`) |
| 4004 | `avs.settings` | Alexa / AVS | Language settings (e.g. `{"language": "en-US"}`) |
| 4005 | `avs.properties` | Alexa / AVS | Alexa properties (e.g. `{"language": "en-US"}`) |
| 5003 | `audio.source` | Audio | Active input source (`none`, `streaming`, `linein`, `spdifin`, `wireless`) |
| 5004 | `audio.mute` | Audio | Mute state (`{"enabled": false}`) |
| 5005 | `audio.capabilities` | Audio | Supported `sources` (`none`, `streaming`, `linein`, `spdifin`, `wireless`) and `presets` (`TV Movies`, `Music Punchy`, `Music Punchy/Fidelity`, `Music Fidelity`, `TV Speech Mode`, `TV Sports Mode`) |
| 5006 | `audio.properties` | Audio | Audio modes & Devialet sound presets (`{"hoh": false, "nightMode": false, "kidMode": false, "preset": {"music": "Music Punchy", "tv": "TV Movies"}}`) |
| 6001 | `voice.state` | Voice | Live assistant activity (`{"speaking": false, "listening": false}`) |
| 6002 | `voice.properties` | Voice | Mic privacy / voice notifications (`{"privacy": true, "notification": true}`) |
| 7001 | `bluetooth.state` | Bluetooth | Radio/discoverability (`{"enabled": true, "visible": false}`) |
| 7002 | `bluetooth.information` | Bluetooth | Bluetooth hardware address (`hwaddress`) |
| 7003 | `bluetooth.devices` | Bluetooth | Paired/known Bluetooth devices |
| 8001 | `player.state` | Player | Playback state (`{"state": "stopped"}`) |
| 8002 | `player.metadata` | Player | Current track metadata |
| 8003 | `player.play` | Player | Start/resume playback |
| 8004 | `player.pause` | Player | Pause playback |
| 8005 | `player.next` | Player | Next track |
| 8006 | `player.previous` | Player | Previous track |
| 8007 | `player.position` | Player | Current playback position (`{"position": 0}`) |
| 9001 | `group.state` | Group | Group/multiroom state (`single`, backend status) |
| 9002 | `group.properties` | Group | Multiroom latency correction (`{"correction": false, "latency": 80}`) |

## 4. Using `amplifyctl`

`amplifyctl` requires **no third-party Python packages** (Python 3.10+ standard library only) and uses macOS `dns-sd` (or Linux `avahi-browse`) for mDNS discovery and `openssl` (when present) for certificate display.

Run via either `python3 -m amplifyctl` or `./amplifyctl-cli`.

### SoftAP Setup Flow
1. Put the speaker into setup mode and join its open `amplify*` Wi-Fi network.
2. Run guided setup:
   ```sh
   python3 -m amplifyctl --softap setup
   ```
   This connects to `wss://192.168.99.45:12345/ws-proxy/`, records the speaker's `hwaddress`, scans nearby Wi-Fi networks, submits `network.setWirelessProfile`, watches `network.onWirelessStatusChanged`, and then waits for you to switch back to your home Wi-Fi to rediscover the speaker via mDNS `_wss._tcp.`.

### Discovery & LAN Control

mDNS discovery is automatic by default for `shell` and LAN commands (falling back to SoftAP if no speaker is found), and connection flags (`--discover`, `--softap`, `--host`, `--uri`, `--json`, etc.) may be placed before or after any subcommand:

```sh
# Discover speakers on your LAN
python3 -m amplifyctl discover

# Auto-discover and query info / version / network / volume
python3 -m amplifyctl info
python3 -m amplifyctl version
python3 -m amplifyctl net
python3 -m amplifyctl volume
python3 -m amplifyctl volume 35

# Inspect the speaker's TLS certificate & SHA-256 fingerprint
python3 -m amplifyctl cert

# Pin that fingerprint on subsequent calls
python3 -m amplifyctl --pin-sha256 "<SHA256-FINGERPRINT>" info

# Or target a specific speaker explicitly (useful with multiple speakers or across VLANs)
python3 -m amplifyctl --host <speaker-ip> info
```

### Interactive Shell & Undocumented Feature Exploration
```sh
python3 -m amplifyctl shell            # Auto-discovers on LAN (falls back to SoftAP)
python3 -m amplifyctl --softap shell   # Connect directly to SoftAP setup address
```
Inside the shell:
- `methods` — list all known methods and flag which ones are unused in the app UI
- `system` — query `device.system`
- `wifi profiles` — list stored Wi-Fi profiles (`network.getWirelessProfiles`)
- `rpc-wizard [filter]` — interactive menu wizard covering all known speaker JSON-RPC commands (grouped by category with guided field prompts, choices, secret masking, and confirmation prompts)
- `rpc <method> [json_params]` — send any raw JSON-RPC 2.0 request and inspect the JSON response
- `events on|off` — toggle live printing of server-pushed notifications
- `reset --network` / `reset --bluetooth` / `reset --all` — send `device.reset` (prompts for confirmation)

For one-shot raw RPC or event streaming:
```sh
python3 -m amplifyctl rpc device.system
python3 -m amplifyctl watch
```
