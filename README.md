# Amplifyctl-cli

A zero-dependency Python 3 CLI and interactive shell for setting up, configuring, and exploring **Altice Amplify** (`SBDV01`) smart speakers over their local JSON-RPC 2.0 `wss://` interface—and documenting why **both** factory-reset units and previously set-up units (explicitly marked `provisionState: "bricked"`) purchased outright are currently locked out of normal operation and even **offline wired Optical/S/PDIF audio** by unreachable Altice provisioning servers.

## Cloud Provisioning Lockout — Evidence Summary

> **Full regulator-ready technical report & sanitized logs:** [docs/provisioning-lockout-report.md](docs/provisioning-lockout-report.md)

Packet captures (`tcpdump`), TLS handshake logs (`openssl s_server`), live JSON-RPC probing across **two separate units**, and companion app analysis conducted on December 20, 2026 (`SBDV01`, firmware `3.2.107-p1`, boot `4.1.1`, API `1.5.1`) show that:

- **Previously configured units are actively marked `"bricked"`, forced to reset, and locked out of Bluetooth:** A second Amplify that had already completed setup (`device.setup: "stopped"`), carries audio DSP firmware `1.1.4`, remained **connected to Amazon Alexa** (`avs.state: connected / refreshed`), and retained 7 paired Bluetooth devices explicitly reported **`provisionState: "bricked"`** while stuck at `upgrade: "Checking for update"` after a hardware reboot—blocking management in the companion app (`SpeakerManageFragment.java:236`). It then entered an unresponsive soft-brick state (failing to power on with no rail state change on the external power brick) until a **forced reset** rebooted it straight into the same unrecoverable setup/provisioning loop as Unit #1 (`provisionState: "unknown"`, `device.setup: "started"`, Alexa and all 7 paired Bluetooth devices wiped, `audio: "1.1.4"` retained). Even with its Bluetooth radio enabled and discoverable, **nearby Bluetooth devices cannot find or pair with the speaker** while trapped in setup mode—leaving Optical S/PDIF, analog line-in, and Bluetooth playback all blocked.

