"""
LANShare wire protocol (TCP, port 50500).

Every control message is a frame:

    +------------------+-----------------------------+
    | 4 bytes, BE u32  |  UTF-8 JSON object          |
    | body length      |  {"type": "...", ...}       |
    +------------------+-----------------------------+

TCP is a byte stream with no message boundaries, so the length prefix tells
the receiver exactly where one message ends and the next begins.

File contents are never put inside JSON. A FILE frame announces the relative
path and the exact size, the raw bytes follow straight on the socket, and a
FILE_END frame carries the SHA-256 of what was sent. The receiver hashes the
bytes while it writes them and only keeps the file if the two digests match.

Conversation for one transfer:

    sender                          receiver
    HELLO {name, files, bytes} ---->
                               <---- ACCEPT {name}   (or REJECT {reason})
    DIR  {path}               ---->                  (one per folder, keeps empty ones)
    FILE {path, size, mtime}  ---->
    <raw bytes>               ---->
    FILE_END {sha256}         ---->
    TEXT {text}               ---->                  (plain text / data message)
    DONE                      ---->
                               <---- SUMMARY {ok, bytes, failed: [...]}
    (sender re-sends any failed files, then DONE again)
    BYE                       ---->
"""

import hashlib
import json
import select
import socket
import struct
import threading

APP_ID = "LANShare"
PROTOCOL_VERSION = 1
TRANSFER_PORT = 50500
DISCOVERY_PORT = 50501

HEADER = struct.Struct(">I")          # 4-byte big-endian unsigned length
MAX_FRAME = 16 * 1024 * 1024          # a text message can be up to ~16 MB
CHUNK = 1024 * 1024                   # 1 MiB per read/send for file data
SOCK_BUFFER = 4 * 1024 * 1024         # larger kernel buffers = fewer stalls on fast links
CONNECT_TIMEOUT = 5.0
IO_TIMEOUT = 30.0


class Msg:
    HELLO = "HELLO"
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    DIR = "DIR"
    FILE = "FILE"
    FILE_END = "FILE_END"
    TEXT = "TEXT"
    DONE = "DONE"
    SUMMARY = "SUMMARY"
    CANCEL = "CANCEL"
    BYE = "BYE"
    ERROR = "ERROR"


class ProtocolError(Exception):
    """The other side sent something that does not follow the protocol."""


class ConnectionLost(ConnectionError):
    """The socket closed, reset or timed out in the middle of a transfer."""


class RemoteError(Exception):
    """The other side replied with REJECT or ERROR."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def tune_socket(sock):
    """Socket options used on both ends."""
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)   # control frames go out at once
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)   # OS notices a dead peer
    for opt in (socket.SO_SNDBUF, socket.SO_RCVBUF):
        try:
            sock.setsockopt(socket.SOL_SOCKET, opt, SOCK_BUFFER)
        except OSError:
            pass


class Channel:
    """
    A connected TCP socket plus framing helpers.

    Sending is guarded by a lock so two threads can never interleave their
    bytes on the same socket.
    """

    def __init__(self, sock, timeout=IO_TIMEOUT):
        self.sock = sock
        self.sock.settimeout(timeout)
        self._send_lock = threading.Lock()
        self.closed = False
        self.peer, self.peer_ip = "peer", ""
        try:
            name = sock.getpeername()
            if isinstance(name, tuple):
                self.peer, self.peer_ip = "%s:%d" % name[:2], name[0]
        except OSError:
            pass

    # ---- raw I/O ------------------------------------------------------
    def recv_exact(self, n):
        buf = bytearray()
        while len(buf) < n:
            try:
                part = self.sock.recv(min(n - len(buf), CHUNK))
            except socket.timeout:
                raise ConnectionLost("timed out waiting for %s" % self.peer)
            except OSError as e:
                raise ConnectionLost(str(e))
            if not part:
                raise ConnectionLost("connection closed by %s" % self.peer)
            buf.extend(part)
        return bytes(buf)

    def recv_into_file(self, f, size, on_chunk=None):
        """Read exactly `size` raw bytes into an open file. Returns their SHA-256."""
        h = hashlib.sha256()
        left = size
        view_buf = bytearray(CHUNK)
        view = memoryview(view_buf)
        while left > 0:
            want = min(CHUNK, left)
            try:
                n = self.sock.recv_into(view[:want], want)
            except socket.timeout:
                raise ConnectionLost("transfer stalled, %d bytes missing" % left)
            except OSError as e:
                raise ConnectionLost(str(e))
            if n == 0:
                raise ConnectionLost("connection dropped, %d bytes missing" % left)
            data = view[:n]
            f.write(data)
            h.update(data)
            left -= n
            if on_chunk:
                on_chunk(n)
        return h.hexdigest()

    def sendall(self, data):
        try:
            self.sock.sendall(data)
        except socket.timeout:
            raise ConnectionLost("timed out sending to %s" % self.peer)
        except OSError as e:
            raise ConnectionLost(str(e))

    # ---- frames -------------------------------------------------------
    def send(self, mtype, **fields):
        fields["type"] = mtype
        body = json.dumps(fields, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        with self._send_lock:
            self.sendall(HEADER.pack(len(body)) + body)

    def recv(self):
        (length,) = HEADER.unpack(self.recv_exact(HEADER.size))
        if length == 0 or length > MAX_FRAME:
            raise ProtocolError("bad frame length %d" % length)
        try:
            msg = json.loads(self.recv_exact(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ProtocolError("frame is not valid JSON: %s" % e)
        if not isinstance(msg, dict) or "type" not in msg:
            raise ProtocolError("frame has no type")
        return msg

    def expect(self, *types):
        msg = self.recv()
        if msg["type"] in (Msg.ERROR, Msg.REJECT):
            raise RemoteError(msg.get("reason", "rejected"))
        if types and msg["type"] not in types:
            raise ProtocolError("expected %s, got %s" % ("/".join(types), msg["type"]))
        return msg

    def readable(self, timeout=0.0):
        """True if data (or EOF) is waiting on the socket."""
        try:
            r, _, _ = select.select([self.sock], [], [], timeout)
        except (OSError, ValueError):
            return True
        return bool(r)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
