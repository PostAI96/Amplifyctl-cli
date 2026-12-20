"""Guided SoftAP Wi-Fi provisioning workflow matching the Android app."""

from __future__ import annotations

import asyncio
import getpass
import sys
from typing import Any, Callable, TextIO

from .commands import format_kv, format_wifi_scan, get_device_info, get_network_info, scan_wifi, set_wifi_profile
from .discovery import DiscoveredSpeaker, discover_speakers
from .protocol import RpcError, SocketCommand
from .transport import AmplifyClient


def _normalize_mac(mac: str | None) -> str:
    if not mac:
        return ""
    return mac.replace(":", "").replace("-", "").strip().lower()


async def wait_for_wireless_status(
    queue: asyncio.Queue[dict[str, Any]],
    *,
    timeout: float = 45.0,
    out: TextIO = sys.stdout,
) -> str:
    """Wait for ``network.onWirelessStatusChanged`` to reach ``connected`` or ``error``."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            return "timeout"
        try:
            msg = await asyncio.wait_for(queue.get(), timeout=remaining)
        except asyncio.TimeoutError:
            return "timeout"
        if msg.get("method") != SocketCommand.NOTI_WIRELESS_STATUS.method:
            continue
        params = msg.get("params")
        if not isinstance(params, dict):
            continue
        status = str(params.get("status") or "")
        out.write(f"  [event] wireless status -> {status}\n")
        out.flush()
        if status in ("connected", "error"):
            return status


async def run_guided_setup(
    client: AmplifyClient,
    *,
    ssid: str | None = None,
    password: str | None = None,
    bssid: str | None = None,
    security: str | None = None,
    skip_rediscovery: bool = False,
    rediscover_timeout: float = 60.0,
    status_timeout: float = 45.0,
    input_fn: Callable[[str], str] = input,
    getpass_fn: Callable[[str], str] = getpass.getpass,
    out: TextIO = sys.stdout,
    connect_factory: Callable[[str], AmplifyClient] | None = None,
) -> dict[str, Any]:
    """Run the SoftAP Wi-Fi setup sequence."""
    out.write("1. Reading current speaker network info...\n")
    net_info = await get_network_info(client)
    out.write(format_kv(net_info) + "\n\n")

    hwaddr = ""
    if isinstance(net_info, dict) and isinstance(net_info.get("interface"), dict):
        hwaddr = str(net_info["interface"].get("hwaddress") or "")
    norm_hwaddr = _normalize_mac(hwaddr)
    if hwaddr:
        out.write(f"Recorded speaker hardware address: {hwaddr}\n\n")

    selected_ssid = ssid
    selected_bssid = bssid
    selected_key = password
    selected_security = security
    is_secured = True

    if not selected_ssid:
        while True:
            out.write("2. Scanning for Wi-Fi networks visible to the speaker...\n")
            results = await scan_wifi(client, retries=4, delay=1.5)
            sorted_results = sorted(results, key=lambda r: int(r.get("quality", 0) or 0), reverse=True)
            out.write(format_wifi_scan(sorted_results) + "\n")
            choice = input_fn("Select network #, 'r' to rescan, or 'm' for manual/hidden SSID: ").strip()
            if choice.lower() == "r":
                continue
            if choice.lower() == "m":
                selected_ssid = input_fn("SSID: ").strip()
                if not selected_ssid:
                    out.write("SSID cannot be empty.\n")
                    continue
                selected_bssid = input_fn("BSSID (optional, press Enter to skip): ").strip() or None
                sec_answer = input_fn("Is this network secured? [Y/n]: ").strip().lower()
                is_secured = sec_answer not in ("n", "no")
                break
            try:
                idx = int(choice)
                if 1 <= idx <= len(sorted_results):
                    net = sorted_results[idx - 1]
                    selected_ssid = str(net.get("ssid") or "")
                    selected_bssid = str(net.get("bssid") or "") or None
                    is_secured = bool(net.get("secured", True))
                    break
            except ValueError:
                pass
            out.write("Invalid selection.\n")

    if selected_key is None and is_secured:
        selected_key = getpass_fn(f"Passphrase for '{selected_ssid}': ")

    event_q = client.subscribe_events()
    try:
        out.write(f"\n3. Sending network.setWirelessProfile for '{selected_ssid}'...\n")
        try:
            set_res = await set_wifi_profile(
                client,
                selected_ssid,
                bssid=selected_bssid,
                key=selected_key,
                security=selected_security,
            )
            if set_res is not None:
                out.write(f"  Response: {set_res}\n")
        except RpcError as exc:
            out.write(f"  Failed to submit Wi-Fi profile: {exc}\n")
            return {"status": "error", "error": str(exc), "hwaddress": hwaddr, "ssid": selected_ssid}

        out.write(f"4. Waiting up to {int(status_timeout)}s for wireless status updates...\n")
        status = await wait_for_wireless_status(event_q, timeout=status_timeout, out=out)
        if status == "error":
            out.write("Speaker reported a Wi-Fi connection error.\n")
            return {"status": "error", "hwaddress": hwaddr, "ssid": selected_ssid}
        if status == "timeout":
            out.write(
                "Timed out waiting for 'connected' notification (the speaker may have already "
                "dropped SoftAP to join your home Wi-Fi).\n"
            )
        else:
            out.write("Speaker reported Wi-Fi connected!\n")
    finally:
        client.unsubscribe_events(event_q)

    outcome: dict[str, Any] = {
        "status": status,
        "hwaddress": hwaddr,
        "ssid": selected_ssid,
    }

    if skip_rediscovery:
        return outcome

    out.write(f"\n5. Switch this computer to '{selected_ssid}' (your home Wi-Fi), then press Enter to discover the speaker\n")
    answer = input_fn("   (or type 'skip' to exit): ").strip().lower()
    if answer == "skip":
        return outcome

    out.write(f"Searching mDNS (_wss._tcp) for speaker{' ' + hwaddr if hwaddr else ''} (up to {int(rediscover_timeout)}s)...\n")
    deadline = asyncio.get_running_loop().time() + rediscover_timeout
    found: DiscoveredSpeaker | None = None
    while asyncio.get_running_loop().time() < deadline:
        try:
            speakers = await asyncio.to_thread(discover_speakers, 4.0, False)
        except Exception as exc:
            out.write(f"  Discovery error: {exc}\n")
            break
        for sp in speakers:
            if not norm_hwaddr or norm_hwaddr in _normalize_mac(sp.name):
                found = sp
                break
        if found:
            break
        out.write("  Not found yet, retrying...\n")
        out.flush()
        await asyncio.sleep(2.0)

    if not found:
        out.write("Could not rediscover the speaker via mDNS. Try 'amplifyctl discover' later.\n")
        return outcome

    out.write(f"Found speaker: {found.name} at {found.ws_uri}\n")
    outcome["discovered"] = {
        "name": found.name,
        "host": found.host,
        "ip": found.ip,
        "port": found.port,
        "ws_uri": found.ws_uri,
    }

    if connect_factory is not None:
        new_client = connect_factory(found.ws_uri)
        async with new_client:
            lan_net = await get_network_info(new_client)
            lan_dev = await get_device_info(new_client)
            outcome["network"] = lan_net
            outcome["device"] = lan_dev
            out.write("\nLAN Network Info:\n" + format_kv(lan_net) + "\n")
            out.write("\nDevice Info:\n" + format_kv(lan_dev) + "\n")

    return outcome
