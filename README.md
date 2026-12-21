# Amplifyctl-cli

This project documents why outright-purchased **Altice Amplify** smart speakers (engineered with **Devialet** acoustics, built by **Sagemcom**) are being disabled by unreachable **Altice USA / Optimum** servers—and provides a free command-line tool (`amplifyctl`) to inspect, configure, and diagnose them.

**Jump to:** [What Is Happening?](#what-is-happening) · [At a Glance](#at-a-glance-what-works-vs-whats-blocked) · [What We Are Asking For](#what-we-are-asking-altice-usa--optimum-to-do) · [About the Speaker](#about-the-altice-amplify) · [Full Technical Report](docs/provisioning-lockout-report.md) · [Using the CLI](#using-amplifyctl-cli--interactive-shell)

---

## What Is Happening?

Two previously working Altice Amplify speakers bought outright from different sellers **both locked themselves out on their own**—without being reset, modified, or reconfigured first:

- **Both units locked themselves out, then stayed silenced after recovery resets:** Unit #1 announced aloud *"There seems to be a problem with your account. Please contact your local customer service center."* and repeated it on every button press. Unit #2 worked normally for over a year before entering the same **`"bricked"`** state shortly after an ordinary restart, refusing to power on until a forced reset. Only *after* each lockout were the units reset in an attempt to recover them—which wiped pairings and trapped both in an unrecoverable setup loop where Optical (TV), analog line-in, and Bluetooth pairing are all blocked (even though TV audio briefly plays during setup voice prompts, then cuts right back out).
- **The error message blames the wrong thing:** Altice's own Android app displays that exact *"problem with your account"* message whenever a speaker reports `"bricked"` **or** `"unknown"`—the status speakers show when Altice's server doesn't answer. Non-Optimum buyers are told to contact customer service for an account they don't have.
- **The official app was abandoned:** Altice's Android companion app still relies on a security certificate that expired in **April 2021**.
- **Original V1 firmware still works offline AND completes setup online:** A **3rd control speaker** running original V1 firmware (`1.12.6.6-s0`) has **no `provisionState` lockout field at all** and plays wired analog audio completely offline (`internet: false`, ~13.9 days uptime). After a hardware reboot on a non-Optimum cellular hotspot (`internet: true`), it **announced setup complete aloud and cleanly exited `device.setup` to `"stopped"`** even while `upgrade` stayed on `"Checking for update"`—keeping Alexa (`connected / refreshed`), Bluetooth pairings, and `linein` audio working. This proves both that the lockout was added later in V3 (`3.2.107-p1`) and that a sunset firmware is straightforward to ship.

> **Full regulator-ready report & sanitized evidence logs:** [docs/provisioning-lockout-report.md](docs/provisioning-lockout-report.md)

## At a Glance: What Works vs. What's Blocked

| Feature | Status | What We Observed |
| --- | --- | --- |
| **Speaker amplifier, Wi-Fi & internet** | Working | Normal web checks succeed; TV audio briefly plays during voice prompts |
| **Amazon Alexa *(before reset)*** | Working | Connected directly to Amazon even while Altice's server was dead |
| **Altice setup / update server** | Unreachable | Drops 100% of connection attempts with no reply |
| **Account error message** | Misleading | Says *"problem with your account"* on both `"bricked"` and `"unknown"` states |
| **Wired TV Optical & Analog Line-In** | Blocked by software | Input is detected, but muted while stuck in setup mode |
| **Local Bluetooth pairing** | Blocked | Radio turns on, yet nearby phones/TVs cannot find it in setup mode |
| **Previously working units (both #1 & #2)** | Self-locked → reset loop | Locked themselves out on their own; recovery resets wiped pairings & trapped both in setup |
| **Control unit on original V1 firmware (`1.12.6.6-s0`)** | Working offline & online | No `provisionState` field; plays `linein` offline AND cleanly completes setup (`"stopped"`) after rebooting on a non-Optimum hotspot |

## What We Are Asking Altice USA / Optimum to Do

1. **Release a final "sunset" firmware update & open local API:** Remove Altice's dead setup check while keeping **Wi-Fi, Amazon Alexa, Spotify Connect, Devialet sound modes, Optical/line-in, and Bluetooth** working—rather than reducing the speakers to Bluetooth-only—and document/open the local control API so owners can keep using (and extending, e.g., AirPlay or Home Assistant) hardware they own, at zero ongoing server cost to Altice. *(Industry precedent: when Bose ended SoundTouch cloud support on [May 6, 2026](https://www.bose.com/soundtouch-end-of-life), it kept local control, Bluetooth, AUX, AirPlay, and Spotify Connect working and published its API documentation for independent developers.)*
2. **Restore provisioning access** so legitimately owned speakers can finish setup and clear `"unknown"` / `"bricked"` states.
3. **Refund or compensate owners** of outright-purchased speakers rendered unusable by the outage or abandoned app.

## About the Altice Amplify

In **August 2019**, **Altice USA** (parent company of Optimum and Suddenlink) launched the **Altice Amplify**—a carrier-branded smart speaker designed to pair premium acoustic engineering with hands-free TV control for the *Altice One* cable/broadband box:

- **Acoustic Engineering by Devialet** — Built on Devialet's patented audio architecture, including **SPACE™** 360° spatialization, **SAM®** (Speaker Active Matching), and a **"Push-Push" dual-woofer** layout for deep, vibration-free bass.
- **Hardware by Sagemcom** — Manufactured by **Sagemcom Broadband SAS** (model **SBDV01**; internal codenames `icepony` and `alticepod` appear in the companion app assets and package names).
- **Smart Speaker Features** — Six far-field microphones, built-in **Amazon Alexa**, Bluetooth playback, optical audio input, Spotify Connect, and Amazon Music, plus automatic dialogue/volume leveling for TV viewing.

As Altice phased out the *Altice One* hardware platform in favor of newer streaming devices, the Amplify was quietly discontinued. Because initial provisioning relied on Altice's companion app and backend servers, owners now hit permanent lockouts—even on hardware bought outright or sealed in the box.

---

# For Technical Readers, Researchers & Developers

## Technical Evidence Summary

Testing on December 20, 2026 across **two separate `SBDV01` units** (firmware `3.2.107-p1`, boot `4.1.1`, API `1.5.1`) using `tcpdump`, `openssl s_server`, live JSON-RPC probing, and static analysis of `com.alticeusa.amplify` v1.3.0.6 (`versionCode=31`) established:

- **Unit #2 (working >1 yr → `"bricked"` → soft-brick → forced reset → Bluetooth lockout):** A previously set-up unit (`device.setup: "stopped"`, audio firmware `1.1.4`, Alexa `connected / refreshed`, 7 paired Bluetooth devices) reported **`provisionState: "bricked"`** while stuck at `upgrade: "Checking for update"` after a hardware reboot—blocking management in the companion app (`SpeakerManageFragment.java:236`). It then entered an unresponsive soft-brick state (failing to power on with no rail state change on the external power brick) until a forced reset rebooted it into `provisionState: "unknown"` and `device.setup: "started"`, wiping Alexa and all 7 Bluetooth pairings (`bluetooth.devices: []`, `audio: "1.1.4"` retained). Nearby Bluetooth devices cannot discover or pair with it while trapped in setup mode (`bluetooth.state.visible: false` despite the radio being enabled and set discoverable).
- **Unit #1 (self-locked, then reset for recovery → software mute on offline wired inputs):** Unit #1 first announced *"There seems to be a problem with your account. Please contact your local customer service center."* on its own without being reset. After a recovery reset, Optical S/PDIF is detected (`audio.source: "spdifin"`, `audio.mute: false`), and incoming audio plays briefly only during setup voice announcements before re-muting because `device.setup` is stuck at `"started"` (`provisionState: "unknown"`).
- **Provisioning host drops all traffic:** `pod.bpe.ott.alticeusa.net` (`167.206.12.28:443`, Cablevision/Optimum IP space) dropped **17/17 TCP `SYN` packets** (0 `SYN-ACK`s) across 6 attempts while baseline internet checks (`spectrum.s3.amazonaws.com`, `checkip.amazonaws.com`, `pool.ntp.org`, and Sagemcom's `telemetry.demonstrator.sgc-services.com`) all succeeded.
- **Secondary Altice host does not clear setup:** `pod.alticeplatform.com` (`162.216.61.42:443`) serves an active **Feb 27, 2026 – Feb 28, 2027** Sectigo cert and completes TLS 1.2 (389 B reply on 123 B request; `RST` on 400 B requests), yet leaves `provisionState: "unknown"` and `device.setup: "started"`.
- **Strict TLS validation & no local bypass:** Redirecting `pod.bpe.ott.alticeusa.net` via `dnsmasq` to a closed port triggers an infinite retry backoff (`2s → 64s`); redirecting to a local self-signed HTTPS listener triggers **`fatal unknown_ca` (SSL alert 48)**; and the local `/ws-proxy/` API has no method to cancel `"Checking for update"` or exit `device.setup: "started"` (`stopped`/`connected` return `-1001: Invalid state transition`).
- **Misleading account error strings & expired companion app certificate:** The official Android app maps `provision_contactsupport_title` (`"There seems to be a problem with your account."`) and `provision_contactsupport_subtitle` (`"Please contact your local customer service center."`) to `AccountContactSupportFragment`, triggered for both `"bricked"` and `"unknown"` in `FirmwareUpdateFragment.java:116` (and `"bricked"` in `SpeakerManageFragment.java:236`). It also still bundles a self-signed Sagemcom CA (`assets/icepony.cer`) that expired on **April 22, 2021**.
- **Control baseline — original V1 firmware (`1.12.6.6-s0`) works offline and completes setup online:** A third `SBDV01` unit running original V1 firmware (`1.12.6.6-s0`, boot `2.1.2`, API `1.1.0`, audio `0.3.7`, serving the original 2018–2021 cert matching `assets/icepony.cer`) has **no `provisionState` field** in `device.information`. Offline (`internet: false`), it played wired analog audio (`audio.source: "linein"`, volume `80`) with `1,197,208s` (~13.9 days) continuous uptime. After a hardware reboot (`uptime: 1011s`) on a non-Optimum cellular hotspot (`internet: true`), it **spoke setup complete aloud and transitioned `device.setup` cleanly from `"started"` to `"stopped"`** even while `upgrade` remained `"Checking for update"`, keeping Alexa (`connected / refreshed`), Bluetooth pairings, and `linein` audio working with zero bricking. This proves both that the lockout was added later in V3 (`3.2.107-p1`) and that Sagemcom's own V1 firmware already completes setup without a working Altice provisioning/update server.
- **Likely cause (inferred, not directly captured):** The most likely explanation is that units check in with Altice's server, get no answer, and lock themselves. Because the exact transition packet was not captured, this is noted as an inference rather than proof.

**Evidence & reproduction files:**
- [docs/provisioning-lockout-report.md](docs/provisioning-lockout-report.md) — Full technical report, side-by-side Unit #1/#2 comparison, sanitized RPC dumps, `tcpdump` excerpts, and TLS handshake logs.
- [docs/protocol-and-cli.md](docs/protocol-and-cli.md) — Complete JSON-RPC 2.0 protocol reference and method catalog.
- [`scripts/`](scripts/) — macOS DNS/TLS reproduction helpers ([`configure-dnsmasq.sh`](scripts/configure-dnsmasq.sh) and [`refresh-dnsmasq.sh`](scripts/refresh-dnsmasq.sh)).

## Using `amplifyctl` (CLI & Interactive Shell)

### Highlights & Requirements

- **Zero Python dependencies** — Runs on Python **3.10+** standard library only, so it works completely offline while connected to the speaker's SoftAP Wi-Fi.
- **No hardcoded LAN IPs** — Auto-discovers speakers via mDNS (`_wss._tcp`) by default for `shell` and LAN commands (falling back to SoftAP if none is found). Connection flags like `--discover`, `--softap`, `--host`, and `--json` work before or after the subcommand.
- **Guided SoftAP setup & interactive REPL** — Includes Wi-Fi provisioning, live push-notification streaming, `rpc-wizard`, and raw JSON-RPC 2.0 calls.
- **Explicit TLS controls** — Tolerates the expired local chain by default, displays the SHA-256 fingerprint (`cert`), and supports `--pin-sha256`, `--strict-tls`, `--ca-file`, and `--legacy-tls`.
- **Optional system tools:** `dns-sd` (macOS) or `avahi-browse` (Linux) for mDNS discovery; `openssl` for detailed X.509 certificate output.

### Installation / Running

Run directly from a clone with no install step:

```sh
./amplifyctl-cli --help
# or
python3 -m amplifyctl --help
```

Or install into your environment as `amplifyctl`:

```sh
pip install -e .
amplifyctl --help
```

### Quick Start

**1. SoftAP Wi-Fi Setup (first-time or after reset)**

Put the speaker into setup mode, join its open `amplify*` Wi-Fi network, and run:

```sh
./amplifyctl-cli --softap setup
```

`setup` connects to `wss://192.168.99.45:12345/ws-proxy/`, scans visible Wi-Fi networks, prompts for your SSID and passphrase, submits `network.setWirelessProfile`, watches `network.onWirelessStatusChanged`, and offers to rediscover the speaker on your LAN via mDNS.

**2. Discover & Control on Your LAN**

```sh
./amplifyctl-cli discover              # List Amplify speakers advertising _wss._tcp
./amplifyctl-cli info                  # Query device.information (auto-discovers)
./amplifyctl-cli version               # Query firmware, boot, API, and audio versions
./amplifyctl-cli net                   # Query network status
./amplifyctl-cli volume                # Read volume
./amplifyctl-cli volume 35             # Set volume
./amplifyctl-cli cert                  # Inspect TLS cert & SHA-256 fingerprint
./amplifyctl-cli info --json           # Machine-readable output (for jq, etc.)

# Pin the certificate fingerprint on subsequent connections
./amplifyctl-cli --pin-sha256 "<SHA256-FINGERPRINT>" info
```

**3. Target a Specific Speaker (optional)**

```sh
./amplifyctl-cli --host <speaker-ip> info
./amplifyctl-cli --uri wss://<speaker-ip>:<port>/ws-proxy/ version
```

**4. Interactive Shell & Raw RPC Exploration**

```sh
./amplifyctl-cli shell                 # Auto-discovers on LAN (falls back to SoftAP)
./amplifyctl-cli --softap shell        # Connect directly to SoftAP setup address
./amplifyctl-cli methods               # List all known RPC methods & notifications
./amplifyctl-cli system                # Query device.system (not in app UI)
./amplifyctl-cli wifi profiles         # List stored Wi-Fi profiles (not in app UI)
./amplifyctl-cli rpc device.system     # Send any raw JSON-RPC 2.0 request
./amplifyctl-cli watch                 # Stream live server-pushed notifications
```

<details>
<summary><strong>Interactive Shell Command Reference</strong></summary>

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

</details>

<details>
<summary><strong>Reverse-Engineering Notes & Undocumented RPC Methods</strong></summary>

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

</details>

<details>
<summary><strong>TLS Certificate Pinning & Troubleshooting</strong></summary>

Because the speaker's local TLS certificate chain is rooted in the expired 2018–2021 Sagemcom CA, `amplifyctl` disables hostname/expiry checks by default for local connections. To verify you are talking to the same speaker across sessions:

1. Read its fingerprint once with `./amplifyctl-cli --discover cert` (or `--softap cert`).
2. Pass `--pin-sha256 "<SHA256-FINGERPRINT>"` on future commands.

You can also enforce standard verification with `--strict-tls` (optionally with `--ca-file <path>`), or enable older cipher compatibility with `--legacy-tls` (`DEFAULT:@SECLEVEL=1`).

- **Cannot connect during SoftAP setup:** Confirm your computer is joined to the open `amplify*` Wi-Fi network (and disable VPNs temporarily so traffic reaches `192.168.99.45`).
- **`discover` finds no speakers:** Verify `dns-sd` (macOS) or `avahi-browse` (Linux) is available and your computer is on the same LAN/VLAN as the speaker. Use `--all` with `discover` to see all `_wss._tcp` services, or fall back to `--host <speaker-ip>`.
- **TLS handshake error on newer OpenSSL:** Retry with `--legacy-tls` to allow `@SECLEVEL=1` ciphers.
- **Need to clear Wi-Fi/Bluetooth settings without a full wipe:** Use `reset --network` or `reset --bluetooth` (each prompts for confirmation unless `--yes` is passed).

</details>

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
