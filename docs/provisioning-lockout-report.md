# Altice Amplify (`SBDV01`) Cloud Provisioning Lockout — Technical Report & Diagnostic Logs

**Date of Testing:** December 20, 2026  
**Scope:** Interoperability and failure analysis of **three** outright-purchased Altice Amplify smart speaker units (`SBDV01`): **Unit #1** (working unit on V3 firmware `3.2.107-p1` that locked itself out and spoke the account error message on its own, reset only afterward trying to recover it), **Unit #2** (working unit on V3 firmware `3.2.107-p1` for over a year that entered `"bricked"` shortly after an ordinary restart, then required a forced reset), and **Unit #3** (healthy control baseline still running original V1 firmware `1.12.6.6-s0`).  
**Note on Redaction:** Personal identifiers (Wi-Fi SSIDs, router BSSIDs, exact unit MAC suffixes, full serial numbers, personal Bluetooth device names and MAC addresses, private LAN IP addresses, local hostnames, and local filesystem paths) have been redacted. All vendor hostnames, public IPs, firmware versions, certificates, error codes, and packet-level behaviors are preserved verbatim.

---

## 1. Executive Summary

Altice Amplify smart speakers (Sagemcom `SBDV01`, engineered with Devialet acoustics) purchased outright are disabled from normal operation by Altice's backend provisioning state. Crucially, testing of **two separate working units** bought from different sellers demonstrates that **both locked themselves out on their own**, without being reset, modified, or reconfigured first:

- **Unit #1 (self-locked, then reset for recovery):** While working normally, Unit #1 announced aloud *"There seems to be a problem with your account. Please contact your local customer service center."* and repeated it on button presses. Only afterward was it factory-reset in an attempt to recover it; since then it cannot pass audio—**not even from offline, physically wired Optical (S/PDIF) or line-in inputs**—because setup cannot finish (`provisionState: "unknown"`, `device.setup: {"state": "started"}`).
- **Unit #2 (working >1 yr, self-locked on reboot):** Even a speaker that worked normally for over a year, had already completed setup (`device.setup: {"state": "stopped"}`), carried loaded audio DSP firmware (`audio: "1.1.4"`), remained **actively connected to Amazon Alexa** (`avs.state: connected / refreshed`), and retained **7 previously paired Bluetooth devices** explicitly reported **`provisionState: "bricked"`** shortly after an ordinary hardware reboot while stuck at `upgrade: "Checking for update"`, then entered an unresponsive soft-brick state where it would not power on (no rail state/load change on the external power supply brick) until a **forced reset** rebooted it straight into the same unrecoverable setup/provisioning loop as Unit #1. A live post-reset capture confirmed all saved configuration was wiped (`provisionState`: `"bricked"` → `"unknown"`, `device.setup`: `"stopped"` → `"started"`, Alexa `disconnected / uninitialized`, `bluetooth.devices: []`, while `audio: "1.1.4"` remained and `upgrade` stayed stuck at `"Checking for update"`). Even with its Bluetooth radio enabled (`bluetooth.state.enabled: true`) and placed in discoverable mode, **nearby Bluetooth devices cannot find or pair with the speaker** while trapped in setup mode—leaving Optical S/PDIF, analog line-in, and Bluetooth playback all unusable.
- **Unit #3 (control baseline — original V1 firmware `1.12.6.6-s0`):** A third outright-purchased `SBDV01` unit still running original V1 firmware (`1.12.6.6-s0`, boot `2.1.2`, API `1.1.0`, audio `0.3.7`, serving the original 2018–2021 cert matching `assets/icepony.cer`) has **no `provisionState` field at all** in `device.information`. Offline (`internet: false`, `wireless.status: "error"`), it actively played wired analog audio (`audio.source: "linein"`, volume `80`) with `1,197,208` seconds (~13.9 days) of continuous uptime even while `device.setup` was `"started"` and `upgrade` was `"Checking for update"`. Subsequently, **after a hardware reboot (`uptime: 1011s`) and joining a non-Optimum cellular hotspot (`internet: true`)**, Unit #3 **spoke setup complete aloud and cleanly transitioned `device.setup` from `"started"` to `"stopped"`**—even though `upgrade` remained `"Checking for update"`—preserving Amazon Alexa (`avs.state: connected / refreshed`), Bluetooth pairings, and `linein` audio with zero bricking. This proves both that the `"provisionState"` lockout and offline mute gate were **added later via firmware update (`3.2.107-p1`)** and that Sagemcom's own V1 firmware already completes setup cleanly without a working Altice provisioning/update server.

> **Note on Inference vs. Observation:** The most likely explanation is that the speakers check in with Altice's server, receive no answer, and lock themselves. Because the exact moment either speaker transitioned was not captured, this is presented as an inference rather than direct proof.

Packet captures, live local JSON-RPC probing, TLS handshake logs, and static analysis of the official Android companion app establish the following chain of failure:

1. **Active lockout, soft-brick cycle, and total local playback loss on previously working units:** Unit #2 explicitly reported `"provisionState": "bricked"` (matching the literal constant `DEVICE_INFO_PROVISION_STATE_BRICKED = "bricked"` in the companion app) despite `device.setup: "stopped"`, loaded audio firmware `1.1.4`, working internet, and live Alexa LWA authentication. It subsequently entered an unresponsive soft-brick state (no power-on and no rail state transition on the external power brick), forcing a hard reset that wiped its prior configuration (`provisionState: "unknown"`, `device.setup: "started"`, Alexa `disconnected / uninitialized`, `bluetooth.devices: []`) and trapped it in the same unrecoverable setup/update loop (unreachable `pod.bpe.ott.alticeusa.net`) as Unit #1. Even with its Bluetooth radio enabled and discoverable, local Bluetooth devices cannot discover or pair with it due to the setup lockout—eliminating wired Optical, analog line-in, and Bluetooth playback alike. This rules out any claim that the outage affects only new onboarding or voluntarily factory-reset units.
2. **Software audio gate:** On Unit #1, Optical input is physically detected (`audio.source: {"type": "spdifin"}`, `audio.mute: {"enabled": false}`), and wired input audio briefly plays **whenever the speaker unmutes to announce a setup voice prompt**, immediately muting again afterward. The amplifier and S/PDIF DSP path work; firmware holds audio muted strictly because setup/provisioning has not completed (`device.setup: {"state": "started"}`, `provisionState: "unknown"`).
3. **Unreachable Altice backend:** The speaker's update and provisioning loop connects to `pod.bpe.ott.alticeusa.net` (`167.206.12.28`, Cablevision/Optimum IP space) on TCP port `443`. Every TCP `SYN` packet receives **zero response** (silently dropped—either permanently decommissioned or firewalled to active Optimum subscriber IPs).
4. **No local recovery or bypass:** The speaker's local `/ws-proxy/` JSON-RPC 2.0 API exposes no command to cancel `"Checking for update"` or exit `device.setup: "started"` (`stopped` and `connected` both return `-1001: Invalid state transition`).
5. **Strict TLS verification:** When `pod.bpe.ott.alticeusa.net` is redirected locally via `dnsmasq` to an `openssl s_server` listener, the speaker immediately terminates the TLS 1.3 handshake with **`fatal unknown_ca` (SSL alert 48)**—proving it cannot complete provisioning against a local substitute server.
6. **Secondary server remains live without unblocking setup:** A second Altice host, `pod.alticeplatform.com` (`162.216.61.42:443`), is still online with an active **Feb 27, 2026 – Feb 28, 2027** Sectigo certificate, completes TLS 1.2, and exchanges HTTP traffic—yet leaves `provisionState: "unknown"` and `device.setup: "started"`.
7. **Outdated companion app:** The official Android app (`com.alticeusa.amplify` v1.3.0.6, `versionCode=31`) still bundles an expired Sagemcom CA certificate (`assets/icepony.cer`, valid **Jul 27, 2018 – Apr 22, 2021**).

