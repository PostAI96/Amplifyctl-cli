"""Command-line interface and interactive shell for Altice Amplify."""

from __future__ import annotations

import argparse
import asyncio
import cmd
import json
import shlex
import sys
import threading
from typing import Any, Callable

from . import __version__
from . import commands
from .discovery import DiscoveredSpeaker, discover_speakers
from .protocol import DEFAULT_BASIC_AUTH, DEFAULT_SOFTAP_URI, SOFTAP_PORT, RpcError, SocketCommand, build_ws_uri
from .setup import run_guided_setup
from .transport import AmplifyClient
from .wizard import run_rpc_wizard


def _confirm(prompt: str, assume_yes: bool = False) -> bool:
    if assume_yes:
        return True
    try:
        answer = input(f"{prompt} [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in ("y", "yes")


def _parse_json_arg(raw: str | None) -> Any:
    if raw is None or not raw.strip():
        return None
    return json.loads(raw)


def _format_exc(exc: BaseException, *, uri: str | None = None, timeout: float | None = None) -> str:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        if uri and timeout is not None:
            return f"Timed out connecting to {uri} after {timeout:g}s"
        if uri:
            return f"Timed out connecting to {uri}"
        return "Operation timed out"
    msg = str(exc)
    return msg if msg else type(exc).__name__


def _resolve_target_uri(args: argparse.Namespace) -> str:
    if getattr(args, "uri", None):
        return str(args.uri)
    if getattr(args, "host", None):
        return build_ws_uri(str(args.host), int(args.port))
    if getattr(args, "softap", False):
        return DEFAULT_SOFTAP_URI

    discover_timeout = float(getattr(args, "discover_timeout", 2.5))
    if getattr(args, "discover", False):
        speakers = discover_speakers(timeout=discover_timeout)
        if not speakers:
            raise RuntimeError("No Amplify speakers found via mDNS (_wss._tcp). Use --softap or --host.")
        if len(speakers) > 1:
            sys.stderr.write("Multiple speakers found; using the first one:\n")
            for idx, sp in enumerate(speakers, 1):
                sys.stderr.write(f"  {idx}. {sp.name} ({sp.ws_uri})\n")
        return speakers[0].ws_uri

    if getattr(args, "command", None) == "setup":
        return DEFAULT_SOFTAP_URI

    # Default for shell and LAN commands: try mDNS first, then fall back to SoftAP.
    try:
        speakers = discover_speakers(timeout=discover_timeout)
    except Exception:
        speakers = []
    if speakers:
        if len(speakers) > 1:
            sys.stderr.write("Multiple speakers found; using the first one:\n")
            for idx, sp in enumerate(speakers, 1):
                sys.stderr.write(f"  {idx}. {sp.name} ({sp.ws_uri})\n")
        return speakers[0].ws_uri
    sys.stderr.write(
        f"No Amplify speaker found via mDNS; falling back to SoftAP ({DEFAULT_SOFTAP_URI})...\n"
    )
    return DEFAULT_SOFTAP_URI


def _make_client_factory(args: argparse.Namespace) -> Callable[[str], AmplifyClient]:
    auth = None if args.auth == "" else args.auth

    def factory(uri: str) -> AmplifyClient:
        return AmplifyClient(
            uri,
            auth=auth,
            strict_tls=bool(args.strict_tls),
            ca_file=args.ca_file,
            legacy_tls=bool(args.legacy_tls),
            pin_sha256=args.pin_sha256,
            timeout=float(args.timeout),
        )

    return factory


def _print_result(data: Any, *, as_json: bool = False, formatter: Callable[[Any], str] | None = None) -> None:
    if as_json:
        print(commands.format_json(data))
    elif formatter is not None:
        print(formatter(data))
    else:
        print(commands.format_kv(data))


def _print_speakers(speakers: list[DiscoveredSpeaker], *, as_json: bool = False) -> None:
    if as_json:
        payload = [
            {"name": s.name, "host": s.host, "ip": s.ip, "port": s.port, "ws_uri": s.ws_uri}
            for s in speakers
        ]
        print(commands.format_json(payload))
        return
    if not speakers:
        print("No speakers discovered.")
        return
    print(f"{'NAME':<36} {'IP':<16} {'PORT':>5}  URI")
    print("-" * 92)
    for sp in speakers:
        print(f"{sp.name[:36]:<36} {sp.ip:<16} {sp.port:>5}  {sp.ws_uri}")


class _BackgroundLoop:
    """Runs an asyncio event loop on a daemon thread for the synchronous Cmd REPL."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="amplifyctl-loop", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()
        pending = asyncio.all_tasks(self.loop)
        for task in pending:
            task.cancel()
        if pending:
            self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self.loop.close()

    def run(self, coro: Any, timeout: float | None = None) -> Any:
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return fut.result(timeout=timeout)

    def stop(self) -> None:
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=2.0)


class AmplifyShell(cmd.Cmd):
    """Interactive REPL shell backed by a persistent AmplifyClient."""

    identchars = cmd.Cmd.identchars + "-"
    intro = "Altice Amplify interactive shell. Type 'help' for commands, 'rpc-wizard' for guided RPC menu, 'quit' to exit."
    prompt = "amplify> "

    def __init__(
        self,
        uri: str,
        client_factory: Callable[[str], AmplifyClient],
        *,
        as_json: bool = False,
    ) -> None:
        super().__init__()
        self._bg = _BackgroundLoop()
        self._uri = uri
        self._factory = client_factory
        self._as_json = as_json
        self._events_on = True
        self._client = self._factory(uri)
        self._client.add_event_callback(self._on_event)

    def _on_event(self, msg: dict[str, Any]) -> None:
        if not self._events_on:
            return
        method = msg.get("method")
        if method:
            print(f"\n[event] {method}: {json.dumps(msg.get('params'))}")
        else:
            print(f"\n[msg] {json.dumps(msg)}")
        sys.stdout.write(self.prompt)
        sys.stdout.flush()

    def connect(self) -> None:
        self._bg.run(self._client.connect())
        fp = self._client.peer_sha256
        print(f"Connected to {self._uri}")
        if fp:
            print(f"Peer cert SHA-256: {fp}")

    def close(self) -> None:
        try:
            self._bg.run(self._client.close(), timeout=3.0)
        except Exception:
            pass
        self._bg.stop()

    def _exec(self, coro: Any, formatter: Callable[[Any], str] | None = None) -> None:
        try:
            res = self._bg.run(coro)
            if res is not None:
                _print_result(res, as_json=self._as_json, formatter=formatter)
            else:
                print("OK")
        except (RpcError, ValueError, RuntimeError, ConnectionError, asyncio.TimeoutError) as exc:
            print(f"Error: {_format_exc(exc)}")
        except json.JSONDecodeError as exc:
            print(f"Invalid JSON: {exc}")

    def emptyline(self) -> bool:
        return False

    def onecmd(self, line: str) -> bool:
        cmd_name, arg, _ = self.parseline(line)
        if cmd_name == "rpc-wizard":
            self.do_rpc_wizard(arg or "")
            return False
        return super().onecmd(line)

    def completenames(self, text: str, *ignored: Any) -> list[str]:
        names = super().completenames(text, *ignored)
        out: list[str] = []
        for name in names:
            out.append("rpc-wizard" if name == "rpc_wizard" else name)
        if "rpc-wizard".startswith(text) and "rpc-wizard" not in out:
            out.append("rpc-wizard")
        return out

    def do_help(self, arg: str) -> None:
        if arg.strip() == "rpc-wizard":
            super().do_help("rpc_wizard")
            return
        super().do_help(arg)

    def do_status(self, _arg: str) -> None:
        """Show connection status, URI, and peer certificate fingerprint."""
        state = "connected" if self._client.connected else "disconnected"
        print(f"State : {state}")
        print(f"URI   : {self._uri}")
        if self._client.peer_sha256:
            print(f"SHA256: {self._client.peer_sha256}")
        print(f"Events: {'on' if self._events_on else 'off'}")

    def do_reconnect(self, arg: str) -> None:
        """Reconnect to the current URI or a new URI: reconnect [wss://host:port/ws-proxy/]."""
        target = arg.strip() or self._uri
        try:
            self._bg.run(self._client.close(), timeout=3.0)
        except Exception:
            pass
        self._uri = target
        self._client = self._factory(target)
        self._client.add_event_callback(self._on_event)
        try:
            self.connect()
        except Exception as exc:
            print(f"Reconnect failed: {_format_exc(exc, uri=self._uri, timeout=self._client.timeout)}")

    def do_cert(self, _arg: str) -> None:
        """Show the speaker's TLS certificate details and SHA-256 fingerprint."""
        info = self._client.peer_cert_info()
        _print_result(info, as_json=self._as_json)

    def do_info(self, _arg: str) -> None:
        """Query device.information."""
        self._exec(commands.get_device_info(self._client))

    def do_version(self, _arg: str) -> None:
        """Query device.version."""
        self._exec(commands.get_device_version(self._client))

    def do_system(self, _arg: str) -> None:
        """Query device.system (not exposed in official app UI)."""
        self._exec(commands.get_device_system(self._client))

    def do_net(self, _arg: str) -> None:
        """Query network.information."""
        self._exec(commands.get_network_info(self._client))

    def do_wifi(self, arg: str) -> None:
        """Wi-Fi commands: wifi scan | profiles | join <ssid> [key] | enable <json> | forget <json>."""
        try:
            tokens = shlex.split(arg)
        except ValueError as exc:
            print(f"Parse error: {exc}")
            return
        if not tokens:
            print("Usage: wifi scan | profiles | join <ssid> [key] | enable <json> | forget <json>")
            return
        sub = tokens[0].lower()
        if sub == "scan":
            self._exec(commands.scan_wifi(self._client), formatter=commands.format_wifi_scan)
        elif sub == "profiles":
            self._exec(commands.get_wifi_profiles(self._client))
        elif sub == "join":
            if len(tokens) < 2:
                print("Usage: wifi join <ssid> [passphrase]")
                return
            ssid = tokens[1]
            key = tokens[2] if len(tokens) >= 3 else None
            self._exec(commands.set_wifi_profile(self._client, ssid, key=key))
        elif sub == "enable":
            raw = " ".join(tokens[1:]) if len(tokens) > 1 else None
            try:
                params = _parse_json_arg(raw)
            except json.JSONDecodeError as exc:
                print(f"Invalid JSON: {exc}")
                return
            self._exec(commands.enable_wifi_profile(self._client, params))
        elif sub == "forget":
            raw = " ".join(tokens[1:]) if len(tokens) > 1 else None
            try:
                params = _parse_json_arg(raw)
            except json.JSONDecodeError as exc:
                print(f"Invalid JSON: {exc}")
                return
            self._exec(commands.forget_wifi_profile(self._client, params))
        else:
            print(f"Unknown wifi subcommand: {sub}")

    def do_volume(self, arg: str) -> None:
        """Get or set speaker volume: volume [0-100]."""
        raw = arg.strip()
        if not raw:
            self._exec(commands.get_volume(self._client))
            return
        try:
            level = int(raw)
        except ValueError:
            print("Usage: volume [0-100]")
            return
        self._exec(commands.set_volume(self._client, level))

    def do_update(self, arg: str) -> None:
        """Firmware update commands: update status | start."""
        sub = (arg.strip().lower() or "status")
        if sub == "status":
            self._exec(commands.get_update_info(self._client))
        elif sub == "start":
            if _confirm("Trigger firmware upgrade on speaker?"):
                self._exec(commands.start_upgrade(self._client))
        else:
            print("Usage: update status | start")

    def do_avs(self, arg: str) -> None:
        """Alexa (AVS) commands: avs status | logout."""
        sub = (arg.strip().lower() or "status")
        if sub == "status":
            self._exec(commands.get_avs_state(self._client))
        elif sub == "logout":
            if _confirm("Log speaker out of Alexa (AVS)?"):
                self._exec(commands.avs_logout(self._client))
        else:
            print("Usage: avs status | logout")

    def do_reboot(self, _arg: str) -> None:
        """Reboot the speaker."""
        if _confirm("Reboot the speaker?"):
            self._exec(commands.reboot(self._client))

    def do_reset(self, arg: str) -> None:
        """Reset speaker settings: reset [--all] [--network] [--bluetooth]."""
        tokens = arg.split()
        all_flag = "--all" in tokens
        network = "--network" in tokens
        bluetooth = "--bluetooth" in tokens
        if not (all_flag or network or bluetooth):
            print("Specify at least one of: --all, --network, --bluetooth")
            return
        if _confirm(f"Send device.reset (all={all_flag}, network={network}, bluetooth={bluetooth})?"):
            self._exec(commands.reset(self._client, all_flag=all_flag, network=network, bluetooth=bluetooth))

    def do_setup(self, _arg: str) -> None:
        """Run the guided SoftAP Wi-Fi provisioning flow."""
        self._exec(run_guided_setup(self._client, connect_factory=self._factory))

    def do_methods(self, _arg: str) -> None:
        """List known JSON-RPC 2.0 methods and notifications from the APK."""
        print(f"{'ID':>5}  {'TYPE':<12} {'UI':<4} {'METHOD':<36} DESCRIPTION")
        print("-" * 100)
        for cmd_enum in SocketCommand:
            ui = "yes" if cmd_enum.ui_exposed else "no"
            print(f"{cmd_enum.id:>5}  {cmd_enum.kind:<12} {ui:<4} {cmd_enum.method:<36} {cmd_enum.description}")

    def do_rpc_wizard(self, arg: str) -> None:
        """Interactive menu wizard for all speaker JSON-RPC commands: rpc-wizard [filter]."""
        try:
            self._bg.run(run_rpc_wizard(self._client, filter_text=arg.strip() or None))
        except (RpcError, ValueError, RuntimeError, ConnectionError, asyncio.TimeoutError) as exc:
            print(f"Error: {_format_exc(exc)}")

    def do_rpc(self, arg: str) -> None:
        """Send raw JSON-RPC 2.0 request: rpc <method> [json_params]."""
        parts = arg.strip().split(None, 1)
        if not parts:
            print("Usage: rpc <method> [json_params]")
            return
        method = parts[0]
        raw_params = parts[1] if len(parts) > 1 else None
        try:
            params = _parse_json_arg(raw_params)
        except json.JSONDecodeError as exc:
            print(f"Invalid JSON params: {exc}")
            return
        self._exec(commands.raw_rpc(self._client, method, params), formatter=commands.format_json)

    def do_events(self, arg: str) -> None:
        """Toggle live event printing: events [on|off]."""
        val = arg.strip().lower()
        if val in ("on", "true", "1"):
            self._events_on = True
        elif val in ("off", "false", "0"):
            self._events_on = False
        elif not val:
            self._events_on = not self._events_on
        else:
            print("Usage: events [on|off]")
            return
        print(f"Live events: {'on' if self._events_on else 'off'}")

    def do_clear(self, _arg: str) -> None:
        """Clear the terminal screen."""
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()

    def do_quit(self, _arg: str) -> bool:
        """Exit the shell."""
        return True

    def do_exit(self, _arg: str) -> bool:
        """Exit the shell."""
        return True

    def do_EOF(self, _arg: str) -> bool:
        print()
        return True


def _add_json_arg(parser: argparse.ArgumentParser, *, suppress_defaults: bool = False) -> None:
    d = argparse.SUPPRESS if suppress_defaults else False
    parser.add_argument("--json", action="store_true", default=d, help="Output raw JSON")


def _add_connection_args(parser: argparse.ArgumentParser, *, suppress_defaults: bool = False) -> None:
    conn = parser.add_argument_group("connection options")
    d_false = argparse.SUPPRESS if suppress_defaults else False
    d_none = argparse.SUPPRESS if suppress_defaults else None
    conn.add_argument(
        "--softap",
        action="store_true",
        default=d_false,
        help=f"Connect to SoftAP default ({DEFAULT_SOFTAP_URI})",
    )
    conn.add_argument("--host", default=d_none, help="Speaker hostname or IP address")
    conn.add_argument(
        "--port",
        type=int,
        default=argparse.SUPPRESS if suppress_defaults else SOFTAP_PORT,
        help=f"Speaker WSS port (default: {SOFTAP_PORT})",
    )
    conn.add_argument("--uri", default=d_none, help="Full WebSocket URI (e.g. wss://<speaker-ip>:12345/ws-proxy/)")
    conn.add_argument(
        "--discover",
        action="store_true",
        default=d_false,
        help="Auto-discover speaker via mDNS (_wss._tcp)",
    )
    conn.add_argument(
        "--discover-timeout",
        type=float,
        default=argparse.SUPPRESS if suppress_defaults else 2.5,
        help="mDNS discovery timeout in seconds (default: 2.5)",
    )
    conn.add_argument(
        "--auth",
        default=argparse.SUPPRESS if suppress_defaults else DEFAULT_BASIC_AUTH,
        help="HTTP Basic auth 'user:pass' for WebSocket upgrade (default: admin:admin; '' to disable)",
    )
    conn.add_argument("--pin-sha256", default=d_none, help="Pin expected speaker TLS certificate SHA-256 fingerprint")
    conn.add_argument(
        "--strict-tls",
        action="store_true",
        default=d_false,
        help="Enforce standard TLS hostname and expiry verification",
    )
    conn.add_argument("--ca-file", default=d_none, help="Path to CA bundle for TLS verification")
    conn.add_argument(
        "--legacy-tls",
        action="store_true",
        default=d_false,
        help="Enable DEFAULT:@SECLEVEL=1 ciphers for older TLS stacks",
    )
    conn.add_argument(
        "--timeout",
        type=float,
        default=argparse.SUPPRESS if suppress_defaults else 10.0,
        help="Connection/RPC timeout in seconds",
    )
    _add_json_arg(conn, suppress_defaults=suppress_defaults)  # type: ignore[arg-type]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="amplifyctl",
        description="CLI and interactive shell for setting up and controlling Altice Amplify speakers.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    _add_connection_args(parser, suppress_defaults=False)

    # Parent parsers allow flags to appear either before or after subcommands.
    conn_parent = argparse.ArgumentParser(add_help=False)
    _add_connection_args(conn_parent, suppress_defaults=True)

    json_parent = argparse.ArgumentParser(add_help=False)
    _add_json_arg(json_parent, suppress_defaults=True)

    sub = parser.add_subparsers(dest="command", required=True)

    p_disc = sub.add_parser("discover", parents=[json_parent], help="Discover Amplify speakers via mDNS (_wss._tcp)")
    p_disc.add_argument("--timeout", dest="mdns_timeout", type=float, default=4.0, help="Browse duration (seconds)")
    p_disc.add_argument("--all", action="store_true", help="Show all _wss._tcp services, not only 'amplify'")

    sub.add_parser("shell", parents=[conn_parent], help="Launch interactive REPL shell")

    p_setup = sub.add_parser("setup", parents=[conn_parent], help="Run guided SoftAP Wi-Fi provisioning")
    p_setup.add_argument("--ssid", help="Target Wi-Fi SSID")
    p_setup.add_argument("--password", help="Target Wi-Fi passphrase")
    p_setup.add_argument("--bssid", help="Target AP BSSID")
    p_setup.add_argument("--security", help="Optional security value (default: null)")
    p_setup.add_argument("--skip-rediscovery", action="store_true", help="Skip mDNS rediscovery after joining")
    p_setup.add_argument("--status-timeout", type=float, default=45.0, help="Timeout waiting for wireless status")

    sub.add_parser("info", parents=[conn_parent], help="Get device.information")
    sub.add_parser("version", parents=[conn_parent], help="Get device.version")
    sub.add_parser("system", parents=[conn_parent], help="Get device.system (not exposed in app UI)")
    sub.add_parser("net", parents=[conn_parent], help="Get network.information")
    sub.add_parser("cert", parents=[conn_parent], help="Show speaker TLS certificate info and SHA-256 fingerprint")
    sub.add_parser("methods", parents=[json_parent], help="List known JSON-RPC 2.0 methods and notifications")

    p_wifi = sub.add_parser("wifi", parents=[conn_parent], help="Wi-Fi management commands")
    wifi_sub = p_wifi.add_subparsers(dest="wifi_cmd", required=True)
    wifi_sub.add_parser("scan", parents=[conn_parent], help="Scan nearby Wi-Fi networks")
    wifi_sub.add_parser("profiles", parents=[conn_parent], help="List stored Wi-Fi profiles (not exposed in app UI)")
    p_join = wifi_sub.add_parser("join", parents=[conn_parent], help="Configure and join a Wi-Fi network")
    p_join.add_argument("ssid", help="Network SSID")
    p_join.add_argument("--password", help="Network passphrase")
    p_join.add_argument("--bssid", help="Optional BSSID")
    p_join.add_argument("--security", help="Optional security string")
    p_enable = wifi_sub.add_parser(
        "enable", parents=[conn_parent], help="Enable a stored Wi-Fi profile (raw JSON params)"
    )
    p_enable.add_argument("params", nargs="?", help="JSON params string")
    p_forget = wifi_sub.add_parser(
        "forget", parents=[conn_parent], help="Forget a stored Wi-Fi profile (raw JSON params)"
    )
    p_forget.add_argument("params", nargs="?", help="JSON params string")

    p_vol = sub.add_parser("volume", parents=[conn_parent], help="Get or set speaker volume")
    p_vol.add_argument("level", nargs="?", type=int, help="Volume level (0-100)")

    p_upd = sub.add_parser("update", parents=[conn_parent], help="Firmware update commands")
    upd_sub = p_upd.add_subparsers(dest="update_cmd", required=True)
    upd_sub.add_parser("status", parents=[conn_parent], help="Query device.updateInformation")
    p_upd_start = upd_sub.add_parser("start", parents=[conn_parent], help="Trigger device.upgrade")
    p_upd_start.add_argument("--yes", action="store_true", help="Skip confirmation prompt")

    p_avs = sub.add_parser("avs", parents=[conn_parent], help="Alexa (AVS) commands")
    avs_sub = p_avs.add_subparsers(dest="avs_cmd", required=True)
    avs_sub.add_parser("status", parents=[conn_parent], help="Query avs.state")
    p_avs_out = avs_sub.add_parser("logout", parents=[conn_parent], help="Call avs.logout")
    p_avs_out.add_argument("--yes", action="store_true", help="Skip confirmation prompt")

    p_reboot = sub.add_parser("reboot", parents=[conn_parent], help="Reboot the speaker")
    p_reboot.add_argument("--yes", action="store_true", help="Skip confirmation prompt")

    p_reset = sub.add_parser("reset", parents=[conn_parent], help="Call device.reset")
    p_reset.add_argument("--all", dest="all_flag", action="store_true", help="Set all=true")
    p_reset.add_argument("--network", action="store_true", help="Set network=true")
    p_reset.add_argument("--bluetooth", action="store_true", help="Set bluetooth=true")
    p_reset.add_argument("--yes", action="store_true", help="Skip confirmation prompt")

    p_rpc = sub.add_parser("rpc", parents=[conn_parent], help="Send a raw JSON-RPC 2.0 request")
    p_rpc.add_argument("method", help="JSON-RPC method name")
    p_rpc.add_argument("params", nargs="?", help="Optional JSON params string")

    sub.add_parser("watch", parents=[conn_parent], help="Stream live server-pushed notifications")
    return parser


async def _run_one_shot(args: argparse.Namespace, uri: str, factory: Callable[[str], AmplifyClient]) -> int:
    if args.command == "cert":
        async with factory(uri) as client:
            _print_result(client.peer_cert_info(), as_json=args.json)
        return 0

    if args.command == "watch":
        async with factory(uri) as client:
            q = client.subscribe_events()
            print(f"Watching events on {uri} (Ctrl+C to stop)...")
            while True:
                msg = await q.get()
                print(commands.format_json(msg) if args.json else json.dumps(msg))
                sys.stdout.flush()

    async with factory(uri) as client:
        cmd_name = args.command
        if cmd_name == "setup":
            res = await run_guided_setup(
                client,
                ssid=args.ssid,
                password=args.password,
                bssid=args.bssid,
                security=args.security,
                skip_rediscovery=args.skip_rediscovery,
                status_timeout=args.status_timeout,
                connect_factory=factory,
            )
            if args.json:
                print(commands.format_json(res))
            return 0 if res.get("status") != "error" else 1

        if cmd_name == "info":
            _print_result(await commands.get_device_info(client), as_json=args.json)
        elif cmd_name == "version":
            _print_result(await commands.get_device_version(client), as_json=args.json)
        elif cmd_name == "system":
            _print_result(await commands.get_device_system(client), as_json=args.json)
        elif cmd_name == "net":
            _print_result(await commands.get_network_info(client), as_json=args.json)
        elif cmd_name == "wifi":
            if args.wifi_cmd == "scan":
                _print_result(
                    await commands.scan_wifi(client),
                    as_json=args.json,
                    formatter=commands.format_wifi_scan,
                )
            elif args.wifi_cmd == "profiles":
                _print_result(await commands.get_wifi_profiles(client), as_json=args.json)
            elif args.wifi_cmd == "join":
                res = await commands.set_wifi_profile(
                    client,
                    args.ssid,
                    bssid=args.bssid,
                    key=args.password,
                    security=args.security,
                )
                _print_result(res, as_json=args.json)
            elif args.wifi_cmd == "enable":
                res = await commands.enable_wifi_profile(client, _parse_json_arg(args.params))
                _print_result(res, as_json=args.json)
            elif args.wifi_cmd == "forget":
                res = await commands.forget_wifi_profile(client, _parse_json_arg(args.params))
                _print_result(res, as_json=args.json)
        elif cmd_name == "volume":
            if args.level is None:
                _print_result(await commands.get_volume(client), as_json=args.json)
            else:
                _print_result(await commands.set_volume(client, args.level), as_json=args.json)
        elif cmd_name == "update":
            if args.update_cmd == "status":
                _print_result(await commands.get_update_info(client), as_json=args.json)
            elif args.update_cmd == "start":
                if not _confirm("Trigger firmware upgrade on speaker?", assume_yes=args.yes):
                    print("Aborted.")
                    return 0
                _print_result(await commands.start_upgrade(client), as_json=args.json)
        elif cmd_name == "avs":
            if args.avs_cmd == "status":
                _print_result(await commands.get_avs_state(client), as_json=args.json)
            elif args.avs_cmd == "logout":
                if not _confirm("Log speaker out of Alexa (AVS)?", assume_yes=args.yes):
                    print("Aborted.")
                    return 0
                _print_result(await commands.avs_logout(client), as_json=args.json)
        elif cmd_name == "reboot":
            if not _confirm("Reboot the speaker?", assume_yes=args.yes):
                print("Aborted.")
                return 0
            _print_result(await commands.reboot(client), as_json=args.json)
        elif cmd_name == "reset":
            if not (args.all_flag or args.network or args.bluetooth):
                raise ValueError("Specify at least one of --all, --network, --bluetooth")
            if not _confirm(
                f"Send device.reset (all={args.all_flag}, network={args.network}, bluetooth={args.bluetooth})?",
                assume_yes=args.yes,
            ):
                print("Aborted.")
                return 0
            res = await commands.reset(
                client,
                all_flag=args.all_flag,
                network=args.network,
                bluetooth=args.bluetooth,
            )
            _print_result(res, as_json=args.json)
        elif cmd_name == "rpc":
            res = await commands.raw_rpc(client, args.method, _parse_json_arg(args.params))
            _print_result(res, as_json=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "methods":
        payload = [
            {
                "id": c.id,
                "method": c.method,
                "kind": c.kind,
                "ui_exposed": c.ui_exposed,
                "description": c.description,
            }
            for c in SocketCommand
        ]
        if args.json:
            print(commands.format_json(payload))
        else:
            print(f"{'ID':>5}  {'TYPE':<12} {'UI':<4} {'METHOD':<36} DESCRIPTION")
            print("-" * 100)
            for c in SocketCommand:
                ui = "yes" if c.ui_exposed else "no"
                print(f"{c.id:>5}  {c.kind:<12} {ui:<4} {c.method:<36} {c.description}")
        return 0

    if args.command == "discover":
        try:
            speakers = discover_speakers(timeout=args.mdns_timeout, include_all=args.all)
        except Exception as exc:
            sys.stderr.write(f"Discovery failed: {exc}\n")
            return 1
        _print_speakers(speakers, as_json=args.json)
        return 0

    try:
        uri = _resolve_target_uri(args)
    except Exception as exc:
        sys.stderr.write(f"Error resolving speaker address: {exc}\n")
        return 1

    factory = _make_client_factory(args)

    if args.command == "shell":
        shell = AmplifyShell(uri, factory, as_json=args.json)
        try:
            shell.connect()
            shell.cmdloop()
        except KeyboardInterrupt:
            print()
        except Exception as exc:
            sys.stderr.write(f"Connection failed: {_format_exc(exc, uri=uri, timeout=float(args.timeout))}\n")
            return 1
        finally:
            shell.close()
        return 0

    try:
        return asyncio.run(_run_one_shot(args, uri, factory))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        sys.stderr.write(f"Error: {_format_exc(exc, uri=uri, timeout=float(args.timeout))}\n")
        return 1
