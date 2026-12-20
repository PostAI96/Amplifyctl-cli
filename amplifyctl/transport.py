"""Pure-stdlib async RFC 6455 WebSocket and JSON-RPC 2.0 client over TLS."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import shutil
import ssl
import struct
import subprocess
from typing import Any, Callable

from .protocol import DEFAULT_BASIC_AUTH, RpcError, parse_ws_uri

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OPCODE_CONT = 0x0
OPCODE_TEXT = 0x1
OPCODE_BINARY = 0x2
OPCODE_CLOSE = 0x8
OPCODE_PING = 0x9
OPCODE_PONG = 0xA


def _xor_mask(data: bytes, mask: bytes) -> bytes:
    """Apply RFC 6455 4-byte XOR masking key."""
    if not data:
        return b""
    repeated = (mask * ((len(data) // 4) + 1))[: len(data)]
    return (int.from_bytes(data, "big") ^ int.from_bytes(repeated, "big")).to_bytes(len(data), "big")


def format_sha256_fingerprint(cert_der: bytes) -> str:
    """Format a DER certificate's SHA-256 fingerprint as colon-separated uppercase hex."""
    digest = hashlib.sha256(cert_der).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def normalize_fingerprint(fp: str) -> str:
    """Normalize a hex fingerprint by stripping colons/spaces and uppercasing."""
    return fp.replace(":", "").replace(" ", "").strip().upper()