---

## 2. Hardware, Firmware & Software Tested

| Component | Unit #1 (Self-Locked, Then Reset) | Unit #2 (Working >1 Yr, Self-Locked on Reboot) | Unit #3 (Control — Original V1 FW) |
| --- | --- | --- | --- |
| Product | Altice Amplify smart speaker | Altice Amplify smart speaker | Altice Amplify smart speaker |
| Hardware Model / ID | Sagemcom `SBDV01` (`productID: 3K`, `usageID: 02`) | Sagemcom `SBDV01` (`productID: 3K`, `usageID: 02`) | Sagemcom `SBDV01` *(no `productID` / `usageID`)* |
| Serial Number | `OQ2130701XXXXXX` *(last 6 digits redacted)* | `OQ2202801XXXXXX` *(last 6 digits redacted)* | `OQ1921001XXXXXX` *(last 6 digits redacted)* |
| Wi-Fi MAC / Bluetooth MAC | `80:20:DA:XX:XX:XX` *(Sagemcom Broadband SAS OUI)* | `E4:C0:E2:XX:XX:XX` / BT `E4:C0:E2:XX:XX:YY` *(Sagemcom Broadband SAS OUI)* | `80:20:DA:XX:XX:XX` / BT `80:20:DA:XX:XX:YY` *(Sagemcom Broadband SAS OUI)* |
| Firmware / Boot / API | `3.2.107-p1` / `4.1.1` / `1.5.1` | `3.2.107-p1` / `4.1.1` / `1.5.1` | `1.12.6.6-s0` / `2.1.2` / `1.1.0` |
| Audio Firmware | `N/A` *(reported during `"Checking for update"`)* | `1.1.4` | `0.3.7` |
| `device.setup.state` | `"started"` | `"stopped"` *(pre-reset)* → `"started"` *(post-reset)* | `"started"` *(offline)* → **`"stopped"`** *(online post-reboot)* |
| `provisionState` | `"unknown"` | `"bricked"` *(pre-reset)* → `"unknown"` *(post-reset)* | *(field does not exist)* |
| `avs.state` (Alexa) | `disconnected` / `uninitialized` | `connected` / `refreshed` → `disconnected` / `uninitialized` | `connected` / `refreshed` |
| Paired Bluetooth Devices | `0` | `7` *(redacted)* → `0` | `2` *(redacted)* |
| Local TLS Certificate | Shared Sagemcom self-signed (`2021–2050`, serial `FDE566D95E12B816`, SHA-256 `8B:38:0B:BD:21:B6:CB:C0:51:AF:DB:EB:5C:A0:2F:AA:D4:21:0D:52:FB:F3:3F:02:44:E0:30:09:7F:E4:3C:5B`) | Identical shared certificate (`2021–2050`) | Original Sagemcom self-signed (`2018–2021`, serial `FDE566D95E12B816`, SHA-256 `47:F6:4D:8C:AF:1A:47:E5:DA:4A:FE:E7:5E:E2:C9:88:C3:72:6B:16:FC:FC:6C:D7:29:4A:60:4F:5F:81:4C:C9`, matching `assets/icepony.cer`) |
| Android Companion App | `com.alticeusa.amplify` v1.3.0.6 (`versionCode=31`) | `com.alticeusa.amplify` v1.3.0.6 (`versionCode=31`) | N/A *(queried read-only over SoftAP)* |
| Test Environment | Non-Optimum ISP; macOS Internet Sharing (`bridge100`, `192.168.234.0/24`) with `tcpdump` and Homebrew `dnsmasq` 2.93 | Non-Optimum ISP; home LAN (`_wss._tcp` mDNS discovery via `amplifyctl`) | Offline SoftAP (`192.168.99.45:12345`, `internet: false`, ~13.9 days uptime) and post-reboot non-Optimum cellular hotspot (`internet: true`, `uptime: 1011s`, Alexa `connected / refreshed`) |

---

## 3. Finding 1: Companion App Expired Certificate & Inconsistent Setup Gate

### Bundled CA Certificate (`assets/icepony.cer`)
```text
Subject: C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS
Issuer:  C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS
Validity:
    Not Before: Jul 27 11:41:36 2018 GMT
    Not After : Apr 22 11:41:36 2021 GMT
```

### Live Speaker Local TLS Certificate (`wss://<speaker-ip>:12345/ws-proxy/`)
```text
Subject: C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS
Issuer:  C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS
Validity:
    Not Before: Jan 26 09:36:07 2021 GMT
    Not After : Jan 19 09:36:07 2050 GMT
Serial: FDE566D95E12B816
```

### Why Force-Quitting the App Reaches Alexa UI & Why the Error Message Is Misleading
Static analysis of the official Android APK reveals the exact error strings from `res/values/strings.xml` (`fragment_account_contactsupport.xml`):

- `provision_contactsupport_title`: `"There seems to be a problem with your account."`
- `provision_contactsupport_subtitle`: `"Please contact your local customer service center."`

These strings explain both the misleading voice/app message and why force-quitting and reopening the app appears to bypass the update screen without enabling audio:
- `FirmwareUpdateFragment.java:116` blocks setup progression and opens `AccountContactSupportFragment` whenever `provisionState` is `"bricked"` **or** `"unknown"`. Because `"unknown"` is simply the status speakers report while Altice's server does not answer, the app blames the owner's account when the speaker simply failed to reach Altice—sending outright buyers with no Optimum account to customer service for an account they do not have.
- `SpeakerManageFragment.java:236` only blocks `"bricked"`, allowing users who restart the app to view volume and link Alexa (`avs.login`), even though the speaker firmware itself still enforces `device.setup: "started"` and keeps audio muted.
- The app sends **no** local "provisioning complete" or `device.setup` RPC command anywhere in `SetupAddingFragment.java`, `FirmwareUpdateFragment.java`, `AlexaSetupFragment.java`, or `SetupCompleteFragment.java`.

---

## 4. Finding 2: Software Audio Gate on Physical Inputs

Live telemetry captured directly from Unit #1 over `wss://<speaker-ip>:12345/ws-proxy/` *after the recovery reset following its self-lockout*, while connected to a working internet connection and an active TV Optical (TOSLINK) source:

```json
{
  "device.information": {
    "id": "SBDV01",
    "name": "amplify",
    "friendlyName": "amplify",
    "serialNumber": "OQ2130701XXXXXX",
    "provisionState": "unknown",
    "productID": "3K",
    "usageID": "02",
    "defaultLanguage": "US"
  },
  "device.updateInformation": {
    "firmware": "N/A",
    "upgrade": "Checking for update",
    "api": "N/A",
    "audio": "N/A"
  },
  "device.setup": {
    "state": "started"
  },
  "device.version": {
    "api": "1.5.1",
    "firmware": "3.2.107-p1",
    "audio": "N/A",
    "boot": "4.1.1"
  },
  "audio.source": {
    "type": "spdifin"
  },
  "audio.mute": {
    "enabled": false
  },
  "audio.volume": {
    "speaker": 100,
    "alerts": 50
  },
  "audio.capabilities": {
    "presets": [
      "TV Movies",
      "Music Punchy",
      "Music Punchy/Fidelity",
      "Music Fidelity",
      "TV Speech Mode",
      "TV Sports Mode"
    ],
    "sources": ["none", "streaming", "linein", "spdifin", "wireless"]
  },
  "bluetooth.state": {
    "enabled": true,
    "visible": false
  },
  "avs.state": {
    "type": "LWA",
    "connection": "disconnected",
    "auth": "uninitialized"
  },
  "group.state": {
    "state": "single",
    "backend": { "state": "unknown", "code": 0 }
  },
  "network.information": {
    "wireless": {
      "ssid": "<LOCAL-HOTSPOT-SSID>",
      "bssid": "<ROUTER-BSSID>",
      "secured": true,
      "band": "5GHz",
      "channel": 40,
      "quality": 60,
      "security": [{ "auth": "wpa2-psk", "encryption": ["ccmp"] }],
      "status": "connected"
    },
    "interface": {
      "address": "192.168.234.12",
      "netmask": "255.255.255.0",
      "gateway": "192.168.234.1",
      "hwaddress": "80:20:DA:XX:XX:XX",
      "dns": ["8.8.8.8", "8.8.4.4", "192.168.234.1"]
    },
    "internet": true
  },
  "device.system": {
    "disk": { "size": 56576, "free": 0 },
    "cpu": {
      "coreCount": 4,
      "idle": 74.197331,
      "system": 4.236656,
      "user": 21.548377,
      "iowait": 0.017636,
      "loadAverage": "2.420000 , 2.230000 , 1.330000"
    },
    "memory": {
      "total": 1010436,
      "free": 681732,
      "available": 814524,
      "cached": 99888,
      "buffers": 37632
    },
    "temperature": { "soc": 67.0, "mainBoard": 49.0 },
    "power": { "uptime": 824, "lastRebootReason": "software" }
  }
}
```

### Physical Audio Confirmation
While TV audio was actively feeding the Optical (S/PDIF) input (or a physical analog input), the speaker produced **no audio** while idle—yet **momentarily passed the incoming audio whenever it unmuted to play a setup voice announcement**, then immediately re-muted afterward. This confirms the lock is purely a software mixer gate tied to setup/provisioning state rather than a hardware defect or TV format issue.

---

## 5. Finding 3: Previously Set-Up Unit Explicitly Marked `"provisionState": "bricked"`

A second, previously configured Altice Amplify (`SBDV01`) on the same non-Optimum residential network was discovered over mDNS (`_wss._tcp`) and queried via `amplifyctl` shortly after a hardware reboot (`uptime: 114s`, `lastRebootReason: "hardware"`). Unlike Unit #1, this unit had already completed initial setup, remained signed in to Amazon Alexa, had loaded audio DSP firmware (`1.1.4`), and stored seven previously paired Bluetooth devices—yet explicitly reported **`"provisionState": "bricked"`**.

### Side-by-Side Comparison (Unit #1 vs. Unit #2)

| Field | Unit #1 (Self-Locked, Then Reset) | Unit #2 (Working >1 Yr, Self-Locked on Reboot) |
| --- | --- | --- |
| **`provisionState`** | `"unknown"` | **`"bricked"`** |
| **`device.setup.state`** | `"started"` | **`"stopped"`** (setup previously completed) |
| **`device.version.firmware` / `boot` / `api`** | `3.2.107-p1` / `4.1.1` / `1.5.1` | `3.2.107-p1` / `4.1.1` / `1.5.1` |
| **`device.version.audio`** | `"N/A"` | **`"1.1.4"`** |
| **`device.updateInformation.upgrade`** | `"Checking for update"` | `"Checking for update"` |
| **`avs.state` (Amazon Alexa)** | `disconnected` / `uninitialized` | **`connected` / `refreshed`** (`LWA`, `en-US`) |
| **`bluetooth.devices`** | `0` paired devices | **7 previously paired devices** (TVs, phones, etc.) |
| **`audio.source` / `mute` / `volume`** | `spdifin` / `false` / `speaker: 100` | `none` / `false` / `speaker: 50`, `alerts: 50` |
| **`network.information.internet`** | `true` (`status: "connected"`) | `true` (`status: "connected"`) |
| **`device.system.power`** | `uptime: 824s`, `lastRebootReason: "software"` | `uptime: 114s`, `lastRebootReason: "hardware"` |
| **Local TLS certificate** | Shared Sagemcom cert (`2021–2050`, serial `FDE566D95E12B816`) | Identical shared Sagemcom cert (`SHA-256: 8B:38:0B:…:E4:3C:5B`) |

### Companion App Correlation
In the decompiled Android APK, `PodConstant.DEVICE_INFO_PROVISION_STATE_BRICKED = "bricked"` is enforced as a hard blocker in **both** `FirmwareUpdateFragment.java:116` **and** `SpeakerManageFragment.java:236`. Consequently, even previously configured, Alexa-connected units cannot bypass the lockout through the official companion app or resume normal operation after rebooting.

### Subsequent Soft-Brick & Forced-Reset Loop
Following capture of the pre-reset dump below, Unit #2 exhibited an inescapable four-stage failure cycle:

1. **Configured unit flagged `"bricked"`:** After a hardware reboot (`uptime: 114s`), Unit #2—despite having completed setup (`device.setup: "stopped"`), loaded audio DSP firmware (`1.1.4`), active Alexa LWA authentication (`connected / refreshed`), and 7 paired Bluetooth devices—explicitly reported `"provisionState": "bricked"` while stuck at `upgrade: "Checking for update"`.
2. **Unresponsive soft-brick:** Unit #2 then entered an unresponsive state in which it would not power on at all, with no state or load transition observed on the external power supply brick's rails.
3. **Forced reset required:** Only a forced reset caused the speaker to reboot.
4. **Post-reset lockout loop:** That forced reset wiped Unit #2's saved Alexa and Bluetooth pairings and trapped it in the same unrecoverable setup/provisioning loop (`device.setup: "started"` / unreachable `pod.bpe.ott.alticeusa.net`) documented on Unit #1—confirmed directly via a live post-reset mDNS capture on the exact same unit (`OQ2202801XXXXXX`).

#### Unit #2 Before vs. After Forced Reset

