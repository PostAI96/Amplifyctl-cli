"""High-level speaker command wrappers and formatters."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from .protocol import RpcError, SocketCommand
from .transport import AmplifyClient


async def get_device_info(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.DEVICE_INFO.method, req_id=SocketCommand.DEVICE_INFO.id)


async def get_device_version(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.DEVICE_VERSION.method, req_id=SocketCommand.DEVICE_VERSION.id)


async def get_device_system(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.DEVICE_SYSTEM.method, req_id=SocketCommand.DEVICE_SYSTEM.id)


async def get_update_info(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.DEVICE_UPDATE_INFO.method, req_id=SocketCommand.DEVICE_UPDATE_INFO.id)


async def start_upgrade(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.DEVICE_UPGRADE.method, req_id=SocketCommand.DEVICE_UPGRADE.id)


async def reboot(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.DEVICE_REBOOT.method, req_id=SocketCommand.DEVICE_REBOOT.id)


async def reset(
    client: AmplifyClient,
    *,
    all_flag: bool = False,
    network: bool = False,
    bluetooth: bool = False,
) -> Any:
    params = {
        "all": bool(all_flag),
        "network": bool(network),
        "bluetooth": bool(bluetooth),
    }
    return await client.call(SocketCommand.DEVICE_RESET.method, params, req_id=SocketCommand.DEVICE_RESET.id)


async def get_network_info(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.NETWORK_INFO.method, req_id=SocketCommand.NETWORK_INFO.id)


async def scan_wifi(client: AmplifyClient, *, retries: int = 3, delay: float = 1.0) -> list[dict[str, Any]]:
    last_err: RpcError | None = None
    for attempt in range(max(1, retries)):
        try:
            res = await client.call(SocketCommand.NETWORK_GET_SCAN.method, req_id=SocketCommand.NETWORK_GET_SCAN.id)
            if isinstance(res, list):
                return res
            return []
        except RpcError as exc:
            last_err = exc
            if attempt + 1 < retries:
                await asyncio.sleep(delay)
    if last_err is not None:
        raise last_err
    return []


async def get_wifi_profiles(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.NETWORK_GET_WIFI.method, req_id=SocketCommand.NETWORK_GET_WIFI.id)


async def set_wifi_profile(
    client: AmplifyClient,
    ssid: str,
    *,
    bssid: str | None = None,
    key: str | None = None,
    security: str | None = None,
) -> Any:
    params = {
        "ssid": ssid,
        "bssid": bssid,
        "key": key,
        "security": security,
    }
    return await client.call(SocketCommand.NETWORK_SET_WIFI.method, params, req_id=SocketCommand.NETWORK_SET_WIFI.id)


async def enable_wifi_profile(client: AmplifyClient, params: Any) -> Any:
    return await client.call(
        SocketCommand.NETWORK_ENABLE_WIFI.method,
        params,
        req_id=SocketCommand.NETWORK_ENABLE_WIFI.id,
    )


async def forget_wifi_profile(client: AmplifyClient, params: Any) -> Any:
    return await client.call(
        SocketCommand.NETWORK_FORGET_WIFI.method,
        params,
        req_id=SocketCommand.NETWORK_FORGET_WIFI.id,
    )


async def get_volume(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.AUDIO_VOLUME.method, req_id=SocketCommand.AUDIO_VOLUME.id)


async def set_volume(client: AmplifyClient, level: int) -> Any:
    if level < 0 or level > 100:
        raise ValueError("Volume must be between 0 and 100")
    return await client.call(
        SocketCommand.AUDIO_VOLUME.method,
        {"speaker": int(level)},
        req_id=SocketCommand.AUDIO_VOLUME.id,
    )


async def get_avs_state(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.AVS_STATE.method, req_id=SocketCommand.AVS_STATE.id)


async def avs_logout(client: AmplifyClient) -> Any:
    return await client.call(SocketCommand.AVS_LOGOUT.method, req_id=SocketCommand.AVS_LOGOUT.id)


async def raw_rpc(client: AmplifyClient, method: str, params: Any = None) -> Any:
    return await client.call(method, params)


def format_json(data: Any) -> str:
    return json.dumps(data, indent=2, sort_keys=False)


def format_kv(data: Any, indent: int = 0) -> str:
    """Pretty-format nested dicts/lists as readable key-value lines."""
    pad = " " * indent
    if isinstance(data, dict):
        if not data:
            return f"{pad}(empty)"
        lines: list[str] = []
        width = max((len(str(k)) for k in data.keys()), default=0)
        for k, v in data.items():
            if isinstance(v, (dict, list)):
                lines.append(f"{pad}{k}:")
                lines.append(format_kv(v, indent + 2))
            else:
                lines.append(f"{pad}{str(k):<{width}} : {v}")
        return "\n".join(lines)
    if isinstance(data, list):
        if not data:
            return f"{pad}(empty)"
        return "\n".join(f"{pad}- {item}" if not isinstance(item, (dict, list)) else format_kv(item, indent + 2) for item in data)
    return f"{pad}{data}"


def format_wifi_scan(results: list[dict[str, Any]]) -> str:
    if not results:
        return "No Wi-Fi networks found."
    sorted_res = sorted(results, key=lambda r: int(r.get("quality", 0) or 0), reverse=True)
    lines = [f"{'#':>3}  {'SSID':<32} {'BSSID':<18} {'SEC':<4} {'QUAL':>4}  STATUS"]
    lines.append("-" * 78)
    for idx, item in enumerate(sorted_res, start=1):
        ssid = str(item.get("ssid") or "<hidden>")
        bssid = str(item.get("bssid") or "")
        sec = "yes" if item.get("secured") else "no"
        qual = item.get("quality", "")
        status = str(item.get("status") or "")
        lines.append(f"{idx:>3}  {ssid[:32]:<32} {bssid:<18} {sec:<4} {str(qual):>4}  {status}")
    return "\n".join(lines)