- **Offline wired audio is software-gated:** Optical S/PDIF is detected (`audio.source: "spdifin"`, `audio.mute: false`), and incoming audio briefly plays **whenever the speaker unmutes to announce a setup prompt**, then immediately re-mutes. The hardware/DSP path works; firmware holds audio muted because `device.setup` is stuck at `"started"` and `provisionState` is `"unknown"`.
- **Provisioning host drops all connections:** `pod.bpe.ott.alticeusa.net` (`167.206.12.28:443`, Cablevision/Optimum IP space) dropped **17/17 TCP `SYN` packets** (0 `SYN-ACK`s) across 6 attempts while baseline internet checks (`spectrum.s3.amazonaws.com`, `checkip.amazonaws.com`, `pool.ntp.org`, and Sagemcom's `telemetry.demonstrator.sgc-services.com`) all succeeded.
- **Secondary Altice host is live but does not clear setup:** `pod.alticeplatform.com` (`162.216.61.42:443`) serves an active **Feb 27, 2026 – Feb 28, 2027** Sectigo cert and completes TLS 1.2 (389 B reply on 123 B request; `RST` on 400 B requests), yet leaves `provisionState: "unknown"` and `device.setup: "started"`.
- **Strict TLS validation & no local bypass:** Redirecting `pod.bpe.ott.alticeusa.net` via `dnsmasq` to a closed port triggers an infinite retry backoff (`2s → 64s`); redirecting to a local self-signed HTTPS listener triggers **`fatal unknown_ca` (SSL alert 48)**; and the local `/ws-proxy/` API has no method to cancel `"Checking for update"` or exit `device.setup: "started"` (`stopped`/`connected` return `-1001: Invalid state transition`).
- **Expired companion app certificate:** The official Android app (`com.alticeusa.amplify` v1.3.0.6, `versionCode=31`) bundles a self-signed Sagemcom CA (`assets/icepony.cer`) that expired on **April 22, 2021**.

Helper scripts for reproducing the DNS/TLS diagnostics on macOS are included in [`scripts/`](scripts/) ([`configure-dnsmasq.sh`](scripts/configure-dnsmasq.sh) and [`refresh-dnsmasq.sh`](scripts/refresh-dnsmasq.sh)).

## History of the Altice Amplify

In **August 2019**, **Altice USA** (parent company of Optimum and Suddenlink) launched the **Altice Amplify**—a carrier-branded smart speaker designed to pair premium acoustic engineering with hands-free TV control for the *Altice One* cable/broadband box:

- **Acoustic Engineering by Devialet** — Built on Devialet's patented audio architecture, including **SPACE™** 360° spatialization, **SAM®** (Speaker Active Matching), and a **"Push-Push" dual-woofer** layout for deep, vibration-free bass.
- **Hardware by Sagemcom** — Manufactured by **Sagemcom Broadband SAS** (model **SBDV01**; internal codenames `icepony` and `alticepod` appear in the companion app assets and package names).
- **Smart Speaker Features** — Six far-field microphones, built-in **Amazon Alexa**, Bluetooth playback, optical audio input, Spotify Connect, and Amazon Music, plus automatic dialogue/volume leveling for TV viewing.

As Altice phased out the proprietary *Altice One* hardware platform in favor of newer streaming devices, the Amplify was quietly discontinued. Because initial provisioning relied heavily on Altice's companion app and backend services, owners who factory-reset a speaker—or picked one up secondhand outside an Altice/Optimum subscription—frequently hit setup dead ends caused by abandoned apps, account lock-in, and expired TLS certificates.

## Research & Reverse-Engineering Notes

This project grew out of a Gemini-assisted reverse-engineering session analyzing the archived Altice Amplify Android companion app (`com.alticeusa.amplify`, v1.3.0.6, `versionCode=31`):

1. **Expired Local CA Certificate** — The app bundles a self-signed Sagemcom certificate (`assets/icepony.cer`, `O=Sagemcom Broadband SAS, OU=AVS, CN=ISS`) whose validity window ended on **April 22, 2021**. Standard TLS clients refuse to trust the speaker's certificate chain on modern devices without handling the expired/self-signed cert on the local link.
2. **Local-Only Setup & Control Protocol** — Neither Wi-Fi provisioning nor everyday local status/volume control requires Altice's cloud. Everything runs directly over **JSON-RPC 2.0 on Secure WebSocket (`wss://`)** at path `/ws-proxy/`:
   - **SoftAP setup mode:** The speaker broadcasts an open Wi-Fi network starting with `amplify` and listens on `wss://192.168.99.45:12345/ws-proxy/`.
   - **LAN mode:** Once joined to Wi-Fi, the speaker advertises `_wss._tcp.` via mDNS/DNS-SD with a service name containing `amplify`.
   - **Upgrade authentication:** The companion app sends `Authorization: Basic YWRtaW46YWRtaW4=` (`admin:admin`) during the WebSocket handshake.
3. **Protocol Methods Not Exposed in the Official App UI** — Comparing the app's `SocketCommand` enum and WebSocket controller against UI callers revealed several commands and notifications that the official app never surfaced:
   - `device.system` (`2006`) — system diagnostics/state
   - `device.upgrade` (`2004`) — trigger firmware upgrade check/install
   - `device.reset` (`1234`) — selective reset (`all`, `network`, `bluetooth`)
   - `network.getWirelessProfiles` (`1002`), `network.enableWirelessProfile` (`1005`), `network.forgetWirelessProfile` (`1006`) — stored Wi-Fi profile management
   - `device.onSetupStateChanged` (`3002`), `network.onWirelessScanResultChanged` (`3004`) — additional push notifications

> No proprietary APK files, certificates, or decompiled Java sources are redistributed in this repository.

## Features

- **Zero Python dependencies** — Runs on Python 3.10+ standard library only (`asyncio`, `ssl`, `cmd`, `json`, etc.), so it works completely offline while connected to the speaker's SoftAP Wi-Fi.
- **No hardcoded LAN IPs** — Uses mDNS (`_wss._tcp`) auto-discovery automatically by default for `shell` and LAN commands (falling back to SoftAP if none is found), and accepts `--discover`, `--softap`, `--host`, etc. either before or after the subcommand.
- **Guided SoftAP provisioning** — Walks through scanning Wi-Fi networks, joining your home SSID, watching live connection status notifications, and rediscovering the speaker on your LAN.
- **Interactive REPL shell & raw RPC** — Persistent session with live push-notification streaming and raw JSON-RPC 2.0 calls for exploring undocumented speaker features.
- **Explicit TLS controls** — Tolerates the speaker's expired local certificate by default, displays its SHA-256 fingerprint (`cert`), and supports `--pin-sha256`, `--strict-tls`, `--ca-file`, and `--legacy-tls`.

## Requirements

- **Python 3.10+** (standard library only)
- Optional system tools:
  - `dns-sd` (built into macOS) or `avahi-browse` (Linux) for mDNS `_wss._tcp` discovery
  - `openssl` for displaying detailed X.509 certificate fields with `cert`

## Installation / Running

Run directly from a clone with no install step:

```sh
./amplifyctl-cli --help
# or
python3 -m amplifyctl --help
```

Or install it into your environment as the `amplifyctl` command:

```sh
pip install -e .
amplifyctl --help
```

## Quick Start

### 1. SoftAP Wi-Fi Setup (First-Time or After Reset)

Put the speaker into setup mode, join its open `amplify*` Wi-Fi network, and run:

```sh
./amplifyctl-cli --softap setup
```

`setup` connects to the SoftAP endpoint (`wss://192.168.99.45:12345/ws-proxy/`), records the speaker's hardware address, scans visible Wi-Fi networks, prompts for your network and passphrase, submits `network.setWirelessProfile`, watches `network.onWirelessStatusChanged`, and then optionally rediscovers the speaker on your home Wi-Fi via mDNS.

### 2. Discover & Control on Your LAN (Auto-Discovery)

mDNS discovery is automatic by default for `shell` and LAN commands—no flags or IP addresses required (flags like `--discover`, `--softap`, `--host`, and `--json` also work either before or after the subcommand):

```sh
# List Amplify speakers advertising _wss._tcp on your network
./amplifyctl-cli discover

# Auto-discover and query/control your speaker (no IP or flags required)
./amplifyctl-cli info
./amplifyctl-cli version
./amplifyctl-cli net
./amplifyctl-cli volume
./amplifyctl-cli volume 35

# Inspect the speaker's TLS certificate and SHA-256 fingerprint
./amplifyctl-cli cert

# Pin that fingerprint on subsequent connections
./amplifyctl-cli --pin-sha256 "<SHA256-FINGERPRINT>" info
```

Add `--json` to any command for machine-readable output (handy for piping to `jq`):

```sh
./amplifyctl-cli info --json
```

### 3. Targeting a Specific Speaker (Optional)

If you have multiple speakers on your network—or your network blocks mDNS—pass `--host` or `--uri` explicitly:

```sh
./amplifyctl-cli --host <speaker-ip> info
./amplifyctl-cli --uri wss://<speaker-ip>:<port>/ws-proxy/ version
```

### 4. Interactive Shell & Exploring Undocumented Methods

```sh
./amplifyctl-cli shell            # Auto-discovers on LAN (falls back to SoftAP)
./amplifyctl-cli --softap shell   # Connect directly to SoftAP setup address
```

Common one-shot exploration commands:

```sh
./amplifyctl-cli methods          # List all known RPC methods & notifications
./amplifyctl-cli system           # Query device.system (not in app UI)
./amplifyctl-cli wifi profiles    # List stored Wi-Fi profiles (not in app UI)
./amplifyctl-cli rpc device.system
./amplifyctl-cli watch            # Stream live server-pushed notifications
```

Key commands inside the interactive shell:

| Command | Description |
| --- | --- |
| `status` / `reconnect [uri]` | Show connection status or reconnect to another URI |
| `info` / `version` / `system` / `net` | Query device and network info |
| `cert` | Show the speaker's TLS certificate details & SHA-256 fingerprint |
| `wifi scan` / `profiles` / `join` / `enable` / `forget` | Manage Wi-Fi networks and stored profiles |
| `volume [0-100]` | Read or set speaker volume |
| `update status` / `start` | Check firmware update status or trigger upgrade |
| `avs status` / `logout` | Check Alexa state or log out |
| `reboot` / `reset [--all] [--network] [--bluetooth]` | Reboot or selectively reset (prompts for confirmation) |
| `setup` | Run the guided SoftAP Wi-Fi provisioning flow |
| `methods` | List all known JSON-RPC methods and UI exposure status |
| `rpc-wizard [filter]` | Interactive menu wizard for all speaker JSON-RPC commands (with guided param prompts) |
| `rpc <method> [json_params]` | Send any raw JSON-RPC 2.0 request |
| `events [on\|off]` | Toggle live push-notification printing |
| `clear` | Clear the terminal screen |

## TLS & Certificate Pinning

Because the speaker's local TLS certificate chain is rooted in the expired 2018–2021 Sagemcom CA, `amplifyctl` disables hostname/expiry checks by default for local connections. To verify you are talking to the same speaker across sessions:

1. Read its fingerprint once with `./amplifyctl-cli --discover cert` (or `--softap cert`).
2. Pass `--pin-sha256 "<SHA256-FINGERPRINT>"` on future commands.

You can also enforce standard verification with `--strict-tls` (optionally with `--ca-file <path>`), or enable older cipher compatibility with `--legacy-tls` (`DEFAULT:@SECLEVEL=1`).

## Troubleshooting

- **Cannot connect during SoftAP setup:** Confirm your computer is joined to the open `amplify*` Wi-Fi network (and disable VPNs temporarily so traffic reaches `192.168.99.45`).
- **`discover` finds no speakers:** Verify `dns-sd` (macOS) or `avahi-browse` (Linux) is available and your computer is on the same LAN/VLAN as the speaker. Use `--all` with `discover` to see all `_wss._tcp` services, or fall back to `--host <speaker-ip>`.
- **TLS handshake error on newer OpenSSL:** Retry with `--legacy-tls` to allow `@SECLEVEL=1` ciphers.
- **Need to clear Wi-Fi/Bluetooth settings without a full wipe:** Use `reset --network` or `reset --bluetooth` (each prompts for confirmation unless `--yes` is passed).

## Testing

The test suite uses an in-process mock TLS WebSocket server and requires no speaker hardware or third-party packages:

```sh
python3 -m unittest discover -s tests -v
```

## Documentation

- [docs/provisioning-lockout-report.md](docs/provisioning-lockout-report.md) — Formal technical report, sanitized packet-capture summaries, live JSON-RPC probe results, TLS `unknown_ca` log, and requested remediation.
- [docs/protocol-and-cli.md](docs/protocol-and-cli.md) — Complete JSON-RPC 2.0 protocol reference, method catalog (including newly discovered live RPCs), and additional usage details.

## Disclaimer

This is an independent interoperability and preservation project. It is not affiliated with, endorsed by, or sponsored by Altice USA, Optimum, Suddenlink, Devialet, Sagemcom, or Amazon. Use it only with hardware you own or are authorized to manage.
