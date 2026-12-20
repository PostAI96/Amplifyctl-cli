# Amplifyctl-cli

A zero-dependency Python 3 CLI and interactive shell for setting up, configuring, and exploring **Altice Amplify** speakers over their local JSON-RPC 2.0 `wss://` interface.

## Why This Exists

The official Altice Amplify companion app ships with a bundled Sagemcom CA certificate (`assets/icepony.cer`) that expired on **April 22, 2021**, making standard setup and troubleshooting unreliable. All Wi-Fi provisioning and local speaker control actually happens directly over Secure WebSocket (`wss://<ip>:<port>/ws-proxy/`) with JSON-RPC 2.0—no cloud service is required.

`amplifyctl` speaks that local protocol directly, handles the expired certificate safely (with optional SHA-256 certificate pinning), supports mDNS discovery, and exposes methods present in the app protocol that were never wired into the UI.

## Requirements

- **Python 3.10+** (standard library only — zero external Python dependencies)
- Optional system tools:
  - `dns-sd` (macOS built-in) or `avahi-browse` (Linux) for mDNS `_wss._tcp` discovery
  - `openssl` for displaying detailed X.509 certificate fields in `cert`

## Quick Start

Run directly via `./amplifyctl-cli` or `python3 -m amplifyctl`.

### 1. SoftAP Wi-Fi Setup
Put the speaker in setup mode, join its open `amplify*` Wi-Fi network, and run:
```sh
./amplifyctl-cli --softap setup
```
This connects to `wss://192.168.99.45:12345/ws-proxy/`, records the speaker's hardware address, scans visible Wi-Fi networks, submits `network.setWirelessProfile`, monitors `network.onWirelessStatusChanged`, and then optionally rediscovers the speaker on your home Wi-Fi via mDNS.

### 2. Discover & Control on Your LAN
```sh
# Discover speakers advertising _wss._tcp
./amplifyctl-cli discover

# Auto-discover or target a specific speaker IP
./amplifyctl-cli --discover info
./amplifyctl-cli --host 192.168.1.50 version
./amplifyctl-cli --host 192.168.1.50 net
./amplifyctl-cli --host 192.168.1.50 volume
./amplifyctl-cli --host 192.168.1.50 volume 35

# Inspect the speaker's TLS certificate and SHA-256 fingerprint
./amplifyctl-cli --host 192.168.1.50 cert

# Pin that fingerprint on subsequent connections
./amplifyctl-cli --host 192.168.1.50 --pin-sha256 "AA:BB:..." info
```

### 3. Interactive Shell & Raw RPC Exploration
```sh
./amplifyctl-cli --softap shell
# or on LAN:
./amplifyctl-cli --discover shell
```
Useful exploration commands:
```sh
./amplifyctl-cli methods                              # List known RPC methods & notifications
./amplifyctl-cli --host 192.168.1.50 system           # Query device.system (not in app UI)
./amplifyctl-cli --host 192.168.1.50 wifi profiles    # List stored Wi-Fi profiles (not in app UI)
./amplifyctl-cli --host 192.168.1.50 rpc device.system
./amplifyctl-cli --host 192.168.1.50 watch            # Stream live push notifications
```

## Testing

The test suite uses an in-process mock TLS WebSocket server and requires no speaker hardware or third-party packages:

```sh
python3 -m unittest discover -s tests -v
```

## Documentation

See [docs/protocol-and-cli.md](docs/protocol-and-cli.md) for the full JSON-RPC 2.0 protocol reference, method catalog, and usage examples.