def create_ssl_context(
    *,
    strict_tls: bool = False,
    ca_file: str | None = None,
    legacy_tls: bool = False,
) -> ssl.SSLContext:
    """Build an SSLContext suitable for local Amplify speakers.

    The speaker ships with an expired Sagemcom CA chain (2018-2021), so
    ``strict_tls=False`` disables hostname/expiry verification unless the user
    explicitly enables strict verification or provides ``ca_file``.
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if ca_file:
        ctx.load_verify_locations(cafile=ca_file)
    elif strict_tls:
        ctx.load_default_certs()

    if strict_tls:
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
    else:
        # Must disable check_hostname BEFORE setting CERT_NONE.
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

    if legacy_tls:
        ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    return ctx


def describe_der_certificate(cert_der: bytes | None) -> dict[str, Any]:
    """Return fingerprint and parsed X.509 summary (if openssl is available)."""
    if not cert_der:
        return {"present": False}
    info: dict[str, Any] = {
        "present": True,
        "sha256": format_sha256_fingerprint(cert_der),
        "size_bytes": len(cert_der),
    }
    openssl_bin = shutil.which("openssl")
    if openssl_bin:
        try:
            proc = subprocess.run(
                [openssl_bin, "x509", "-inform", "DER", "-noout", "-subject", "-issuer", "-dates", "-serial"],
                input=cert_der,
                capture_output=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                text = proc.stdout.decode("utf-8", errors="replace").strip()
                info["details"] = text
                for line in text.splitlines():
                    if "=" in line:
                        k, v = line.split("=", 1)
                        info[k.strip()] = v.strip()
        except Exception as exc:  # pragma: no cover - defensive
            info["parse_error"] = str(exc)
    return info


class WebSocketClosedError(ConnectionError):
    """Raised when the WebSocket closes unexpectedly."""


class AsyncWebSocket:
    """Minimal RFC 6455 async client over asyncio streams (ws:// or wss://)."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        *,
        peer_cert_der: bytes | None = None,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._write_lock = asyncio.Lock()
        self._closed = False
        self.peer_cert_der = peer_cert_der
        self.peer_sha256 = format_sha256_fingerprint(peer_cert_der) if peer_cert_der else None

    @property
    def closed(self) -> bool:
        return self._closed

    @classmethod
    async def connect(
        cls,
        uri: str,
        *,
        auth: str | None = DEFAULT_BASIC_AUTH,
        strict_tls: bool = False,
        ca_file: str | None = None,
        legacy_tls: bool = False,
        pin_sha256: str | None = None,
        timeout: float = 10.0,
        extra_headers: dict[str, str] | None = None,
    ) -> "AsyncWebSocket":
        scheme, host, port, path = parse_ws_uri(uri)
        ssl_ctx = (
            create_ssl_context(strict_tls=strict_tls, ca_file=ca_file, legacy_tls=legacy_tls)
            if scheme == "wss"
            else None
        )

        server_hostname = host if scheme == "wss" else None
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=ssl_ctx, server_hostname=server_hostname),
            timeout=timeout,
        )

        peer_cert_der: bytes | None = None
        try:
            if scheme == "wss":
                ssl_obj = writer.get_extra_info("ssl_object")
                if ssl_obj is not None:
                    peer_cert_der = ssl_obj.getpeercert(binary_form=True)
                if pin_sha256:
                    if not peer_cert_der:
                        raise ssl.SSLError("TLS server did not present a peer certificate to pin")
                    actual = normalize_fingerprint(format_sha256_fingerprint(peer_cert_der))
                    expected = normalize_fingerprint(pin_sha256)
                    if actual != expected:
                        raise ssl.SSLError(
                            f"Certificate SHA-256 mismatch: expected {expected}, got {actual}"
                        )

            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
            host_header = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
            headers = [
                f"GET {path} HTTP/1.1",
                f"Host: {host_header}",
                "Upgrade: websocket",
                "Connection: Upgrade",
                f"Sec-WebSocket-Key: {ws_key}",
                "Sec-WebSocket-Version: 13",
            ]
            if auth:
                encoded = base64.b64encode(auth.encode("utf-8")).decode("ascii")
                headers.append(f"Authorization: Basic {encoded}")
            if extra_headers:
                for k, v in extra_headers.items():
                    headers.append(f"{k}: {v}")
            raw_request = ("\r\n".join(headers) + "\r\n\r\n").encode("latin-1")
            writer.write(raw_request)
            await asyncio.wait_for(writer.drain(), timeout=timeout)

            raw_response = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=timeout)
            resp_lines = raw_response.decode("latin-1").split("\r\n")
            if not resp_lines:
                raise ConnectionError("Empty HTTP upgrade response")
            status_line = resp_lines[0]
            parts = status_line.split(" ", 2)
            if len(parts) < 2 or parts[1] != "101":
                raise ConnectionError(f"WebSocket upgrade failed: {status_line}")

            resp_headers: dict[str, str] = {}
            for line in resp_lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    resp_headers[k.strip().lower()] = v.strip()

            expected_accept = base64.b64encode(
                hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()
            ).decode("ascii")
            actual_accept = resp_headers.get("sec-websocket-accept")
            if actual_accept != expected_accept:
                raise ConnectionError(
                    f"Invalid Sec-WebSocket-Accept header: expected {expected_accept!r}, got {actual_accept!r}"
                )

            return cls(reader, writer, peer_cert_der=peer_cert_der)
        except Exception:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            raise

    async def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._closed:
            raise WebSocketClosedError("WebSocket is closed")
        mask = os.urandom(4)
        first = 0x80 | (opcode & 0x0F)
        length = len(payload)
        if length < 126:
            header = struct.pack("!BB", first, 0x80 | length)
        elif length <= 0xFFFF:
            header = struct.pack("!BBH", first, 0x80 | 126, length)
        else:
            header = struct.pack("!BBQ", first, 0x80 | 127, length)
        frame = header + mask + _xor_mask(payload, mask)
        async with self._write_lock:
            self._writer.write(frame)
            await self._writer.drain()

    async def send_text(self, text: str) -> None:
        await self._send_frame(OPCODE_TEXT, text.encode("utf-8"))

    async def send_ping(self, payload: bytes = b"") -> None:
        await self._send_frame(OPCODE_PING, payload[:125])

    async def send_pong(self, payload: bytes = b"") -> None:
        await self._send_frame(OPCODE_PONG, payload[:125])

    async def _read_single_frame(self) -> tuple[bool, int, bytes]:
        try:
            b1, b2 = await self._reader.readexactly(2)
        except asyncio.IncompleteReadError as exc:
            raise WebSocketClosedError("Connection closed while reading frame header") from exc

        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F

        try:
            if length == 126:
                (length,) = struct.unpack("!H", await self._reader.readexactly(2))
            elif length == 127:
                (length,) = struct.unpack("!Q", await self._reader.readexactly(8))
            mask = await self._reader.readexactly(4) if masked else b""
            payload = await self._reader.readexactly(length) if length else b""
        except asyncio.IncompleteReadError as exc:
            raise WebSocketClosedError("Connection closed while reading frame payload") from exc

        if masked:
            payload = _xor_mask(payload, mask)
        return fin, opcode, payload

    async def recv_message(self) -> str | bytes:
        """Read a full WebSocket message, handling fragmentation and control frames."""
        frag_opcode: int | None = None
        fragments = bytearray()

        while True:
            fin, opcode, payload = await self._read_single_frame()

            if opcode == OPCODE_PING:
                if not self._closed:
                    await self.send_pong(payload)
                continue
            if opcode == OPCODE_PONG:
                continue
            if opcode == OPCODE_CLOSE:
                if not self._closed:
                    try:
                        await self._send_frame(OPCODE_CLOSE, payload[:2] if len(payload) >= 2 else b"")
                    except Exception:
                        pass
                    self._closed = True
                raise WebSocketClosedError("Server closed the WebSocket connection")

            if opcode == OPCODE_CONT:
                if frag_opcode is None:
                    raise ProtocolError("Unexpected continuation frame")
                fragments.extend(payload)
                if fin:
                    data = bytes(fragments)
                    final_op = frag_opcode
                    frag_opcode = None
                    fragments.clear()
                    return data.decode("utf-8", errors="replace") if final_op == OPCODE_TEXT else data
                continue

            if not fin:
                frag_opcode = opcode
                fragments = bytearray(payload)
                continue

            if opcode == OPCODE_TEXT:
                return payload.decode("utf-8", errors="replace")
            return payload

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if self._closed:
            return
        self._closed = True
        try:
            payload = struct.pack("!H", code) + reason.encode("utf-8")[:123]
            mask = os.urandom(4)
            length = len(payload)
            header = struct.pack("!BB", 0x80 | OPCODE_CLOSE, 0x80 | length)
            async with self._write_lock:
                self._writer.write(header + mask + _xor_mask(payload, mask))
                await self._writer.drain()
        except Exception:
            pass
        try:
            self._writer.close()
            await self._writer.wait_closed()
        except Exception:
            pass


