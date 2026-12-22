"""Protocol constants and JSON-RPC 2.0 command catalog for Altice Amplify."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any
from urllib.parse import urlparse

SOFTAP_SSID_PREFIX = "amplify"
SOFTAP_HOST = "192.168.99.45"
SOFTAP_PORT = 12345
WS_PATH = "/ws-proxy/"
MDNS_SERVICE_TYPE = "_wss._tcp"
DEFAULT_BASIC_AUTH = "admin:admin"
DEFAULT_SOFTAP_URI = f"wss://{SOFTAP_HOST}:{SOFTAP_PORT}{WS_PATH}"


@dataclass(frozen=True)
class ParamSpec:
    """Metadata describing a JSON-RPC parameter for the interactive wizard."""

    name: str
    param_type: str  # "str", "int", "bool", "secret", "json"
    description: str
    required: bool = False
    default: Any = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class CommandSpec:
    """Metadata for a speaker JSON-RPC 2.0 method or notification."""

    id: int
    method: str
    description: str
    kind: str  # "request" or "notification"
    ui_exposed: bool
    category: str = "General"
    params: tuple[ParamSpec, ...] = ()
    supports_get: bool = True
    confirm: bool = False


class SocketCommand(Enum):
    """Speaker JSON-RPC methods/notifications from APK and live speaker probing."""

    # Network
    NETWORK_INFO = CommandSpec(
        1003,
        "network.information",
        "Get interface, wireless, and internet status",
        "request",
        True,
        category="Network",
    )
    NETWORK_GET_SCAN = CommandSpec(
        1001,
        "network.getWirelessScanResult",
        "Scan nearby Wi-Fi networks",
        "request",
        True,
        category="Network",
    )
    NETWORK_GET_WIFI = CommandSpec(
        1002,
        "network.getWirelessProfiles",
        "List stored Wi-Fi profiles",
        "request",
        False,
        category="Network",
    )
    NETWORK_SET_WIFI = CommandSpec(
        1004,
        "network.setWirelessProfile",
        "Configure and join a Wi-Fi network",
        "request",
        True,
        category="Network",
        supports_get=False,
        params=(
            ParamSpec("ssid", "str", "Wi-Fi network SSID", required=True),
            ParamSpec("key", "secret", "Wi-Fi passphrase (blank for open network)"),
            ParamSpec("bssid", "str", "Access point BSSID (optional)"),
            ParamSpec("security", "str", "Security type (optional)"),
        ),
    )
    NETWORK_ENABLE_WIFI = CommandSpec(
        1005,
        "network.enableWirelessProfile",
        "Enable a stored Wi-Fi profile",
        "request",
        False,
        category="Network",
        supports_get=False,
        params=(ParamSpec("ssid", "str", "Stored profile SSID (optional)"),),
    )
    NETWORK_FORGET_WIFI = CommandSpec(
        1006,
        "network.forgetWirelessProfile",
        "Forget a stored Wi-Fi profile",
        "request",
        False,
        category="Network",
        supports_get=False,
        params=(ParamSpec("ssid", "str", "Stored profile SSID (optional)"),),
    )

    # Device
    DEVICE_INFO = CommandSpec(
        2001,
        "device.information",
        "Get device ID, name, serial, and provision state",
        "request",
        True,
        category="Device",
    )
    DEVICE_VERSION = CommandSpec(
        2002,
        "device.version",
        "Get api, audio, boot, and firmware versions",
        "request",
        True,
        category="Device",
    )
    DEVICE_SYSTEM = CommandSpec(
        2006,
        "device.system",
        "Get system diagnostics/state",
        "request",
        False,
        category="Device",
    )
    DEVICE_PROPERTIES = CommandSpec(
        2008,
        "device.properties",
        "Get or set device standby/analytics properties (discovered on live speaker)",
        "request",
        False,
        category="Device",
        supports_get=True,
        params=(
            ParamSpec("lowEnergyDelay", "int", "Low-energy standby delay (seconds)"),
            ParamSpec("analytics", "bool", "Telemetry/analytics enabled"),
        ),
    )
    DEVICE_SETUP = CommandSpec(
        2007,
        "device.setup",
        "Get or set device setup state (discovered on live speaker)",
        "request",
        False,
        category="Device",
        supports_get=True,
        params=(
            ParamSpec(
                "state",
                "str",
                "Setup state",
                choices=("started", "connected", "stopped"),
            ),
        ),
    )
    DEVICE_UPDATE_INFO = CommandSpec(
        2003,
        "device.updateInformation",
        "Get firmware update status",
        "request",
        True,
        category="Device",
    )
    DEVICE_UPGRADE = CommandSpec(
        2004,
        "device.upgrade",
        "Trigger firmware upgrade check/install",
        "request",
        False,
        category="Device",
        confirm=True,
    )
    DEVICE_REBOOT = CommandSpec(
        2005,
        "device.reboot",
        "Reboot the speaker",
        "request",
        True,
        category="Device",
        confirm=True,
    )
    DEVICE_RESET = CommandSpec(
        1234,
        "device.reset",
        "Reset device settings (all/network/bluetooth)",
        "request",
        False,
        category="Device",
        supports_get=False,
        confirm=True,
        params=(
            ParamSpec("all", "bool", "Reset all settings", default=False),
            ParamSpec("network", "bool", "Reset Wi-Fi/network settings", default=False),
            ParamSpec("bluetooth", "bool", "Reset Bluetooth pairings", default=False),
        ),
    )

    # Audio
    AUDIO_VOLUME = CommandSpec(
        5001,
        "audio.volume",
        "Get or set speaker/alerts volume",
        "request",
        True,
        category="Audio",
        supports_get=True,
        params=(
            ParamSpec("speaker", "int", "Speaker volume (0-100)"),
            ParamSpec("alerts", "int", "Alerts volume (0-100)"),
        ),
    )
    AUDIO_SOURCE = CommandSpec(
        5003,
        "audio.source",
        "Get or set active audio input source (discovered on live speaker)",
        "request",
        False,
        category="Audio",
        supports_get=True,
        params=(
            ParamSpec(
                "type",
                "str",
                "Input source type",
                choices=("none", "streaming", "linein", "spdifin", "wireless"),
            ),
        ),
    )
    AUDIO_MUTE = CommandSpec(
        5004,
        "audio.mute",
        "Get or set speaker mute state (discovered on live speaker)",
        "request",
        False,
        category="Audio",
        supports_get=True,
        params=(ParamSpec("enabled", "bool", "Mute enabled"),),
    )
    AUDIO_CAPABILITIES = CommandSpec(
        5005,
        "audio.capabilities",
        "Get supported audio presets and input sources",
        "request",
        False,
        category="Audio",
    )
    AUDIO_PROPERTIES = CommandSpec(
        5006,
        "audio.properties",
        "Get or set audio modes and Devialet sound presets (discovered on live speaker)",
        "request",
        False,
        category="Audio",
        supports_get=True,
        params=(
            ParamSpec("hoh", "bool", "Hard-of-hearing mode enabled"),
            ParamSpec("nightMode", "bool", "Night mode enabled"),
            ParamSpec("kidMode", "bool", "Kid mode enabled"),
            ParamSpec(
                "preset",
                "json",
                'Sound presets JSON, e.g. {"music":"Music Fidelity","tv":"TV Movies"}',
            ),
        ),
    )

    # Bluetooth
    BLUETOOTH_STATE = CommandSpec(
        7001,
        "bluetooth.state",
        "Get or set Bluetooth enabled/discoverable state (discovered on live speaker)",
        "request",
        False,
        category="Bluetooth",
        supports_get=True,
        params=(
            ParamSpec("enabled", "bool", "Bluetooth radio enabled"),
            ParamSpec("visible", "bool", "Bluetooth discoverable/visible"),
        ),
    )
    BLUETOOTH_INFO = CommandSpec(
        7002,
        "bluetooth.information",
        "Get Bluetooth hardware address/info (discovered on live speaker)",
        "request",
        False,
        category="Bluetooth",
    )
    BLUETOOTH_DEVICES = CommandSpec(
        7003,
        "bluetooth.devices",
        "List paired/known Bluetooth devices (discovered on live speaker)",
        "request",
        False,
        category="Bluetooth",
    )

    # Player
    PLAYER_STATE = CommandSpec(
        8001,
        "player.state",
        "Get playback state (discovered on live speaker)",
        "request",
        False,
        category="Player",
    )
    PLAYER_METADATA = CommandSpec(
        8002,
        "player.metadata",
        "Get current track metadata (discovered on live speaker)",
        "request",
        False,
        category="Player",
    )
    PLAYER_PLAY = CommandSpec(
        8003,
        "player.play",
        "Resume/start playback (discovered on live speaker)",
        "request",
        False,
        category="Player",
    )
    PLAYER_PAUSE = CommandSpec(
        8004,
        "player.pause",
        "Pause playback (discovered on live speaker)",
        "request",
        False,
        category="Player",
    )
    PLAYER_NEXT = CommandSpec(
        8005,
        "player.next",
        "Skip to next track (discovered on live speaker)",
        "request",
        False,
        category="Player",
    )
    PLAYER_PREVIOUS = CommandSpec(
        8006,
        "player.previous",
        "Skip to previous track (discovered on live speaker)",
        "request",
        False,
        category="Player",
    )
    PLAYER_POSITION = CommandSpec(
        8007,
        "player.position",
        "Get current playback position",
        "request",
        False,
        category="Player",
    )

    # Group
    GROUP_STATE = CommandSpec(
        9001,
        "group.state",
        "Get speaker group/multiroom state (discovered on live speaker)",
        "request",
        False,
        category="Group",
    )
    GROUP_PROPERTIES = CommandSpec(
        9002,
        "group.properties",
        "Get or set multiroom latency correction properties (discovered on live speaker)",
        "request",
        False,
        category="Group",
        supports_get=True,
        params=(
            ParamSpec("correction", "bool", "Multiroom latency correction enabled"),
            ParamSpec("latency", "int", "Group latency offset (ms)"),
        ),
    )

    # AVS (Alexa Voice Service)
    AVS_STATE = CommandSpec(
        4002,
        "avs.state",
        "Get Alexa auth and connection state",
        "request",
        True,
        category="Alexa / AVS",
    )
    AVS_LOGIN = CommandSpec(
        4001,
        "avs.login",
        "Submit Alexa LWA authorization code",
        "request",
        True,
        category="Alexa / AVS",
        supports_get=True,
        params=(
            ParamSpec("client_id", "str", "LWA client ID"),
            ParamSpec("code", "str", "LWA authorization code"),
            ParamSpec("redirect_uri", "str", "LWA redirect URI"),
        ),
    )
    AVS_LOGOUT = CommandSpec(
        4003,
        "avs.logout",
        "Log out of Alexa",
        "request",
        True,
        category="Alexa / AVS",
        confirm=True,
    )
    AVS_SETTINGS = CommandSpec(
        4004,
        "avs.settings",
        "Get or set Alexa language settings",
        "request",
        False,
        category="Alexa / AVS",
        supports_get=True,
        params=(ParamSpec("language", "str", "AVS locale/language (e.g. en-US)"),),
    )
    AVS_PROPERTIES = CommandSpec(
        4005,
        "avs.properties",
        "Get or set Alexa properties (discovered on live speaker)",
        "request",
        False,
        category="Alexa / AVS",
        supports_get=True,
        params=(ParamSpec("language", "str", "AVS locale/language (e.g. en-US)"),),
    )

    # Voice
    VOICE_STATE = CommandSpec(
        6001,
        "voice.state",
        "Get voice assistant speaking/listening state (discovered on live speaker)",
        "request",
        False,
        category="Voice",
    )
    VOICE_PROPERTIES = CommandSpec(
        6002,
        "voice.properties",
        "Get or set microphone privacy and voice notifications (discovered on live speaker)",
        "request",
        False,
        category="Voice",
        supports_get=True,
        params=(
            ParamSpec("privacy", "bool", "Microphone privacy enabled"),
            ParamSpec("notification", "bool", "Voice notification chimes enabled"),
        ),
    )

    # Notifications
    NOTI_WIRELESS_STATUS = CommandSpec(
        3001,
        "network.onWirelessStatusChanged",
        "Wireless connection state changed",
        "notification",
        True,
        category="Notifications",
    )
    NOTI_SETUP_STATE = CommandSpec(
        3002,
        "device.onSetupStateChanged",
        "Device setup state changed",
        "notification",
        False,
        category="Notifications",
    )
    NOTI_AVS_CONNECTION = CommandSpec(
        3003,
        "avs.onConnectionStateChanged",
        "Alexa (AVS) connection state changed",
        "notification",
        True,
        category="Notifications",
    )
    NOTI_WIFI_SCAN_CHANGED = CommandSpec(
        3004,
        "network.onWirelessScanResultChanged",
        "Wi-Fi scan results updated",
        "notification",
        False,
        category="Notifications",
    )
    NOTI_AUDIO_VOLUME_CHANGED = CommandSpec(
        5002,
        "audio.onVolumeChanged",
        "Speaker volume changed",
        "notification",
        True,
        category="Notifications",
    )

    @property
    def id(self) -> int:
        return self.value.id

    @property
    def method(self) -> str:
        return self.value.method

    @property
    def description(self) -> str:
        return self.value.description

    @property
    def kind(self) -> str:
        return self.value.kind

    @property
    def ui_exposed(self) -> bool:
        return self.value.ui_exposed

    @property
    def category(self) -> str:
        return self.value.category

    @property
    def params(self) -> tuple[ParamSpec, ...]:
        return self.value.params

    @property
    def supports_get(self) -> bool:
        return self.value.supports_get

    @property
    def confirm(self) -> bool:
        return self.value.confirm


COMMANDS_BY_METHOD: dict[str, SocketCommand] = {cmd.method: cmd for cmd in SocketCommand}

CATEGORY_ORDER: tuple[str, ...] = (
    "Network",
    "Device",
    "Audio",
    "Bluetooth",
    "Player",
    "Group",
    "Alexa / AVS",
    "Voice",
)


def list_request_commands(filter_text: str | None = None) -> list[SocketCommand]:
    """Return all JSON-RPC request commands in category order, optionally filtered."""
    needle = (filter_text or "").strip().lower()
    order_index = {cat: idx for idx, cat in enumerate(CATEGORY_ORDER)}
    reqs = [cmd for cmd in SocketCommand if cmd.kind == "request"]
    if needle:
        reqs = [
            cmd
            for cmd in reqs
            if needle in cmd.category.lower()
            or needle in cmd.method.lower()
            or needle in cmd.description.lower()
        ]
    reqs.sort(key=lambda c: order_index.get(c.category, len(CATEGORY_ORDER)))
    return reqs


class RpcError(Exception):
    """Raised when the speaker returns a JSON-RPC 2.0 error object."""

    def __init__(self, code: Any, message: str, raw: dict[str, Any] | None = None) -> None:
        self.code = code
        self.message = message
        self.raw = raw or {}
        super().__init__(f"JSON-RPC error {code}: {message}")


def build_ws_uri(host: str, port: int = SOFTAP_PORT, path: str = WS_PATH, scheme: str = "wss") -> str:
    """Build a WebSocket URI for the speaker, bracketing IPv6 literals if needed."""
    clean_host = host.strip()
    if ":" in clean_host and not clean_host.startswith("["):
        clean_host = f"[{clean_host}]"
    clean_path = path if path.startswith("/") else f"/{path}"
    return f"{scheme}://{clean_host}:{port}{clean_path}"


def parse_ws_uri(uri: str) -> tuple[str, str, int, str]:
    """Parse a ws/wss URI into (scheme, host, port, path)."""
    parsed = urlparse(uri)
    scheme = parsed.scheme.lower()
    if scheme not in ("ws", "wss"):
        raise ValueError(f"Unsupported WebSocket scheme in URI: {uri!r}")
    if not parsed.hostname:
        raise ValueError(f"Missing hostname in WebSocket URI: {uri!r}")
    port = parsed.port
    if port is None:
        port = 443 if scheme == "wss" else 80
    path = parsed.path or WS_PATH
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return scheme, parsed.hostname, port, path