| Field | Unit #2 Pre-Reset (Configured) | Unit #2 Post-Reset (Forced Reset) |
| --- | --- | --- |
| **Serial / Wi-Fi / BT MAC** | `OQ2202801XXXXXX` / `E4:C0:E2:XX:XX:XX` / `E4:C0:E2:XX:XX:YY` | Same unit (`OQ2202801XXXXXX`) |
| **`provisionState`** | **`"bricked"`** | **`"unknown"`** |
| **`device.setup.state`** | **`"stopped"`** | **`"started"`** |
| **`device.version.audio`** | `"1.1.4"` | `"1.1.4"` *(retained)* |
| **`device.updateInformation.upgrade`** | `"Checking for update"` | `"Checking for update"` |
| **`avs.state` (Amazon Alexa)** | `connected / refreshed` | **`disconnected / uninitialized`** *(wiped)* |
| **`bluetooth.devices`** | **7 paired devices** | **`[]`** *(all wiped)* |
| **`bluetooth.state`** | `{"enabled": true, "visible": false}` | `{"enabled": true, "visible": false}` *(see note below)* |
| **`network.information.internet`** | `true` (`5GHz`, channel `44`, quality `45`, `connected`) | `true` (`5GHz`, channel `64`, quality `72`, `connected`) |
| **`device.system.power`** | `uptime: 114s`, `lastRebootReason: "hardware"` | `uptime: 650s`, `lastRebootReason: "hardware"` |

#### Bluetooth Discoverability Lockout
Even though Unit #2's Bluetooth radio reports enabled (`bluetooth.state.enabled: true`, `hwaddress: E4:C0:E2:XX:XX:YY`) and is placed into discoverable/pairing mode on the device, **nearby local Bluetooth devices cannot discover or pair with the speaker** while it is trapped in `device.setup: "started"` / `upgrade: "Checking for update"`. Combined with the Optical S/PDIF and analog line-in mute gate documented on Unit #1, **all** local playback methods (Optical S/PDIF, analog line-in, and Bluetooth) are blocked by the cloud setup gate. Note also that the speaker still reports `bluetooth.state.visible: false` over RPC during the lockout.

Because even a previously working speaker that was **never voluntarily factory-reset** is forced into a reset by this soft-brick state and then permanently trapped behind the unreachable provisioning server—without even local Bluetooth fallback—the failure cycle leaves owners with no recovery path.

### Sanitized Live JSON-RPC Dump — Unit #2 (Pre-Reset)

```json
{
  "peer_cert_info": {
    "present": true,
    "sha256": "8B:38:0B:BD:21:B6:CB:C0:51:AF:DB:EB:5C:A0:2F:AA:D4:21:0D:52:FB:F3:3F:02:44:E0:30:09:7F:E4:3C:5B",
    "size_bytes": 1063,
    "subject": "C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS, emailAddress=support.iss@sagemcom.com",
    "issuer": "C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS, emailAddress=support.iss@sagemcom.com",
    "notBefore": "Jan 26 09:36:07 2021 GMT",
    "notAfter": "Jan 19 09:36:07 2050 GMT",
    "serial": "FDE566D95E12B816"
  },
  "device.information": {
    "id": "SBDV01",
    "name": "amplify",
    "friendlyName": "amplify",
    "serialNumber": "OQ2202801XXXXXX",
    "provisionState": "bricked",
    "productID": "3K",
    "usageID": "02",
    "defaultLanguage": "US"
  },
  "device.version": {
    "api": "1.5.1",
    "firmware": "3.2.107-p1",
    "audio": "1.1.4",
    "boot": "4.1.1"
  },
  "device.setup": {
    "state": "stopped"
  },
  "device.updateInformation": {
    "firmware": "N/A",
    "upgrade": "Checking for update",
    "api": "N/A",
    "audio": "N/A"
  },
  "device.system": {
    "disk": { "size": 56576, "free": 0 },
    "cpu": {
      "coreCount": 4,
      "idle": 64.974515,
      "system": 5.606729,
      "user": 29.309044,
      "iowait": 0.109712,
      "loadAverage": "1.930000 , 0.700000 , 0.260000"
    },
    "memory": {
      "total": 1010440,
      "free": 681064,
      "available": 815880,
      "cached": 101104,
      "buffers": 38332
    },
    "temperature": { "soc": 39.0, "mainBoard": 23.5 },
    "power": { "uptime": 114, "lastRebootReason": "hardware" }
  },
  "network.information": {
    "wireless": {
      "ssid": "<HOME-WIFI-SSID>",
      "bssid": "<ROUTER-BSSID>",
      "secured": true,
      "band": "5GHz",
      "channel": 44,
      "quality": 45,
      "security": [{ "auth": "wpa2-psk", "encryption": ["ccmp"] }],
      "status": "connected"
    },
    "interface": {
      "address": "<LAN-IP>",
      "netmask": "255.255.255.0",
      "gateway": "<LAN-GATEWAY>",
      "hwaddress": "E4:C0:E2:XX:XX:XX",
      "dns": ["8.8.8.8", "8.8.4.4", "<LAN-GATEWAY>"]
    },
    "internet": true
  },
  "network.getWirelessProfiles": [
    {
      "ssid": "<HOME-WIFI-SSID>",
      "bssid": "0:0:0:0:0:0",
      "secured": true,
      "connected": true
    }
  ],
  "audio.source": { "type": "none" },
  "audio.mute": { "enabled": false },
  "audio.volume": { "speaker": 50, "alerts": 50 },
  "audio.capabilities": {
    "presets": [
      "TV Movies",
      "Music Punchy",
      "Music Punchy/Fidelity",
      "Music Fidelity",
      "TV Speech Mode",
      "TV Sports Mode"
    ],
    "sources": ["none", "streaming", "linein", "spdifin", "wireless"]
  },
  "bluetooth.state": { "enabled": true, "visible": false },
  "bluetooth.information": { "hwaddress": "E4:C0:E2:XX:XX:YY" },
  "bluetooth.devices": [
    { "name": "<PAIRED-TV-1>", "hwaddress": "XX:XX:XX:XX:XX:01", "type": "audio-card", "connected": false },
    { "name": "<PAIRED-PHONE-1>", "hwaddress": "XX:XX:XX:XX:XX:02", "type": "phone", "connected": false },
    { "name": "<PAIRED-PHONE-2>", "hwaddress": "XX:XX:XX:XX:XX:03", "type": "phone", "connected": false },
    { "name": "<PAIRED-DEVICE-4>", "hwaddress": "XX:XX:XX:XX:XX:04", "type": "undefined", "connected": false },
    { "name": "<PAIRED-PHONE-3>", "hwaddress": "XX:XX:XX:XX:XX:05", "type": "phone", "connected": false },
    { "name": "<PAIRED-TV-2>", "hwaddress": "XX:XX:XX:XX:XX:06", "type": "audio-card", "connected": false },
    { "name": "<PAIRED-PHONE-4>", "hwaddress": "XX:XX:XX:XX:XX:07", "type": "phone", "connected": false }
  ],
  "player.state": { "state": "stopped" },
  "player.metadata": {},
  "player.position": { "position": 0 },
  "group.state": {
    "state": "single",
    "backend": { "state": "unknown", "code": 0 }
  },
  "avs.state": {
    "type": "LWA",
    "connection": "connected",
    "auth": "refreshed"
  },
  "avs.settings": {
    "language": "en-US"
  }
}
```

