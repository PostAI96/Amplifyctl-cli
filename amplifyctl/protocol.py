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
class CommandSpec:
    """Metadata for a speaker JSON-RPC 2.0 method or notification."""

    id: int
    method: str
    description: str
    kind: str  # "request" or "notification"
    ui_exposed: bool


class SocketCommand(Enum):
    """Speaker JSON-RPC methods/notifications from SocketCommand.java and WebSocketController.java."""

    # Network
    NETWORK_GET_SCAN = CommandSpec(1001, "network.getWirelessScanResult", "Scan nearby Wi-Fi networks", "request", True)
    NETWORK_GET_WIFI = CommandSpec(1002, "network.getWirelessProfiles", "List stored Wi-Fi profiles", "request", False)
    NETWORK_INFO = CommandSpec(1003, "network.information", "Get interface, wireless, and internet status", "request", True)
    NETWORK_SET_WIFI = CommandSpec(1004, "network.setWirelessProfile", "Configure and join a Wi-Fi network", "request", True)
    NETWORK_ENABLE_WIFI = CommandSpec(1005, "network.enableWirelessProfile", "Enable a stored Wi-Fi profile", "request", False)
    NETWORK_FORGET_WIFI = CommandSpec(1006, "network.forgetWirelessProfile", "Forget a stored Wi-Fi profile", "request", False)

    # Device
    DEVICE_INFO = CommandSpec(2001, "device.information", "Get device ID, name, serial, and provision state", "request", True)
    DEVICE_VERSION = CommandSpec(2002, "device.version", "Get api, audio, boot, and firmware versions", "request", True)
    DEVICE_UPDATE_INFO = CommandSpec(2003, "device.updateInformation", "Get firmware update status", "request", True)
    DEVICE_UPGRADE = CommandSpec(2004, "device.upgrade", "Trigger firmware upgrade check/install", "request", False)
    DEVICE_REBOOT = CommandSpec(2005, "device.reboot", "Reboot the speaker", "request", True)
    DEVICE_SYSTEM = CommandSpec(2006, "device.system", "Get system diagnostics/state", "request", False)
    DEVICE_RESET = CommandSpec(1234, "device.reset", "Reset device settings (all/network/bluetooth)", "request", False)

    # Notifications
    NOTI_WIRELESS_STATUS = CommandSpec(3001, "network.onWirelessStatusChanged", "Wireless connection state changed", "notification", True)
    NOTI_SETUP_STATE = CommandSpec(3002, "device.onSetupStateChanged", "Device setup state changed", "notification", False)
    NOTI_AVS_CONNECTION = CommandSpec(3003, "avs.onConnectionStateChanged", "Alexa (AVS) connection state changed", "notification", True)
    NOTI_WIFI_SCAN_CHANGED = CommandSpec(3004, "network.onWirelessScanResultChanged", "Wi-Fi scan results updated", "notification", False)
    NOTI_AUDIO_VOLUME_CHANGED = CommandSpec(5002, "audio.onVolumeChanged", "Speaker volume changed", "notification", True)

    # AVS (Alexa Voice Service)
    AVS_LOGIN = CommandSpec(4001, "avs.login", "Submit Alexa LWA authorization code", "request", True)
    AVS_STATE = CommandSpec(4002, "avs.state", "Get Alexa auth and connection state", "request", True)
    AVS_LOGOUT = CommandSpec(4003, "avs.logout", "Log out of Alexa", "request", True)

    # Audio
    AUDIO_VOLUME = CommandSpec(5001, "audio.volume", "Get or set speaker volume", "request", True)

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


COMMANDS_BY_METHOD: dict[str, SocketCommand] = {cmd.method: cmd for cmd in SocketCommand}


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
