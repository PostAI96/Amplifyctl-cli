"""Zero-dependency mDNS discovery for Altice Amplify speakers (_wss._tcp)."""

from __future__ import annotations

import re
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass

from .protocol import MDNS_SERVICE_TYPE, SOFTAP_SSID_PREFIX, build_ws_uri

_LOOKUP_RE = re.compile(r"can be reached at\s+([^\s:]+):(\d+)", re.IGNORECASE)
_ADDR_RE = re.compile(r"\bAdd\b\s+\d+\s+\d+\s+\S+\s+(\d+\.\d+\.\d+\.\d+)\b")


@dataclass(frozen=True)
class DiscoveredSpeaker:
    """Speaker record discovered via mDNS."""

    name: str
    host: str
    ip: str
    port: int
    ws_uri: str


def parse_dnssd_browse_output(text: str) -> list[str]:
    """Parse ``dns-sd -B _wss._tcp local.`` output into unique instance names."""
    seen: set[str] = set()
    instances: list[str] = []
    for line in text.splitlines():
        parts = line.split()
        # Format: Timestamp A/R Flags if Domain Service Type Instance Name...
        # Example: 10:42:01.123  Add  3  11 local.  _wss._tcp.  amplify-AA:BB:CC:DD:EE:FF
        if len(parts) < 7 or parts[1] != "Add":
            continue
        # Match service type column (ends with _wss._tcp or _wss._tcp.)
        svc_idx = -1
        for idx, tok in enumerate(parts):
            if tok.rstrip(".") == MDNS_SERVICE_TYPE:
                svc_idx = idx
                break
        if svc_idx == -1 or svc_idx + 1 >= len(parts):
            continue
        name = line.split(parts[svc_idx], 1)[1].strip()
        if name and name not in seen:
            seen.add(name)
            instances.append(name)
    return instances


def parse_dnssd_lookup_output(text: str) -> tuple[str, int] | None:
    """Parse ``dns-sd -L`` output into ``(host, port)``."""
    match = _LOOKUP_RE.search(text)
    if not match:
        return None
    host = match.group(1).rstrip(".")
    port = int(match.group(2))
    return host, port


def _run_dnssd_collect(args: list[str], timeout: float, stop_on: re.Pattern[str] | None = None) -> str:
    """Run ``dns-sd`` (which never exits on its own) and stop cleanly."""
    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    output_lines: list[str] = []
    deadline = time.monotonic() + timeout
    assert proc.stdout is not None
    try:
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            # Use a short read loop via select where available (macOS/POSIX).
            import select

            ready, _, _ = select.select([proc.stdout], [], [], min(0.2, remaining))
            if ready:
                line = proc.stdout.readline()
                if not line:
                    break
                output_lines.append(line)
                if stop_on and stop_on.search(line):
                    break
    finally:
        proc.terminate()
        try:
            rest, _ = proc.communicate(timeout=1.5)
            if rest:
                output_lines.append(rest)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
    return "".join(output_lines)


def _resolve_ipv4(host: str, port: int, dnssd_bin: str | None = None) -> str:
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        if infos:
            return str(infos[0][4][0])
    except OSError:
        pass
    if dnssd_bin:
        out = _run_dnssd_collect([dnssd_bin, "-G", "v4", host], timeout=1.5, stop_on=_ADDR_RE)
        match = _ADDR_RE.search(out)
        if match:
            return match.group(1)
    return host


def _discover_avahi(timeout: float, include_all: bool) -> list[DiscoveredSpeaker]:
    avahi_bin = shutil.which("avahi-browse")
    if not avahi_bin:
        raise RuntimeError(
            "Neither 'dns-sd' (macOS) nor 'avahi-browse' (Linux) is available for mDNS discovery."
        )
    proc = subprocess.run(
        [avahi_bin, "-rpt", MDNS_SERVICE_TYPE],
        capture_output=True,
        text=True,
        timeout=max(2.0, timeout + 2.0),
        check=False,
    )
    results: list[DiscoveredSpeaker] = []
    seen: set[tuple[str, int]] = set()
    for line in proc.stdout.splitlines():
        if not line.startswith("="):
            continue
        fields = line.split(";")
        if len(fields) < 9:
            continue
        name, host, ip, port_str = fields[3], fields[6], fields[7], fields[8]
        if not include_all and SOFTAP_SSID_PREFIX not in name.lower():
            continue
        try:
            port = int(port_str)
        except ValueError:
            continue
        key = (ip, port)
        if key in seen:
            continue
        seen.add(key)
        results.append(
            DiscoveredSpeaker(
                name=name,
                host=host,
                ip=ip,
                port=port,
                ws_uri=build_ws_uri(ip, port),
            )
        )
    return results


def discover_speakers(timeout: float = 4.0, include_all: bool = False) -> list[DiscoveredSpeaker]:
    """Browse ``_wss._tcp`` via mDNS and return discovered Amplify speakers."""
    dnssd_bin = shutil.which("dns-sd")
    if not dnssd_bin:
        return _discover_avahi(timeout, include_all)

    browse_out = _run_dnssd_collect(
        [dnssd_bin, "-B", MDNS_SERVICE_TYPE, "local."],
        timeout=timeout,
    )
    names = parse_dnssd_browse_output(browse_out)
    if not include_all:
        names = [n for n in names if SOFTAP_SSID_PREFIX in n.lower()]

    speakers: list[DiscoveredSpeaker] = []
    for name in names:
        lookup_out = _run_dnssd_collect(
            [dnssd_bin, "-L", name, MDNS_SERVICE_TYPE, "local."],
            timeout=2.5,
            stop_on=_LOOKUP_RE,
        )
        parsed = parse_dnssd_lookup_output(lookup_out)
        if not parsed:
            continue
        host, port = parsed
        ip = _resolve_ipv4(host, port, dnssd_bin=dnssd_bin)
        speakers.append(
            DiscoveredSpeaker(
                name=name,
                host=host,
                ip=ip,
                port=port,
                ws_uri=build_ws_uri(ip, port),
            )
        )
    return speakers