### Sanitized Live Post-Reset JSON-RPC Dump — Unit #2

Captured live over mDNS (`_wss._tcp`) after the forced reset and Wi-Fi reconnection (`uptime: 650s`, `lastRebootReason: "hardware"`):

```json
{
  "device.information": {
    "id": "SBDV01",
    "name": "amplify",
    "friendlyName": "amplify",
    "serialNumber": "OQ2202801XXXXXX",
    "provisionState": "unknown",
    "productID": "3K",
    "usageID": "02",
    "defaultLanguage": "US"
  },
  "device.version": {
    "api": "1.5.1",
    "firmware": "3.2.107-p1",
    "audio": "1.1.4",
    "boot": "4.1.1"
  },
  "device.setup": {
    "state": "started"
  },
  "device.updateInformation": {
    "firmware": "N/A",
    "upgrade": "Checking for update",
    "api": "N/A",
    "audio": "N/A"
  },
  "device.system": {
    "disk": { "size": 56576, "free": 0 },
    "cpu": {
      "coreCount": 4,
      "idle": 68.998028,
      "system": 2.704416,
      "user": 28.266851,
      "iowait": 0.030705,
      "loadAverage": "2.230000 , 2.000000 , 1.150000"
    },
    "memory": {
      "total": 1010440,
      "free": 685636,
      "available": 816884,
      "cached": 98976,
      "buffers": 37096
    },
    "temperature": { "soc": 47.0, "mainBoard": 31.0 },
    "power": { "uptime": 650, "lastRebootReason": "hardware" }
  },
  "network.information": {
    "wireless": {
      "ssid": "<HOME-WIFI-SSID>",
      "bssid": "<ROUTER-BSSID>",
      "secured": true,
      "band": "5GHz",
      "channel": 64,
      "quality": 72,
      "security": [{ "auth": "wpa2-psk", "encryption": ["ccmp"] }],
      "status": "connected"
    },
    "interface": {
      "address": "<LAN-IP>",
      "netmask": "255.255.255.0",
      "gateway": "<LAN-GATEWAY>",
      "hwaddress": "E4:C0:E2:XX:XX:XX",
      "dns": ["8.8.8.8", "8.8.4.4", "<LAN-GATEWAY>"]
    },
    "internet": true
  },
  "network.getWirelessProfiles": [
    {
      "ssid": "<HOME-WIFI-SSID>",
      "bssid": "0:0:0:0:0:0",
      "secured": true,
      "connected": true
    }
  ],
  "audio.source": { "type": "none" },
  "audio.mute": { "enabled": false },
  "audio.volume": { "speaker": 50, "alerts": 50 },
  "audio.capabilities": {
    "presets": [
      "TV Movies",
      "Music Punchy",
      "Music Punchy/Fidelity",
      "Music Fidelity",
      "TV Speech Mode",
      "TV Sports Mode"
    ],
    "sources": ["none", "streaming", "linein", "spdifin", "wireless"]
  },
  "bluetooth.state": { "enabled": true, "visible": false },
  "bluetooth.information": { "hwaddress": "E4:C0:E2:XX:XX:YY" },
  "bluetooth.devices": [],
  "player.state": { "state": "stopped" },
  "player.metadata": {},
  "player.position": { "position": 0 },
  "group.state": {
    "state": "single",
    "backend": { "state": "unknown", "code": 0 }
  },
  "avs.state": {
    "type": "LWA",
    "connection": "disconnected",
    "auth": "uninitialized"
  },
  "avs.settings": {
    "language": "en-US"
  }
}
```

---

## 6. Finding 4: Control Baseline — Original V1 Firmware (`1.12.6.6-s0`) Plays Offline and Completes Setup Online