class ProtocolError(RuntimeError):
    """Raised on malformed WebSocket framing."""


EventCallback = Callable[[dict[str, Any]], None]


class AmplifyClient:
    """Async JSON-RPC 2.0 client over the speaker's wss:// /ws-proxy/ endpoint."""

    def __init__(
        self,
        uri: str,
        *,
        auth: str | None = DEFAULT_BASIC_AUTH,
        strict_tls: bool = False,
        ca_file: str | None = None,
        legacy_tls: bool = False,
        pin_sha256: str | None = None,
        timeout: float = 10.0,
        ping_interval: float = 10.0,
    ) -> None:
        self.uri = uri
        self.auth = auth
        self.strict_tls = strict_tls
        self.ca_file = ca_file
        self.legacy_tls = legacy_tls
        self.pin_sha256 = pin_sha256
        self.timeout = timeout
        self.ping_interval = ping_interval

        self._ws: AsyncWebSocket | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._ping_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 10000
        self._callbacks: list[EventCallback] = []
        self._queues: set[asyncio.Queue[dict[str, Any]]] = set()

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._ws.closed

    @property
    def peer_sha256(self) -> str | None:
        return self._ws.peer_sha256 if self._ws else None

    def peer_cert_info(self) -> dict[str, Any]:
        return describe_der_certificate(self._ws.peer_cert_der if self._ws else None)

    def add_event_callback(self, callback: EventCallback) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def remove_event_callback(self, callback: EventCallback) -> None:
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    def subscribe_events(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._queues.add(q)
        return q

    def unsubscribe_events(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._queues.discard(queue)

    async def connect(self) -> None:
        if self.connected:
            return
        self._ws = await AsyncWebSocket.connect(
            self.uri,
            auth=self.auth,
            strict_tls=self.strict_tls,
            ca_file=self.ca_file,
            legacy_tls=self.legacy_tls,
            pin_sha256=self.pin_sha256,
            timeout=self.timeout,
        )
        self._reader_task = asyncio.create_task(self._read_loop())
        if self.ping_interval > 0:
            self._ping_task = asyncio.create_task(self._ping_loop())

    async def _ping_loop(self) -> None:
        try:
            while self.connected and self._ws is not None:
                await asyncio.sleep(self.ping_interval)
                if self.connected and self._ws is not None:
                    await self._ws.send_ping()
        except asyncio.CancelledError:
            return
        except Exception:
            return

    async def _read_loop(self) -> None:
        assert self._ws is not None
        close_exc: Exception | None = None
        try:
            while True:
                msg = await self._ws.recv_message()
                if not isinstance(msg, str):
                    continue
                try:
                    data = json.loads(msg)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict):
                    continue

                req_id = data.get("id")
                if isinstance(req_id, int) and req_id in self._pending:
                    fut = self._pending.pop(req_id)
                    if not fut.done():
                        fut.set_result(data)
                    continue

                # Push notification (or unsolicited message)
                for cb in list(self._callbacks):
                    try:
                        cb(data)
                    except Exception:
                        pass
                for q in list(self._queues):
                    q.put_nowait(data)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            close_exc = exc
        finally:
            err = close_exc or WebSocketClosedError("WebSocket disconnected")
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(err)
            self._pending.clear()

    def _allocate_id(self) -> int:
        req_id = self._next_id
        self._next_id += 1
        return req_id

    async def call(
        self,
        method: str,
        params: Any = None,
        *,
        req_id: int | None = None,
        timeout: float | None = None,
    ) -> Any:
        if not self.connected or self._ws is None:
            raise WebSocketClosedError("Not connected to speaker")
        msg_id = req_id if req_id is not None else self._allocate_id()
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": msg_id,
            "method": method,
        }
        if params is not None:
            payload["params"] = params

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[msg_id] = fut
        try:
            await self._ws.send_text(json.dumps(payload))
            response = await asyncio.wait_for(fut, timeout=timeout or self.timeout)
        except Exception:
            self._pending.pop(msg_id, None)
            raise

        if response.get("error") is not None:
            err = response["error"]
            if isinstance(err, dict):
                raise RpcError(err.get("code"), str(err.get("message", "")), raw=response)
            raise RpcError(None, str(err), raw=response)
        return response.get("result")

    async def close(self) -> None:
        current = asyncio.current_task()
        for task in (self._ping_task, self._reader_task):
            if task is not None and task is not current and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._ping_task = None
        self._reader_task = None
        if self._ws is not None:
            await self._ws.close()
            self._ws = None

    async def __aenter__(self) -> "AmplifyClient":
        await self.connect()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()
