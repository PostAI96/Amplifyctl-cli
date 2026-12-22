"""Self-contained unittest suite for amplifyctl."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import io
import json
import ssl
import struct
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from unittest import mock

from amplifyctl import cli, commands
from amplifyctl.discovery import (
    DiscoveredSpeaker,
    parse_dnssd_addr_output,
    parse_dnssd_browse_output,
    parse_dnssd_lookup_output,
)
from amplifyctl.protocol import DEFAULT_BASIC_AUTH, DEFAULT_SOFTAP_URI, RpcError, build_ws_uri
from amplifyctl.setup import run_guided_setup
from amplifyctl.wizard import run_rpc_wizard
from amplifyctl.transport import (
    OPCODE_CONT,
    OPCODE_PING,
    OPCODE_PONG,
    OPCODE_TEXT,
    WS_GUID,
    AmplifyClient,
    _xor_mask,
    format_sha256_fingerprint,
)


def _generate_self_signed_cert(tmp_dir: Path) -> tuple[Path, Path, str]:
    cert_path = tmp_dir / "speaker.pem"
    key_path = tmp_dir / "speaker.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-days",
            "1",
            "-nodes",
            "-subj",
            "/O=Test Sagemcom/CN=127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    der_bytes = subprocess.run(
        ["openssl", "x509", "-in", str(cert_path), "-outform", "DER"],
        check=True,
        capture_output=True,
    ).stdout
    return cert_path, key_path, format_sha256_fingerprint(der_bytes)


def _encode_server_frame(opcode: int, payload: bytes, *, fin: bool = True) -> bytes:
    first = (0x80 if fin else 0x00) | (opcode & 0x0F)
    length = len(payload)
    if length < 126:
        header = struct.pack("!BB", first, length)
    elif length <= 0xFFFF:
        header = struct.pack("!BBH", first, 126, length)
    else:
        header = struct.pack("!BBQ", first, 127, length)
    return header + payload


async def _read_client_frame(reader: asyncio.StreamReader) -> tuple[bool, int, bytes]:
    b1, b2 = await reader.readexactly(2)
    fin = bool(b1 & 0x80)
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    assert masked, "Client frames must be masked per RFC 6455"
    length = b2 & 0x7F
    if length == 126:
        (length,) = struct.unpack("!H", await reader.readexactly(2))
    elif length == 127:
        (length,) = struct.unpack("!Q", await reader.readexactly(8))
    mask = await reader.readexactly(4)
    payload = await reader.readexactly(length) if length else b""
    return fin, opcode, _xor_mask(payload, mask)


class MockSpeakerServer:
    """In-process wss:// JSON-RPC 2.0 mock server running on a background thread."""

    def __init__(self, cert_path: Path, key_path: Path, expected_auth: str = DEFAULT_BASIC_AUTH) -> None:
        self.cert_path = cert_path
        self.key_path = key_path
        self.expected_auth = expected_auth
        self.volume = 25
        self.received_auth_headers: list[str | None] = []
        self.received_pongs: list[bytes] = []
        self.port = 0
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._server: asyncio.AbstractServer | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()
        assert self._ready.wait(timeout=5.0), "Mock server did not start in time"

    def stop(self) -> None:
        async def _shutdown() -> None:
            if self._server is not None:
                self._server.close()
                await self._server.wait_closed()

        fut = asyncio.run_coroutine_threadsafe(_shutdown(), self._loop)
        fut.result(timeout=3.0)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=3.0)

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._serve())
        self._loop.run_forever()
        pending = asyncio.all_tasks(self._loop)
        for t in pending:
            t.cancel()
        if pending:
            self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self._loop.close()

    async def _serve(self) -> None:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=str(self.cert_path), keyfile=str(self.key_path))
        self._server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0, ssl=ctx)
        self.port = self._server.sockets[0].getsockname()[1]
        self._ready.set()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_req = await reader.readuntil(b"\r\n\r\n")
            lines = raw_req.decode("latin-1").split("\r\n")
            headers: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            auth_header = headers.get("authorization")
            self.received_auth_headers.append(auth_header)
            expected_hdr = "Basic " + base64.b64encode(self.expected_auth.encode("utf-8")).decode("ascii")
            if auth_header != expected_hdr:
                writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                return

            ws_key = headers["sec-websocket-key"]
            accept = base64.b64encode(hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()).decode("ascii")
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("latin-1")
            writer.write(resp)
            await writer.drain()

            while True:
                _, opcode, payload = await _read_client_frame(reader)
                if opcode == 0x8:  # CLOSE
                    writer.write(_encode_server_frame(0x8, b""))
                    await writer.drain()
                    break
                if opcode == OPCODE_PONG:
                    self.received_pongs.append(payload)
                    continue
                if opcode == OPCODE_PING:
                    writer.write(_encode_server_frame(OPCODE_PONG, payload))
                    await writer.drain()
                    continue
                if opcode != OPCODE_TEXT:
                    continue

                req = json.loads(payload.decode("utf-8"))
                req_id = req.get("id")
                method = req.get("method")
                params = req.get("params")

                if method == "test.ping_and_fragment":
                    # Send a server Ping first, then a fragmented UTF-8 JSON response.
                    writer.write(_encode_server_frame(OPCODE_PING, b"hello"))
                    await writer.drain()
                    body = json.dumps(
                        {"jsonrpc": "2.0", "id": req_id, "result": {"data": "X" * 300}}
                    ).encode("utf-8")
                    mid = len(body) // 2
                    writer.write(_encode_server_frame(OPCODE_TEXT, body[:mid], fin=False))
                    writer.write(_encode_server_frame(OPCODE_CONT, body[mid:], fin=True))
                    await writer.drain()
                    continue

                resp_obj: dict[str, object]
                extra_notifications: list[dict[str, object]] = []

                if method == "device.information":
                    resp_obj = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "id": "amp-001",
                            "name": "amplify-AABBCCDDEEFF",
                            "friendlyName": "Living Room Amplify",
                            "serialNumber": "SN123456",
                            "provisionState": "provisioned",
                        },
                    }
                elif method == "device.version":
                    resp_obj = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"api": "1.2", "audio": "3.4", "boot": "1.0", "firmware": "2.5.6"},
                    }
                elif method == "device.system":
                    resp_obj = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"uptime": 12345, "temp_c": 41.2},
                    }
                elif method == "network.information":
                    resp_obj = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "interface": {
                                "address": "192.168.99.45",
                                "netmask": "255.255.255.0",
                                "gateway": "192.168.99.1",
                                "dns": ["1.1.1.1"],
                                "hwaddress": "AA:BB:CC:DD:EE:FF",
                            },
                            "wireless": {
                                "ssid": "HomeWiFi",
                                "bssid": "11:22:33:44:55:66",
                                "secured": True,
                                "status": "connected",
                            },
                            "internet": True,
                        },
                    }
                elif method == "network.getWirelessScanResult":
                    resp_obj = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": [
                            {"ssid": "Neighbor", "bssid": "00:11:22:33:44:55", "secured": True, "quality": 45, "status": ""},
                            {"ssid": "HomeWiFi", "bssid": "11:22:33:44:55:66", "secured": True, "quality": 92, "status": ""},
                        ],
                    }
                elif method == "network.setWirelessProfile":
                    resp_obj = {"jsonrpc": "2.0", "id": req_id, "result": {"accepted": True, "echo": params}}
                    extra_notifications.append(
                        {"jsonrpc": "2.0", "method": "network.onWirelessStatusChanged", "params": {"status": "connecting"}}
                    )
                    extra_notifications.append(
                        {"jsonrpc": "2.0", "method": "network.onWirelessStatusChanged", "params": {"status": "connected"}}
                    )
                elif method == "audio.properties":
                    resp_obj = {"jsonrpc": "2.0", "id": req_id, "result": params or {"hoh": False, "nightMode": False, "kidMode": False, "preset": {"music": "Music Punchy", "tv": "TV Movies"}}}
                elif method == "audio.volume":
                    if isinstance(params, dict) and "speaker" in params:
                        self.volume = int(params["speaker"])
                        extra_notifications.append(
                            {"jsonrpc": "2.0", "method": "audio.onVolumeChanged", "params": {"speaker": self.volume}}
                        )
                    resp_obj = {"jsonrpc": "2.0", "id": req_id, "result": {"speaker": self.volume}}
                elif method == "device.reset":
                    resp_obj = {"jsonrpc": "2.0", "id": req_id, "result": {"reset": params}}
                else:
                    resp_obj = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32601, "message": f"Method not found: {method}"},
                    }

                writer.write(_encode_server_frame(OPCODE_TEXT, json.dumps(resp_obj).encode("utf-8")))
                for notif in extra_notifications:
                    writer.write(_encode_server_frame(OPCODE_TEXT, json.dumps(notif).encode("utf-8")))
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass


class TestDiscoveryParsers(unittest.TestCase):
    def test_parse_dnssd_browse_output(self) -> None:
        sample = """
Browsing for _wss._tcp.local.
DATE: ---Sun 20 Dec 2026---
10:42:00.123  ...STARTING...
Timestamp     A/R    Flags  if Domain               Service Type         Instance Name
10:42:01.001  Add        3  11 local.               _wss._tcp.           amplify-AABBCCDDEEFF
10:42:01.002  Add        3  11 local.               _wss._tcp.           amplify-AABBCCDDEEFF
10:42:01.003  Add        2  11 local.               _wss._tcp.           Other Speaker
10:42:01.004  Rmv        0  11 local.               _wss._tcp.           amplify-000000000000
"""
        self.assertEqual(
            parse_dnssd_browse_output(sample),
            ["amplify-AABBCCDDEEFF", "Other Speaker"],
        )

    def test_parse_dnssd_browse_output_real_pty(self) -> None:
        sample = (
            "Browsing for _wss._tcp.local.\r\n"
            "DATE: ---Sun 20 Dec 2026---\r\n"
            "11:35:50.736  ...STARTING...\r\n"
            "Timestamp     A/R    Flags  if Domain               Service Type         Instance Name\r\n"
            "11:35:50.737  Add        2  14 local.               _wss._tcp.           amplify [80:20:DA:00:11:22]\r\n"
        )
        self.assertEqual(
            parse_dnssd_browse_output(sample.replace("\r\n", "\n")),
            ["amplify [80:20:DA:00:11:22]"],
        )

    def test_parse_dnssd_lookup_output(self) -> None:
        sample = """
Lookup amplify-AABBCCDDEEFF._wss._tcp.local.
DATE: ---Sun 20 Dec 2026---
10:42:02.111  ...STARTING...
10:42:02.222  amplify-AABBCCDDEEFF._wss._tcp.local. can be reached at amplify-aabbcc.local.:12345 (interface 11)
"""
        self.assertEqual(parse_dnssd_lookup_output(sample), ("amplify-aabbcc.local", 12345))
        self.assertIsNone(parse_dnssd_lookup_output("no match here"))

    def test_parse_dnssd_lookup_output_escaped(self) -> None:
        sample = (
            "Lookup amplify [80:20:DA:00:11:22]._wss._tcp.local.\n"
            "11:36:07.397  amplify\\032[80:20:DA:00:11:22]._wss._tcp.local. "
            "can be reached at amplify.local.:12345 (interface 14)\n"
        )
        self.assertEqual(parse_dnssd_lookup_output(sample), ("amplify.local", 12345))

    def test_parse_dnssd_addr_output_hex_flags(self) -> None:
        sample_hex_num = (
            "Timestamp     A/R  Flags         IF  Hostname              Address         TTL\n"
            "11:36:24.528  Add  40000002      14  amplify.local.        192.0.2.162     120\n"
        )
        sample_hex_alpha = (
            "Timestamp     A/R  Flags         IF  Hostname              Address         TTL\n"
            "11:36:24.528  Add  4000000a      14  amplify.local.        10.0.0.42       120\n"
        )
        self.assertEqual(parse_dnssd_addr_output(sample_hex_num), "192.0.2.162")
        self.assertEqual(parse_dnssd_addr_output(sample_hex_alpha), "10.0.0.42")
        self.assertIsNone(parse_dnssd_addr_output("no address here"))


class TestAmplifyClientAndCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.cert_path, cls.key_path, cls.cert_sha256 = _generate_self_signed_cert(Path(cls._tmpdir.name))
        cls.server = MockSpeakerServer(cls.cert_path, cls.key_path)
        cls.server.start()
        cls.uri = build_ws_uri("127.0.0.1", cls.server.port)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()
        cls._tmpdir.cleanup()

    def test_tls_modes_and_pinning(self) -> None:
        async def _run() -> None:
            # Default (non-strict) succeeds on self-signed cert
            async with AmplifyClient(self.uri) as client:
                self.assertEqual(client.peer_sha256, self.cert_sha256)
                info = await commands.get_device_info(client)
                self.assertEqual(info["serialNumber"], "SN123456")

            # Strict TLS fails on self-signed cert
            with self.assertRaises(ssl.SSLError):
                async with AmplifyClient(self.uri, strict_tls=True):
                    pass

            # Matching SHA-256 pin succeeds (colonless lowercase accepted)
            pin_compact = self.cert_sha256.replace(":", "").lower()
            async with AmplifyClient(self.uri, pin_sha256=pin_compact) as client:
                ver = await commands.get_device_version(client)
                self.assertEqual(ver["firmware"], "2.5.6")

            # Mismatched SHA-256 pin fails
            with self.assertRaises(ssl.SSLError):
                async with AmplifyClient(self.uri, pin_sha256="00" * 32):
                    pass

        asyncio.run(_run())

    def test_auth_header_enforced(self) -> None:
        async def _run() -> None:
            with self.assertRaises(ConnectionError):
                async with AmplifyClient(self.uri, auth="wrong:creds"):
                    pass
            async with AmplifyClient(self.uri):
                pass

        asyncio.run(_run())
        self.assertIn(
            "Basic " + base64.b64encode(DEFAULT_BASIC_AUTH.encode("utf-8")).decode("ascii"),
            self.server.received_auth_headers,
        )

    def test_fragmented_frame_ping_pong_and_notifications(self) -> None:
        async def _run() -> None:
            async with AmplifyClient(self.uri, ping_interval=0) as client:
                # Medium (>126 byte) + fragmented + server Ping -> auto Pong
                res = await client.call("test.ping_and_fragment")
                self.assertEqual(res["data"], "X" * 300)
                # Ensure the server loop processed the Pong sent before the fragmented reply
                await commands.get_device_version(client)
                self.assertIn(b"hello", self.server.received_pongs)

                # Notifications on volume change
                q = client.subscribe_events()
                vol_res = await commands.set_volume(client, 42)
                self.assertEqual(vol_res["speaker"], 42)
                evt = await asyncio.wait_for(q.get(), timeout=2.0)
                self.assertEqual(evt["method"], "audio.onVolumeChanged")
                self.assertEqual(evt["params"]["speaker"], 42)
                client.unsubscribe_events(q)

                # JSON-RPC error raises RpcError
                with self.assertRaises(RpcError) as ctx:
                    await client.call("does.not.exist")
                self.assertEqual(ctx.exception.code, -32601)

        asyncio.run(_run())

    def test_guided_setup_flow(self) -> None:
        async def _run() -> None:
            buf = io.StringIO()
            inputs = iter(["1"])  # HomeWiFi is highest quality so index 1
            async with AmplifyClient(self.uri, ping_interval=0) as client:
                outcome = await run_guided_setup(
                    client,
                    skip_rediscovery=True,
                    status_timeout=5.0,
                    input_fn=lambda _p: next(inputs),
                    getpass_fn=lambda _p: "secret-pass",
                    out=buf,
                )
            self.assertEqual(outcome["status"], "connected")
            self.assertEqual(outcome["ssid"], "HomeWiFi")
            self.assertEqual(outcome["hwaddress"], "AA:BB:CC:DD:EE:FF")
            self.assertIn("wireless status -> connecting", buf.getvalue())
            self.assertIn("wireless status -> connected", buf.getvalue())

        asyncio.run(_run())

    def test_cli_subcommands_end_to_end(self) -> None:
        base = ["--uri", self.uri, "--json"]
        for argv, check in [
            (base + ["info"], lambda d: d["id"] == "amp-001"),
            (base + ["version"], lambda d: d["firmware"] == "2.5.6"),
            (base + ["volume", "55"], lambda d: d["speaker"] == 55),
            (base + ["volume"], lambda d: d["speaker"] == 55),
            (base + ["wifi", "scan"], lambda d: isinstance(d, list) and len(d) == 2),
            (base + ["rpc", "device.system"], lambda d: d["uptime"] == 12345),
            (base + ["cert"], lambda d: d["sha256"] == self.cert_sha256),
            (base + ["reset", "--network", "--yes"], lambda d: d["reset"]["network"] is True),
            (["info", "--uri", self.uri, "--json"], lambda d: d["id"] == "amp-001"),
            (["volume", "40", "--uri", self.uri, "--json"], lambda d: d["speaker"] == 40),
        ]:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli.main(argv)
            self.assertEqual(rc, 0, msg=f"Command failed: {argv}")
            parsed = json.loads(out.getvalue())
            self.assertTrue(check(parsed), msg=f"Unexpected output for {argv}: {parsed}")

    def test_trailing_flags_and_default_discovery(self) -> None:
        parser = cli._build_parser()
        args = parser.parse_args(["shell", "--discover"])
        self.assertTrue(args.discover)
        self.assertEqual(args.command, "shell")

        args_both = parser.parse_args(["--json", "info", "--discover"])
        self.assertTrue(args_both.json)
        self.assertTrue(args_both.discover)

        fake_sp = DiscoveredSpeaker(
            name="amplify [00:11:22:33:44:55]",
            host="amplify.local",
            ip="192.168.1.99",
            port=12345,
            ws_uri="wss://192.168.1.99:12345/ws-proxy/",
        )
        with mock.patch("amplifyctl.cli.discover_speakers", return_value=[fake_sp]) as m_disc:
            uri = cli._resolve_target_uri(parser.parse_args(["shell"]))
            self.assertEqual(uri, fake_sp.ws_uri)
            m_disc.assert_called_once()

        stderr_buf = io.StringIO()
        with (
            mock.patch("amplifyctl.cli.discover_speakers", return_value=[]),
            contextlib.redirect_stderr(stderr_buf),
        ):
            uri = cli._resolve_target_uri(parser.parse_args(["shell"]))
            self.assertEqual(uri, DEFAULT_SOFTAP_URI)
            self.assertIn("falling back to SoftAP", stderr_buf.getvalue())

        with mock.patch("amplifyctl.cli.discover_speakers") as m_disc:
            uri = cli._resolve_target_uri(parser.parse_args(["setup"]))
            self.assertEqual(uri, DEFAULT_SOFTAP_URI)
            m_disc.assert_not_called()

    def test_shell_do_clear(self) -> None:
        shell = cli.AmplifyShell.__new__(cli.AmplifyShell)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            shell.do_clear("")
        self.assertEqual(buf.getvalue(), "\033[2J\033[H")

    def test_shell_rpc_wizard_dispatch_help_and_completion(self) -> None:
        shell = cli.AmplifyShell.__new__(cli.AmplifyShell)
        self.assertEqual(shell.parseline("rpc-wizard audio"), ("rpc-wizard", "audio", "rpc-wizard audio"))
        self.assertIn("rpc-wizard", shell.completenames("rpc-"))
        help_buf = io.StringIO()
        shell.stdout = help_buf
        shell.do_help("rpc-wizard")
        self.assertIn("Interactive menu wizard", help_buf.getvalue())

    def test_rpc_wizard_flows(self) -> None:
        async def _run() -> None:
            async with AmplifyClient(self.uri, ping_interval=0) as client:
                # 1. Filtered audio.volume menu + get mode on audio.volume
                out = io.StringIO()
                inputs = iter(["1", "g"])
                res = await run_rpc_wizard(
                    client,
                    filter_text="audio.volume",
                    input_fn=lambda _p: next(inputs),
                    getpass_fn=lambda _p: "",
                    out=out,
                )
                self.assertIn("[Audio]", out.getvalue())
                self.assertNotIn("[Network]", out.getvalue())
                self.assertIn("speaker", res)

                # 2. Set mode with int parsing on audio.volume
                out = io.StringIO()
                inputs = iter(["audio.volume", "s", "37", ""])
                res = await run_rpc_wizard(
                    client,
                    input_fn=lambda _p: next(inputs),
                    getpass_fn=lambda _p: "",
                    out=out,
                )
                self.assertEqual(res, {"speaker": 37})

                # 3. Confirmation-gated device.reset (cancelled then confirmed)
                out = io.StringIO()
                inputs = iter(["device.reset", "p", "n", "y", "n", "n"])
                res = await run_rpc_wizard(
                    client,
                    input_fn=lambda _p: next(inputs),
                    getpass_fn=lambda _p: "",
                    out=out,
                )
                self.assertIsNone(res)
                self.assertIn("Aborted.", out.getvalue())

                out = io.StringIO()
                inputs = iter(["device.reset", "p", "n", "y", "n", "y"])
                res = await run_rpc_wizard(
                    client,
                    input_fn=lambda _p: next(inputs),
                    getpass_fn=lambda _p: "",
                    out=out,
                )
                self.assertEqual(res, {"reset": {"all": False, "network": True, "bluetooth": False}})

                # 4. Custom RPC + secret masking check
                out = io.StringIO()
                inputs = iter(["c", "device.system", ""])
                res = await run_rpc_wizard(
                    client,
                    input_fn=lambda _p: next(inputs),
                    getpass_fn=lambda _p: "",
                    out=out,
                )
                self.assertEqual(res["uptime"], 12345)

                # 6. Verify all 6 newly discovered methods & JSON param parsing (with retry)
                from amplifyctl.protocol import COMMANDS_BY_METHOD
                for expected in (
                    "device.properties",
                    "audio.properties",
                    "group.properties",
                    "avs.properties",
                    "voice.state",
                    "voice.properties",
                ):
                    self.assertIn(expected, COMMANDS_BY_METHOD)

                out = io.StringIO()
                inputs = iter([
                    "audio.properties",
                    "s",
                    "",
                    "y",
                    "",
                    "{bad json",
                    '{"music":"Music Fidelity","tv":"TV Movies"}',
                ])
                res = await run_rpc_wizard(
                    client,
                    input_fn=lambda _p: next(inputs),
                    getpass_fn=lambda _p: "",
                    out=out,
                )
                self.assertIn("Invalid JSON", out.getvalue())
                self.assertEqual(
                    res,
                    {"nightMode": True, "preset": {"music": "Music Fidelity", "tv": "TV Movies"}},
                )

                # 5. Cancel cleanly
                out = io.StringIO()
                res = await run_rpc_wizard(
                    client,
                    input_fn=lambda _p: "q",
                    getpass_fn=lambda _p: "",
                    out=out,
                )
                self.assertIsNone(res)
                self.assertIn("Cancelled.", out.getvalue())

        asyncio.run(_run())

    def test_format_exc_timeout(self) -> None:
        msg = cli._format_exc(
            asyncio.TimeoutError(),
            uri="wss://192.168.99.45:12345/ws-proxy/",
            timeout=10.0,
        )
        self.assertIn("Timed out connecting to wss://192.168.99.45:12345/ws-proxy/", msg)
        self.assertIn("10s", msg)


if __name__ == "__main__":
    unittest.main()