A third outright-purchased Altice Amplify (`SBDV01`, Unit #3) still running its original V1 firmware (`1.12.6.6-s0`) was queried strictly read-only—with **no reset and no write commands**—first while sitting offline on SoftAP (`wss://192.168.99.45:12345/ws-proxy/`), and then again after a hardware reboot (`uptime: 1011s`) on a non-Optimum cellular hotspot (`internet: true`), where it announced setup completion aloud.

### V1 (`1.12.6.6-s0`) vs. V3 (`3.2.107-p1`) Comparison

| Field | Unit #3 (V1 Offline SoftAP) | Unit #3 (V1 Online Post-Reboot) | Units #1 & #2 (V3 `3.2.107-p1`, Online) |
| --- | --- | --- | --- |
| **Firmware / Boot / API / Audio** | `1.12.6.6-s0` / `2.1.2` / `1.1.0` / `0.3.7` | `1.12.6.6-s0` / `2.1.2` / `1.1.0` / `0.3.7` | `3.2.107-p1` / `4.1.1` / `1.5.1` / `N/A` or `1.1.4` |
| **`device.information.provisionState`** | ***(field does not exist)*** | ***(field does not exist)*** | `"bricked"` → `"unknown"` |
| **`productID` / `usageID`** | ***(fields do not exist)*** | ***(fields do not exist)*** | `"3K"` / `"02"` |
| **`device.setup.state`** | `"started"` | **`"stopped"` (setup completed!)** | Stuck at **`"started"`** permanently |
| **`device.updateInformation.upgrade`** | `"Checking for update"` | `"Checking for update"` | `"Checking for update"` |
| **`network.information.internet`** | `false` (`wireless.status: "error"`) | **`true`** (`wireless.status: "connected"`) | `true` (`wireless.status: "connected"`) |
| **`avs.state` (Amazon Alexa)** | `connected / refreshed` | **`connected / refreshed`** | Wiped / blocked after reset |
| **Local playback (`audio.source`)** | `"linein"` (vol `80`, working offline) | **`"linein"` (vol `60`, working!)** | Muted / BT discovery blocked |
| **Local TLS certificate** | `2018–2021` (`47:F6:4D:...`, matches `assets/icepony.cer`) | `2018–2021` (`47:F6:4D:...`) | `2021–2050` (`8B:38:0B:...`) |
| **Continuous uptime / reboot** | `1,197,208s` (~13.9 days, `hardware`) | **`1,011s` (`hardware`) — survived reboot!** | `114s` – `824s` (flagged `"bricked"` on reboot) |
| **Newer RPCs (`audio.mute`, `capabilities`, `group.state`)** | `-32601` (`Procedure not found.`) | `-32601` (`Procedure not found.`) | Supported |

### Why This Matters
1. **The lockout was retroactively added in V3 firmware (`3.2.107-p1`):** Unit #3 serves the exact 2018–2021 Sagemcom certificate bundled in the companion app (`assets/icepony.cer`) and has **no `provisionState` field at all**. It plays local wired analog audio (`linein`) offline (`internet: false`) for nearly two weeks of uptime—and survives a hardware reboot on a non-Optimum cellular hotspot with zero bricking, keeping Alexa (`connected / refreshed`) and both Bluetooth pairings intact.
2. **A non-blocking sunset firmware is straightforward to build:** On the non-Optimum cellular hotspot (`internet: true`), Unit #3 **spoke setup complete aloud and cleanly exited `device.setup` from `"started"` to `"stopped"`** even while `upgrade` stayed stuck on `"Checking for update"`. Sagemcom's own V1 firmware already completed setup without a working Altice provisioning/update server.

### Sanitized Read-Only JSON-RPC Dump — Unit #3 (Offline SoftAP)

```json
{
  "peer_cert_info": {
    "present": true,
    "sha256": "47:F6:4D:8C:AF:1A:47:E5:DA:4A:FE:E7:5E:E2:C9:88:C3:72:6B:16:FC:FC:6C:D7:29:4A:60:4F:5F:81:4C:C9",
    "size_bytes": 1061,
    "subject": "C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS, emailAddress=support.iss@sagemcom.com",
    "issuer": "C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS, emailAddress=support.iss@sagemcom.com",
    "notBefore": "Jul 27 11:41:36 2018 GMT",
    "notAfter": "Apr 22 11:41:36 2021 GMT",
    "serial": "FDE566D95E12B816"
  },
  "device.information": {
    "id": "SBDV01",
    "name": "amplify",
    "friendlyName": "amplify",
    "serialNumber": "OQ1921001XXXXXX"
  },
  "device.version": {
    "api": "1.1.0",
    "firmware": "1.12.6.6-s0",
    "audio": "0.3.7",
    "boot": "2.1.2"
  },
  "device.setup": { "state": "started" },
  "device.updateInformation": {
    "firmware": "N/A",
    "upgrade": "Checking for update",
    "api": "N/A",
    "audio": "N/A"
  },
  "device.system": {
    "disk": { "size": 48000, "free": 0 },
    "cpu": {
      "coreCount": 4,
      "idle": 75.19049,
      "system": 1.44218,
      "user": 23.360773,
      "iowait": 0.006558,
      "loadAverage": "1.200000 , 1.040000 , 1.010000"
    },
    "memory": {
      "total": 1011100,
      "free": 628456,
      "available": 783264,
      "cached": 90380,
      "buffers": 64524
    },
    "temperature": { "soc": 53.0, "mainBoard": 41.5 },
    "power": { "uptime": 1197208, "lastRebootReason": "hardware" }
  },
  "network.information": {
    "wireless": { "status": "error" },
    "interface": {
      "address": "0.0.0.0",
      "netmask": "255.255.248.0",
      "gateway": "0.0.0.0",
      "hwaddress": "80:20:DA:XX:XX:XX",
      "dns": ["8.8.8.8", "8.8.4.4"]
    },
    "internet": false
  },
  "network.getWirelessProfiles": [
    { "ssid": "<HOME-WIFI-SSID>", "secured": true, "connected": false },
    { "ssid": "<WORKPLACE-WIFI-SSID>", "secured": true, "connected": false },
    { "ssid": "<PERSONAL-HOTSPOT-SSID>", "secured": true, "connected": false }
  ],
  "audio.source": { "type": "linein" },
  "audio.mute": "ERR -32601: Procedure not found.",
  "audio.volume": { "speaker": 80, "alerts": 50 },
  "audio.capabilities": "ERR -32601: Procedure not found.",
  "bluetooth.state": { "enabled": true, "visible": false },
  "bluetooth.information": { "hwaddress": "80:20:DA:XX:XX:YY" },
  "bluetooth.devices": [
    { "name": "<PAIRED-PHONE-1>", "hwaddress": "XX:XX:XX:XX:XX:01", "type": "phone", "connected": false },
    { "name": "<PAIRED-PHONE-2>", "hwaddress": "XX:XX:XX:XX:XX:02", "type": "phone", "connected": false }
  ],
  "player.state": { "state": "stopped" },
  "player.metadata": null,
  "player.position": { "position": 0 },
  "group.state": "ERR -32601: Procedure not found.",
  "avs.state": {
    "type": "LWA",
    "connection": "connected",
    "auth": "refreshed"
  },
  "avs.settings": "ERR -32602: Invalid params"
}
```

### Sanitized Read-Only JSON-RPC Dump — Unit #3 (Online Post-Reboot)

Captured live over mDNS (`_wss._tcp`) after a hardware reboot (`uptime: 1011s`) on a non-Optimum cellular hotspot (`internet: true`), immediately after the speaker announced setup completion aloud:

```json
{
  "peer_cert_info": {
    "present": true,
    "sha256": "47:F6:4D:8C:AF:1A:47:E5:DA:4A:FE:E7:5E:E2:C9:88:C3:72:6B:16:FC:FC:6C:D7:29:4A:60:4F:5F:81:4C:C9",
    "size_bytes": 1061,
    "subject": "C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS, emailAddress=support.iss@sagemcom.com",
    "issuer": "C=FR, ST=Hauts-de-Seine, L=Rueil-Malmaison, O=Sagemcom Broadband SAS, OU=AVS, CN=ISS, emailAddress=support.iss@sagemcom.com",
    "notBefore": "Jul 27 11:41:36 2018 GMT",
    "notAfter": "Apr 22 11:41:36 2021 GMT",
    "serial": "FDE566D95E12B816"
  },
  "device.information": {
    "id": "SBDV01",
    "name": "amplify",
    "friendlyName": "amplify",
    "serialNumber": "OQ1921001XXXXXX"
  },
  "device.version": {
    "api": "1.1.0",
    "firmware": "1.12.6.6-s0",
    "audio": "0.3.7",
    "boot": "2.1.2"
  },
  "device.setup": { "state": "stopped" },
  "device.updateInformation": {
    "firmware": "N/A",
    "upgrade": "Checking for update",
    "api": "N/A",
    "audio": "N/A"
  },
  "device.system": {
    "disk": { "size": 48000, "free": 0 },
    "cpu": {
      "coreCount": 4,
      "idle": 73.762827,
      "system": 1.783474,
      "user": 24.436492,
      "iowait": 0.017206,
      "loadAverage": "1.100000 , 1.090000 , 0.750000"
    },
    "memory": {
      "total": 1011100,
      "free": 701456,
      "available": 811444,
      "cached": 68724,
      "buffers": 32360
    },
    "temperature": { "soc": 57.0, "mainBoard": 46.0 },
    "power": { "uptime": 1011, "lastRebootReason": "hardware" }
  },
  "network.information": {
    "wireless": {
      "ssid": "<PERSONAL-HOTSPOT-SSID>",
      "bssid": "<HOTSPOT-BSSID>",
      "secured": true,
      "status": "connected"
    },
    "interface": {
      "address": "<HOTSPOT-IP>",
      "netmask": "255.255.255.240",
      "gateway": "<HOTSPOT-GATEWAY>",
      "hwaddress": "80:20:DA:XX:XX:XX",
      "dns": ["8.8.8.8", "8.8.4.4", "<HOTSPOT-GATEWAY>"]
    },
    "internet": true
  },
  "network.getWirelessProfiles": [
    { "ssid": "<HOME-WIFI-SSID>", "secured": true, "connected": false },
    { "ssid": "<WORKPLACE-WIFI-SSID>", "secured": true, "connected": false },
    { "ssid": "<PERSONAL-HOTSPOT-SSID>", "secured": true, "connected": true },
    { "ssid": "<PERSONAL-HOTSPOT-SSID-2>", "secured": true, "connected": false }
  ],
  "audio.source": { "type": "linein" },
  "audio.mute": "ERR -32601: Procedure not found.",
  "audio.volume": { "speaker": 60, "alerts": 50 },
  "audio.capabilities": "ERR -32601: Procedure not found.",
  "bluetooth.state": { "enabled": true, "visible": false },
  "bluetooth.information": { "hwaddress": "80:20:DA:XX:XX:YY" },
  "bluetooth.devices": [
    { "name": "<PAIRED-PHONE-1>", "hwaddress": "XX:XX:XX:XX:XX:01", "type": "phone", "connected": false },
    { "name": "<PAIRED-PHONE-2>", "hwaddress": "XX:XX:XX:XX:XX:02", "type": "phone", "connected": false }
  ],
  "player.state": { "state": "stopped" },
  "player.metadata": null,
  "player.position": { "position": 0 },
  "group.state": "ERR -32601: Procedure not found.",
  "avs.state": {
    "type": "LWA",
    "connection": "connected",
    "auth": "refreshed"
  },
  "avs.settings": "ERR -32602: Invalid params"
}
```

---

## 7. Finding 5: Local JSON-RPC Interface Exposes No Setup or Update Bypass

### `device.setup` State Machine Probe
Out of ~280 candidate strings tested against `device.setup` (`{"state": "<candidate>"}`), only **three** values were recognized as valid enum members; every other value returned `code=-1000 ("Invalid values")`:

```text
OK   device.setup {"state": "started"}   -> {"state": "started"}
ERR  device.setup {"state": "connected"} -> code=-1001, message="Invalid state transition"
ERR  device.setup {"state": "stopped"}   -> code=-1001, message="Invalid state transition"
ERR  device.setup {"state": "completed"} -> code=-1000, message="Invalid values"
ERR  device.setup {"state": "complete"}  -> code=-1000, message="Invalid values"
ERR  device.setup {"state": "done"}      -> code=-1000, message="Invalid values"
ERR  device.setup {"state": "finished"}  -> code=-1000, message="Invalid values"
ERR  device.setup {"state": "idle"}      -> code=-1000, message="Invalid values"
ERR  device.setup {"state": "ready"}     -> code=-1000, message="Invalid values"
ERR  device.setup {"state": "aborted"}   -> code=-1000, message="Invalid values"
```

Extra fields (`force`, `reason`, `ssid`) with `"stopped"` or `"connected"` still returned `-1001 ("Invalid state transition")`. Alternate keys (`enabled`, `setup`, `action`) were silently ignored.

### Dedicated Setup & Cancel-Update Method Probes
All returned `code=-32601 ("Procedure not found.")`:
- Setup methods: `device.stopSetup`, `device.finishSetup`, `device.completeSetup`, `device.endSetup`, `device.exitSetup`, `device.cancelSetup`, `device.setupComplete`, `device.setupDone`, `setup.stop`, `setup.complete`, `setup.finish`, `setup.done`, `setup.state`, `setup.exit`
- Cancel-update methods: `device.stopUpgrade`, `device.cancelUpgrade`, `device.abortUpgrade`, `device.stopUpdate`, `device.cancelUpdate`, `device.abortUpdate`, `device.upgradeStop`, `device.upgradeCancel`, `device.updateStop`, `device.updateCancel`, `device.skipUpgrade`, `device.skipUpdate`, `device.disableUpgrade`, `device.disableUpdate`

### Update Setter Probes
```text
OK   device.upgrade {"action": "stop"}          -> null   (no state change)
OK   device.upgrade {"action": "cancel"}        -> null   (no state change)
OK   device.upgrade {"action": "abort"}         -> null   (no state change)
OK   device.upgrade {"state": "stopped"}        -> null   (no state change)
OK   device.upgrade {"state": "idle"}           -> null   (no state change)
OK   device.upgrade {"cancel": true}            -> null   (no state change)
OK   device.upgrade {"stop": true}              -> null   (no state change)
OK   device.upgrade {"enabled": false}          -> null   (no state change)
OK   device.updateInformation {"upgrade": "idle"}   -> {"firmware":"N/A","upgrade":"Checking for update","api":"N/A","audio":"N/A"}
OK   device.updateInformation {"action": "cancel"}  -> {"firmware":"N/A","upgrade":"Checking for update","api":"N/A","audio":"N/A"}
OK   device.updateInformation {"cancel": true}      -> {"firmware":"N/A","upgrade":"Checking for update","api":"N/A","audio":"N/A"}
```

---

## 8. Finding 6: Packet Capture Evidence (`tcpdump`)

Three full-packet captures were recorded on macOS Internet Sharing (`bridge100`, speaker DHCP lease `192.168.234.12`, gateway `192.168.234.1`).

### Capture 1 — Direct Internet Connection (Baseline, ~2.5 min, 2.4 MB)

| Destination | Port / Proto | Purpose | Result |
| --- | --- | --- | --- |
| **`pod.bpe.ott.alticeusa.net`** (`167.206.12.28`) | `443` / TCP | Altice provisioning / OTA backend | **FAIL — 6 attempts, 17 SYNs, 0 SYN-ACKs** |
| `spectrum.s3.amazonaws.com` | `80` / HTTP | Internet connectivity check (`GET /kindle-wifi/wifistub.html`) | **OK — `200 OK`** |
| `checkip.amazonaws.com` | `80` / HTTP | Public IP lookup (`GET /`) | **OK — `200 OK`** |
| `telemetry.demonstrator.sgc-services.com` (`3.163.101.92`) | `443` / HTTPS | Sagemcom telemetry | **OK — TLS complete (2,973 B out / 8,208 B in)** |
| `0.pool.ntp.org`, `1.pool.ntp.org` | `123` / UDP | NTP time sync | **OK** |
| `8.8.8.8` | ICMP | Connectivity ping | **OK (echo reply)** |

Sanitized `tcpdump` excerpt (Capture 1):
```text
14:01:17.538335 IP 192.168.234.12.60577 > 192.168.234.1.53: 17326+ A? pod.bpe.ott.alticeusa.net. (43)
14:01:17.586128 IP 192.168.234.1.53 > 192.168.234.12.60577: 17326 1/0/0 A 167.206.12.28 (59)
14:01:17.591235 IP 192.168.234.12.43832 > 167.206.12.28.443: Flags [S], seq 706607285, win 29200
14:01:18.650398 IP 192.168.234.12.43832 > 167.206.12.28.443: Flags [S], seq 706607285, win 29200
14:01:20.647247 IP 192.168.234.12.43832 > 167.206.12.28.443: Flags [S], seq 706607285, win 29200
... (no SYN-ACK on any of 6 flows / 17 SYN packets) ...
14:01:23.105155 IP 192.168.234.12.43668 > 54.231.225.194.80: HTTP: GET /kindle-wifi/wifistub.html HTTP/1.1
14:01:23.190765 IP 54.231.225.194.80 > 192.168.234.12.43668: HTTP: HTTP/1.1 200 OK
14:01:56.671350 IP 192.168.234.12.33334 > 3.163.101.92.443: Flags [S] (SNI: telemetry.demonstrator.sgc-services.com)
14:01:56.716996 IP 3.163.101.92.443 > 192.168.234.12.33334: Flags [S.]
```

### Capture 2 — DNS Override Verification (1.5 MB)
Initial `dnsmasq` binding to `127.0.0.1` was bypassed by macOS Internet Sharing's `bridge100` forwarder, continuing to return `167.206.12.28` with identical SYN drops. Rebinding `dnsmasq` to a non-localhost alias (`10.0.0.1`, per Homebrew's macOS caveat) resolved this.

