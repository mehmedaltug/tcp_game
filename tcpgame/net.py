"""
Socket layer (client-server).

Message format on the wire: one JSON object per line (UTF-8, terminated by '\\n').

    client -> server  {"type": "HELLO", "version": 1}
    server -> client  {"type": "WELCOME", "mode": "auto"|"two", "first": "A"|"B",
                       "time_limit": 60, "server_side": "A", "client_side": "B",
                       "bot": {...}}
    client -> server  {"type": "ACTION", "base": n, "ev": {"kind": "PKT", "seq":..,
                       "ack":.., "rwnd":.., "len":..}}      or  "ev": {"kind": "ERROR"}
    server -> client  {"type": "EVENT", "n": n, "ev": {...,"side": "A"|"B"},
                       "score": {"A":..,"B":..}, "check": "<state fingerprint>"}
    server -> client  {"type": "REJECT", "reason": "..."}
    server -> client  {"type": "SETTINGS", "time_limit": 45, "bot": {...}}
    either            {"type": "BYE"}

The server is the only place where events get their order (number n).  Both
programs apply the numbered events to their own engine, so they always agree.
"""

import json
import queue
import socket
import threading

DEFAULT_PORT = 5050


class Connection:
    """Line-based JSON connection.  Received messages go into `inbox` (a queue),
    which the GUI polls; network errors are delivered as {"type": "_CLOSED"}."""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.inbox: "queue.Queue[dict]" = queue.Queue()
        self._lock = threading.Lock()
        self._alive = True
        threading.Thread(target=self._reader, daemon=True).start()

    def send(self, msg: dict) -> None:
        data = (json.dumps(msg) + "\n").encode("utf-8")
        with self._lock:
            try:
                self.sock.sendall(data)
            except OSError as exc:
                self._closed("send failed: %s" % exc)

    def _reader(self) -> None:
        buf = b""
        try:
            while self._alive:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if line.strip():
                        try:
                            self.inbox.put(json.loads(line.decode("utf-8")))
                        except ValueError:
                            self.inbox.put({"type": "_BAD", "raw": line.decode("utf-8", "replace")})
        except OSError as exc:
            self._closed(str(exc))
            return
        self._closed("connection closed by peer")

    def _closed(self, why: str) -> None:
        if self._alive:
            self._alive = False
            self.inbox.put({"type": "_CLOSED", "why": why})

    def close(self) -> None:
        self._alive = False
        try:
            self.sock.close()
        except OSError:
            pass


def listen(port: int, host: str = "0.0.0.0") -> socket.socket:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(1)
    return srv


def accept_async(srv: socket.socket, result: "queue.Queue") -> None:
    """Wait for the client in a background thread; puts the Connection in `result`."""
    def run():
        try:
            sock, addr = srv.accept()
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            result.put((Connection(sock), addr))
        except OSError as exc:
            result.put((None, str(exc)))
    threading.Thread(target=run, daemon=True).start()


def connect(host: str, port: int, timeout: float = 5.0) -> Connection:
    sock = socket.create_connection((host, port), timeout=timeout)
    sock.settimeout(None)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return Connection(sock)
