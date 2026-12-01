"""The tap of SPEC.md section 4: a proxy that forwards without change and writes the tap record."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import json
import socket
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from nookku import websocket
from nookku.adapters import (
    Adapter,
    AdapterError,
    AttachmentLimitError,
    JsonAdapter,
    StreamError,
    is_stream,
)
from nookku.record import Writer, lone_surrogate, write_attachment
from nookku.stdio import TIMEOUT, bind, write_failed

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
NOT_FORWARDED = HOP_BY_HOP | {"host", "accept-encoding", "content-length"}
NOT_RETURNED = HOP_BY_HOP | {"content-length"}
# Each stream budget is a chosen value, not a measurement.
PART_COUNT = 65536
PART_BYTES = 64 * 1024 * 1024
# The most body bytes in a regular HTTP response.
RESPONSE_BYTES = 64 * 1024 * 1024
# The bounds on discarding a body after the tap sends status 413 (SPEC.md section 4.1).
REFUSAL_DRAIN_TIMES = 4
REFUSAL_DRAIN_SECONDS = 1.0


class Tap(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        listen: tuple[str, int],
        agent: str,
        record: Path,
        adapter: Adapter,
        timeout: float = TIMEOUT,
    ) -> None:
        parts = urlsplit(agent)
        if parts.scheme not in ("http", "https", "ws", "wss") or not parts.hostname:
            raise ValueError(f"the agent URL must be http, https, ws or wss: {agent!r}")
        self.scheme, self.agent_host = parts.scheme, parts.hostname
        self.agent_port = parts.port or (443 if parts.scheme in ("https", "wss") else 80)
        self.base_path = parts.path.rstrip("/")
        self.writer, self.adapter, self.timeout = Writer(record), adapter, timeout
        super().__init__(listen, _Handler)

    def server_bind(self) -> None:
        # No host name lookup. On the macOS runners of CI, the lookup took 35 s (#17).
        bind(self)

    def connect(self) -> http.client.HTTPConnection:
        cls = (
            http.client.HTTPSConnection
            if self.scheme in ("https", "wss")
            else http.client.HTTPConnection
        )
        return cls(self.agent_host, self.agent_port, timeout=self.timeout)


def _expire(conn: http.client.HTTPConnection, expired: threading.Event) -> None:
    """Stop a read from the agent at the deadline. The read then fails or returns early."""
    expired.set()
    if conn.sock is not None:
        with contextlib.suppress(OSError):
            conn.sock.shutdown(socket.SHUT_RDWR)


class _ResponseTooLarge(http.client.HTTPException):
    def __init__(self) -> None:
        super().__init__(f"the agent response body exceeds {RESPONSE_BYTES} bytes")


def _read_response(resp: http.client.HTTPResponse) -> bytes:
    """Read a response that is not an event stream."""
    if resp.length is not None and resp.length > RESPONSE_BYTES:
        raise _ResponseTooLarge
    out = bytearray()
    # One more byte shows that a body with no known length is over the limit.
    while part := resp.read1(min(65536, RESPONSE_BYTES + 1 - len(out))):
        if len(out) + len(part) > RESPONSE_BYTES:
            raise _ResponseTooLarge
        out += part
    if resp.length:
        # A read of bounded size gives an empty part at an early end.
        raise http.client.IncompleteRead(bytes(out), resp.length)
    return bytes(out)


class _Parts:
    """Write each observed part before the caller receives it."""

    def __init__(self, writer: Writer, started: float, protocol: str) -> None:
        self.writer = writer
        self.started = started
        self.protocol = protocol
        self.id = uuid.uuid4().hex
        self.index = 0
        self.bytes = 0
        self.first: float | None = None

    def append(self, data: bytes) -> None:
        self._part("stream_part", data, True)

    def frame(self, direction: str, part: websocket.Frame) -> None:
        first = direction == "from_agent" and part.opcode in (
            websocket.TEXT,
            websocket.CONTINUATION,
        )
        self._part(
            "websocket_frame",
            part.wire,
            first,
            direction=direction,
            opcode=part.opcode,
            final=part.final,
        )

    def _part(self, kind: str, data: bytes, first: bool, **fields: object) -> None:
        if self.index >= PART_COUNT or self.bytes + len(data) > PART_BYTES:
            raise StreamError("the stream exceeds the recorded part budget")
        ts = time.time()
        self.index += 1
        self.bytes += len(data)
        if first and self.first is None:
            self.first = round(max(0.0, ts - self.started), 3)
        self.writer.append(
            {
                "type": kind,
                "stream_id": self.id,
                "index": self.index,
                "ts": ts,
                "base64": base64.b64encode(data).decode(),
                "sha256": hashlib.sha256(data).hexdigest(),
                **fields,
            }
        )

    def fields(self, raw: bytes) -> dict[str, object]:
        return {
            "started": self.started,
            "stream_id": self.id,
            "stream_protocol": self.protocol,
            "first_part_seconds": self.first,
            "stream": {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)},
        }


class _Handler(BaseHTTPRequestHandler):
    server: Tap
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(
        self, status: int, headers: list[tuple[str, str]], body: bytes, *, close: bool = False
    ) -> None:
        self.send_response_only(status)
        for name, value in headers:
            if name.lower() not in NOT_RETURNED:
                self.send_header(name, value)
        if close:
            self.send_header("Connection", "close")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status: int, message: str, *, close: bool = False) -> None:
        body = json.dumps({"error": message}).encode()
        self._send(status, [("Content-Type", "application/json")], body, close=close)

    # The attachments of the current request, as rows give them (SPEC.md section 2.4).
    _attachments: list[dict[str, object]] = []  # noqa: RUF012 (each request sets a new list)

    def _attached(self, row: dict[str, object]) -> dict[str, object]:
        """The row with the attachments of the request, if it is an exchange (SPEC.md 2.4)."""
        if row.get("type") != "exchange" or not self._attachments:
            return row
        return {**row, "attachments": self._attachments}

    def _write(self, row: dict[str, object]) -> bool:
        """Write one row of a response that is not a stream. If the write fails, write the error
        to stderr, answer 502 with a message that names the record, and return False. The caller
        then sends no other response (SPEC.md section 4.1).

        A caller can be on another computer (--listen), so the 502 body gives only the file name
        of the record. The full path and the OS error go to stderr."""
        try:
            self.server.writer.append(self._attached(row))
        except OSError as e:
            self._error(502, write_failed(self.server.writer.path, e))
            return False
        return True

    def _request_length(self) -> int | None:
        """The request length, or None after the tap sends a refusal."""
        if self.headers.get_all("Transfer-Encoding"):
            self._error(411, "nookku needs a Content-Length request body", close=True)
            return None
        lengths = {value.strip() for value in self.headers.get_all("Content-Length") or ["0"]}
        length = lengths.pop()
        digits = length.removeprefix("-")
        if lengths or not (digits.isascii() and digits.isdecimal()):
            self._error(400, "nookku tap: the Content-Length is not valid", close=True)
            return None
        # Compare the digits before int() so that a very long length also gets status 413.
        digits = digits.lstrip("0") or "0"
        limit = str(websocket.LIMIT)
        too_long = (len(digits), digits) > (len(limit), limit)
        if too_long or (length.startswith("-") and digits != "0"):
            self._error(413, "nookku tap: the request body is too large", close=True)
            if not length.startswith("-"):
                self._discard_body(digits)
            return None
        return int(digits)

    def _discard_body(self, digits: str) -> None:
        """Drop bytes after a refusal, so a caller still sending the body can read status 413."""
        left = REFUSAL_DRAIN_TIMES * websocket.LIMIT
        if len(digits) <= len(str(left)):
            left = min(left, int(digits))
        closed_at = time.monotonic() + REFUSAL_DRAIN_SECONDS
        with contextlib.suppress(OSError):
            self.connection.shutdown(socket.SHUT_WR)
            while left > 0:
                seconds = closed_at - time.monotonic()
                if seconds <= 0:
                    break
                self.connection.settimeout(seconds)
                part = self.rfile.read1(min(left, 65536))
                if not part:
                    break
                left -= len(part)

    def handle_expect_100(self) -> bool:
        return self._request_length() is not None and super().handle_expect_100()

    def _forward(self) -> None:
        length = self._request_length()
        if length is None:
            return
        body = self.rfile.read(length)
        if len(body) != length:
            self._error(400, "nookku tap: the request body stopped before its end", close=True)
            return
        tap, method, path = self.server, self.command, self.path
        recorded = tap.adapter.accepts(method, path)
        message, parse_error = None, None
        self._attachments = []
        if recorded:
            try:
                images = tap.adapter.attachments(body)
                message = tap.adapter.message(body)
            except AttachmentLimitError as e:
                self._error(413, f"nookku tap: {e}", close=True)
                return
            except AdapterError as e:
                parse_error = f"request: {e}"
            else:
                found = lone_surrogate(message)
                if found:
                    # The record cannot hold the message. The tap marks it as unparsed.
                    message, parse_error = None, f"request: the message has {found}"
                    images = []
                # Write side files only after the limit checks. If a write fails, send nothing.
                try:
                    self._attachments = [
                        write_attachment(tap.writer.path, media, data) for media, data in images
                    ]
                except OSError as e:
                    self._error(502, write_failed(tap.writer.path, e))
                    return

        headers = {k: v for k, v in self.headers.items() if k.lower() not in NOT_FORWARDED}
        headers["Accept-Encoding"] = "identity"
        conn = tap.connect()
        # The socket timeout starts again after each read. This timer gives one deadline for the
        # whole response, so an agent that sends a byte at a time still gets a 504.
        expired = threading.Event()
        timer = threading.Timer(tap.timeout or TIMEOUT, _expire, (conn, expired))
        timer.daemon = True
        timer.start()
        try:
            if tap.scheme in ("ws", "wss"):
                if not recorded:
                    self._error(405, "nookku tap: send one WebSocket message as a POST")
                    return
                self._websocket(conn, body, headers, message, parse_error, expired)
            else:
                self._exchange(conn, body, headers, recorded, message, parse_error, expired)
        finally:
            timer.cancel()
            conn.close()

    def _websocket(
        self,
        conn: http.client.HTTPConnection,
        body: bytes,
        headers: dict[str, str],
        message: str | None,
        parse_error: str | None,
        expired: threading.Event,
    ) -> None:
        tap = self.server
        parts = _Parts(tap.writer, time.time(), "websocket")
        unparsed = {
            "type": "unparsed",
            "method": self.command,
            "path": self.path,
            "stream_id": parts.id,
            "stream_protocol": parts.protocol,
        }
        try:
            raw = websocket.exchange(conn, tap.base_path + self.path, headers, body, parts.frame)
            if expired.is_set():
                raise TimeoutError
        except (OSError, http.client.HTTPException, websocket.WebSocketError, StreamError) as error:
            late = expired.is_set() or isinstance(error, TimeoutError)
            why = f"the agent sent no full reply in {tap.timeout:g} s" if late else str(error)
            row: dict[str, object] = {**unparsed, "error": parse_error or why}
            if message is not None:
                row = {
                    "type": "exchange",
                    "input": message,
                    "status": None,
                    "reply": None,
                    "error": why,
                    "stream_id": parts.id,
                    "stream_protocol": parts.protocol,
                }
            if self._write(row):
                self._error(504 if late else 502, f"nookku tap: {why}")
            return
        try:
            reply = tap.adapter.reply(raw)
        except AdapterError as error:
            if not self._write({**unparsed, "error": parse_error or f"response: {error}"}):
                return
        else:
            found = lone_surrogate(reply)
            if found is not None:
                if self._write({**unparsed, "error": f"the agent reply has {found}"}):
                    self._error(502, f"nookku tap: the agent reply has {found}")
                return
            if message is None:
                if not self._write({**unparsed, "error": parse_error or "unknown"}):
                    return
            else:
                adapter = tap.adapter
                config = (
                    {
                        "name": "json",
                        "message_field": adapter.message_field,
                        "reply_field": adapter.reply_field,
                    }
                    if isinstance(adapter, JsonAdapter)
                    else {"name": "openai"}
                )
                row = {
                    "type": "exchange",
                    "input": message,
                    "status": 200,
                    "reply": reply,
                    "stream_adapter": config,
                    **parts.fields(raw),
                }
                if not self._write(row):
                    return
        self._send(200, [("Content-Type", "application/json")], raw)

    def _exchange(
        self,
        conn: http.client.HTTPConnection,
        body: bytes,
        headers: dict[str, str],
        recorded: bool,
        message: str | None,
        parse_error: str | None,
        expired: threading.Event,
    ) -> None:
        """Send the request to the agent, then send its response to the caller and write the row."""
        tap, method, path = self.server, self.command, self.path
        started = time.time()
        try:
            conn.request(method, tap.base_path + path, body=body if body else None, headers=headers)
            resp = conn.getresponse()
            status, out_headers = resp.status, resp.getheaders()
            streamed = is_stream(resp.getheader("Content-Type")) and method != "HEAD"
            if not streamed:
                with resp:
                    out = _read_response(resp)
                if expired.is_set():
                    raise TimeoutError
        except (OSError, http.client.HTTPException) as e:
            # After the agent timeout, the tap answers 504 before the relay timeout (SPEC.md 4.3).
            late = isinstance(e, TimeoutError) or expired.is_set()
            over_limit = isinstance(e, _ResponseTooLarge)
            why = None
            if late:
                why = f"the agent sent no response in {tap.timeout:g} s"
            elif over_limit:
                why = str(e)
            row: dict[str, object] | None = None
            if message is not None:
                row = {
                    "type": "exchange",
                    "input": message,
                    "status": None,
                    "reply": None,
                    "error": why or f"agent unreachable: {e}",
                }
            elif recorded:
                note = parse_error or "unknown"
                if over_limit and not late:
                    note = f"{note}. {e}"
                row = {
                    "type": "unparsed",
                    "method": method,
                    "path": path,
                    "error": note,
                }
            if row is not None and not self._write(row):
                return
            why = why or f"the agent is unreachable: {e}"
            self._error(504 if late else 502, f"nookku tap: {why}")
            return
        if streamed:
            # The stream sends the status first, so it runs outside the try above. Thus no handler
            # sends a second status after the headers.
            with resp:
                self._stream(resp, recorded, message, parse_error, expired, started)
            return

        if recorded:
            unparsed: dict[str, object] = {"type": "unparsed", "method": method, "path": path}
            if message is None:
                row = {**unparsed, "error": parse_error or "unknown"}
            elif 200 <= status < 300:
                try:
                    reply = tap.adapter.reply(out)
                except AdapterError as e:
                    row = {**unparsed, "error": f"response: {e}"}
                else:
                    found = lone_surrogate(reply)
                    if found:
                        # The record cannot hold the reply, so the relay gets an error.
                        note = f"the agent reply has {found}"
                        row = {
                            "type": "exchange",
                            "input": message,
                            "status": None,
                            "reply": None,
                            "error": note,
                        }
                        if self._write(row):
                            self._error(502, f"nookku tap: {note}")
                        return
                    row = {"type": "exchange", "input": message, "status": status, "reply": reply}
            else:
                row = {
                    "type": "exchange",
                    "input": message,
                    "status": status,
                    "reply": None,
                    "error": f"HTTP {status}",
                }
            # The caller gets the response only after its row is in the record.
            if not self._write(row):
                return
        self._send(status, out_headers, out)

    def _stream(
        self,
        resp: http.client.HTTPResponse,
        recorded: bool,
        message: str | None,
        parse_error: str | None,
        expired: threading.Event,
        started: float,
    ) -> None:
        """Send each part of an SSE response to the caller when it comes (SPEC.md section 4.1).

        The tap writes the row when the stream ends, before the end of the response to the caller.
        The caller already has the status, so no error here sends a second status. If the tap
        cannot write the row, it writes the error to stderr and closes the connection. It does not
        send the end of a chunked body, so the caller gets an incomplete body.
        """
        length = resp.getheader("Content-Length")
        caller = True
        try:
            self.send_response_only(resp.status)
            for name, value in resp.getheaders():
                if name.lower() not in NOT_RETURNED:
                    self.send_header(name, value)
            if length is None:
                self.send_header("Transfer-Encoding", "chunked")
            else:
                self.send_header("Content-Length", length)
            self.end_headers()
            self.wfile.flush()
        except OSError:
            caller = False
        raw = bytearray()
        received = 0
        parts = _Parts(self.server.writer, started, "sse") if recorded else None
        # With a Content-Length, the caller has a full response only with the last byte. The tap
        # holds that byte until the row is in the record, so a failed write leaves it incomplete.
        held = b""
        failure = None
        while True:
            if parts is None and not caller:
                # No record and no caller: no one reads the rest of the stream.
                break
            try:
                part = resp.read1(65536)
            except (OSError, http.client.HTTPException) as e:
                failure = f"the stream from the agent stopped: {e}"
                break
            if not part:
                break
            received += len(part)
            if parts is not None:
                try:
                    parts.append(part)
                except StreamError as e:
                    failure = str(e)
                    break
                except OSError as e:
                    print(f"nookku tap: cannot write the record: {e}", file=sys.stderr)
                    self.close_connection = True
                    return
                raw += part
            if caller:
                # The record keeps all of the stream, also if the caller went away.
                try:
                    if length is not None:
                        data = held + part
                        chunk, held = data[:-1], data[-1:]
                    else:
                        chunk = b"%x\r\n%s\r\n" % (len(part), part)
                    if chunk:
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except OSError:
                    caller = False
        if expired.is_set():
            # The deadline of the tap stopped the read, so the stream is not complete (SPEC.md 4.3).
            failure = f"the agent sent no full response in {self.server.timeout:g} s"
        elif failure is None and length is not None and resp.length:
            # read1 gives b"" at an early end of a body with a Content-Length. It does not raise.
            failure = f"the stream from the agent stopped after {received} of {length} bytes"
        if parts is not None:
            try:
                self._stream_row(resp.status, bytes(raw), message, parse_error, failure, parts)
            except OSError as e:
                print(f"nookku tap: cannot write the record: {e}", file=sys.stderr)
                self.close_connection = True
                return
        if caller and held:
            try:
                self.wfile.write(held)
                self.wfile.flush()
            except OSError:
                caller = False
        if caller and failure is None and length is None:
            try:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except OSError:
                pass
        # After a failure, the caller gets an incomplete body, the same as from the agent.
        if failure is not None or not caller:
            self.close_connection = True

    def _stream_row(
        self,
        status: int,
        raw: bytes,
        message: str | None,
        parse_error: str | None,
        failure: str | None,
        parts: _Parts,
    ) -> None:
        """Write the row of a streamed response. A failed stream gets no reply, only an error."""
        tap, method, path = self.server, self.command, self.path
        unparsed = {
            "type": "unparsed",
            "method": method,
            "path": path,
            "stream_id": parts.id,
            "stream_protocol": parts.protocol,
        }
        if message is None:
            tap.writer.append({**unparsed, "error": parse_error or "unknown"})
            return
        row: dict[str, object] = {"type": "exchange", "input": message, "status": status}
        row["reply"] = None
        if not 200 <= status < 300:
            row["error"] = f"HTTP {status}"
        elif failure is not None:
            row["error"] = failure
        else:
            try:
                row["reply"] = tap.adapter.stream_reply(raw)
            except StreamError as e:
                row["error"] = str(e)
            except AdapterError as e:
                tap.writer.append({**unparsed, "error": f"response: {e}"})
                return
        row.update(parts.fields(raw))
        tap.writer.append(self._attached(row))

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _forward


def serve(tap: Tap) -> None:
    host, port = tap.server_address[:2]
    host = host.decode() if isinstance(host, bytes) else host
    print(
        f"nookku tap: listening on http://{host}:{port}/ "
        f"-> {tap.scheme}://{tap.agent_host}:{tap.agent_port}{tap.base_path}/",
        file=sys.stderr,
    )
    print(f"nookku tap: writing {tap.writer.path}", file=sys.stderr)
    try:
        tap.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        tap.server_close()


def start_in_thread(tap: Tap) -> threading.Thread:
    thread = threading.Thread(target=tap.serve_forever, daemon=True)
    thread.start()
    return thread