### Capture 3 — Active `dnsmasq` Redirect + Secondary Server Discovery (21 MB, 32,745 packets)
With `dnsmasq` returning `192.168.234.1` for `pod.bpe.ott.alticeusa.net`:

```text
Unique DNS queries from speaker (192.168.234.12):
  58  spectrum.s3.amazonaws.com.
  36  pod.bpe.ott.alticeusa.net.        -> 192.168.234.1 (overridden)
  24  unknown.ntp.                      -> NXDOMAIN
  10  0.pool.ntp.org.
  10  1.pool.ntp.org.
   6  pod.alticeplatform.com.           -> 162.216.61.42 (live Altice USA host)
   2  checkip.amazonaws.com.
   2  telemetry.demonstrator.sgc-services.com.
```

1. **Immediate TCP `RST` does not exit setup mode:** With port `443` closed on `192.168.234.1`, the speaker received immediate `RST` responses and retried indefinitely on exponential backoff (`2s → 4s → 8s → 16s → 32s → 64s`) without ever leaving `"Checking for update"`.
2. **Secondary live Altice server (`pod.alticeplatform.com` → `162.216.61.42:443`):**
   - Server certificate (captured verbatim from TLS 1.2 `Certificate` handshake):
     ```text
     subject=C=US, ST=New York, O=Altice USA, CN=pod.alticeplatform.com
     issuer=C=GB, O=Sectigo Limited, CN=Sectigo Public Server Authentication CA OV R36
     notBefore=Feb 27 00:00:00 2026 GMT
     notAfter=Feb 28 23:59:59 2027 GMT
     ```
   - Chain: `pod.alticeplatform.com` → `Sectigo Public Server Authentication CA OV R36` → `Sectigo Public Server Authentication Root R46` → `USERTrust RSA Certification Authority`.
   - One-way TLS 1.2 (no `CertificateRequest` / no mTLS).
   - Three flows observed:
     - `15:11:21` (`sp=33514`): Speaker sent `400 B` AppData → server returned `0 B` + immediate TCP `RST`.
     - `15:14:45` (`sp=59308`): Speaker sent `123 B` AppData → server returned `389 B` AppData + clean `FIN`.
     - `15:14:49` (`sp=59320`): Speaker sent `400 B` AppData → server returned `0 B` + immediate TCP `RST`.
   - Result: Speaker remained in `provisionState: "unknown"`, `upgrade: "Checking for update"`, and `device.setup: "started"`.

---

## 9. Finding 7: Strict TLS CA Validation (`openssl s_server`)

Running a local TLS listener with a self-signed certificate for `CN=pod.bpe.ott.alticeusa.net` on `192.168.234.1:443`:

```sh
openssl req -x509 -newkey rsa:2048 -keyout /tmp/test.key -out /tmp/test.crt \
  -days 1 -nodes -subj "/CN=pod.bpe.ott.alticeusa.net"
sudo openssl s_server -accept 443 -cert /tmp/test.crt -key /tmp/test.key -WWW -msg
```

Observed on every connection attempt from the speaker:
```text
<<< TLS 1.3, Handshake [length 0200], ClientHello
    SNI: pod.bpe.ott.alticeusa.net
    ALPN: h2, http/1.1
>>> TLS 1.3, Handshake [length 007a], ServerHello
>>> TLS 1.3, Handshake [length 0319], Certificate (CN=pod.bpe.ott.alticeusa.net, self-signed)
>>> TLS 1.3, Handshake [length 0034], Finished
<<< TLS 1.3, Alert [length 0002], fatal unknown_ca
    02 30
error:0A000418:SSL routines:ssl3_read_bytes:tlsv1 alert unknown ca:ssl/record/rec_layer_s3.c:921:SSL alert number 48
```

**Conclusion:** The firmware enforces strict certificate-chain verification for `pod.bpe.ott.alticeusa.net`. It sends no HTTP payload to an untrusted certificate, and repeated `unknown_ca` failures do not cause the firmware to abandon `"Checking for update"` or release the audio mute gate.

---

## 10. Reproducibility

1. Connect the speaker to a test Wi-Fi network (e.g., macOS Internet Sharing on `bridge100`).
2. Inspect live speaker state with `amplifyctl`:
   ```sh
   ./amplifyctl-cli info
   ./amplifyctl-cli update status
   ./amplifyctl-cli rpc device.setup
   ./amplifyctl-cli rpc audio.source
   ./amplifyctl-cli rpc audio.capabilities
   ```
3. Capture speaker traffic:
   ```sh
   sudo tcpdump -i bridge100 -s 0 -w /tmp/amplify_capture.pcap
   ```
4. Optionally test local DNS redirection on macOS using the included scripts:
   ```sh
   ./scripts/refresh-dnsmasq.sh
   ```
5. Optionally verify strict TLS validation with `openssl s_server` as shown in Section 9.

---

## 11. Requested Remediation

Because outright-purchased consumer audio hardware should not be rendered unusable for **local, offline wired playback** by a discontinued or IP-restricted backend server—affecting both factory-reset units (`provisionState: "unknown"`, `device.setup: "started"`) and previously configured units (`provisionState: "bricked"`, `device.setup: "stopped"`)—the requested remediation from Altice USA / Optimum is one of the following:

1. **Release a final offline-unlock ("sunset") firmware update and open local API:**
   - Remove the Altice cloud provisioning and update lock (`pod.bpe.ott.alticeusa.net`, `provisionState: "unknown"` / `"bricked"`) while **preserving existing non-Altice smart and local capabilities**—Wi-Fi, **Amazon Alexa (AVS/LWA** — keeping the Amazon AVS `product_id` active in the Amazon Developer Console and ideally supporting Code-Based Linking), **Spotify Connect**, **Devialet DSP presets**, **Optical S/PDIF**, **analog line-in**, and **Bluetooth**—rather than stripping the speaker down to a Bluetooth-only device.
   - Officially document/open the local `/ws-proxy/` JSON-RPC API (and enable local extensibility/developer access so owners and open-source maintainers can integrate local streaming stacks such as AirPlay or Home Assistant) with zero ongoing cloud cost to Altice USA.
   - *Industry precedent:* When Bose ended SoundTouch cloud support on [May 6, 2026](https://www.bose.com/soundtouch-end-of-life), it kept the speakers controllable locally, kept Bluetooth, AUX, AirPlay, and Spotify Connect working, and published its API documentation for independent developers.
2. **Restore / open provisioning access** on `pod.bpe.ott.alticeusa.net` (`167.206.12.28:443`) so legitimately owned `SBDV01` speakers can clear `provisionState: "unknown"` / `"bricked"`, complete setup, and exit `device.setup: "started"`.
3. **Provide compensation / refund** to owners of outright-purchased hardware rendered non-functional by the server shutdown or companion app abandonment.
