"""
Receiver: a TCP server that accepts transfers and saves them automatically.

    r = Receiver("D:/LANShare Received", on_event=print).start()
    ...
    r.stop()

One thread accepts connections; every sender gets its own thread, so two PCs
can send at the same time. Every file is written to `<name>.part`, hashed
while it arrives, and only renamed to its real name once the SHA-256 matches
the one the sender computed. Nothing is ever overwritten: a name that is
already taken becomes "name (2)".

Events (`on_event(kind, data)`), all carry "id" (one per transfer) except log:
    listening  {"port", "ips"}
    incoming   {"peer", "peer_ip", "files", "bytes", "items"}
    file       {"path", "size"}
    progress   {"done", "total", "percent", "speed", "avg_speed", "eta", ...}
    text       {"peer", "text", "saved"}
    finished   {"peer", "files", "bytes", "seconds", "avg_speed", "saved_to"}
    failed     {"peer", "error"}
    log        {"text", "level"}
"""

import itertools
import os
import shutil
import socket
import threading
import time
import uuid
import zipfile

from lanshare import history
from lanshare.discovery import DiscoveryResponder
from lanshare.protocol import (CHUNK, DISCOVERY_PORT, PROTOCOL_VERSION, TRANSFER_PORT, Channel,
                               ConnectionLost, Msg, ProtocolError, RemoteError, tune_socket)
from lanshare.utils import SpeedMeter, human_size, human_speed, pc_name, safe_parts

HELLO_TIMEOUT = 10.0
DISK_MARGIN = 16 * 1024 * 1024


def default_save_dir():
    for base in (os.path.join(os.path.expanduser("~"), "Downloads"), os.path.expanduser("~")):
        if os.path.isdir(base):
            return os.path.join(base, "LANShare Received")
    return os.path.abspath("LANShare Received")


class Receiver:
    def __init__(self, save_dir=None, port=TRANSFER_PORT, host="0.0.0.0", name=None, on_event=None,
                 discoverable=True, discovery_port=DISCOVERY_PORT, keep_history=True, max_clients=8):
        self.save_dir = os.path.abspath(save_dir or default_save_dir())
        self.port = port
        self.host = host
        self.name = name or pc_name()
        self.on_event = on_event or (lambda kind, data: None)
        self.discoverable = discoverable
        self.discovery_port = discovery_port
        self.keep_history = keep_history
        self._slots = threading.BoundedSemaphore(max_clients)
        self._srv = None
        self._responder = None
        self._stop = threading.Event()
        self._thread = None
        self._ids = itertools.count(1)
        self._names_lock = threading.Lock()
        self._reserved = set()            # names promised to running transfers
        self.running = False

    # ------------------------------------------------------------------
    def _emit(self, kind, **data):
        try:
            self.on_event(kind, data)
        except Exception:
            pass

    def log(self, text, level="info"):
        self._emit("log", text=text, level=level)

    # ------------------------------------------------------------------
    def start(self):
        os.makedirs(self.save_dir, exist_ok=True)
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":          # on Windows SO_REUSEADDR would let two apps share the port
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(16)
        srv.settimeout(0.5)          # wake up regularly to notice stop()
        self.port = srv.getsockname()[1]
        self._srv = srv
        self._stop.clear()
        if self.discoverable:
            try:
                self._responder = DiscoveryResponder(self.port, self.name, self.discovery_port).start()
            except OSError as e:
                self.log("auto-discovery unavailable (UDP %d busy: %s); senders can still type this "
                         "PC's IP" % (self.discovery_port, e.strerror or e), "warn")
        self._thread = threading.Thread(target=self._accept_loop, name="receiver-accept", daemon=True)
        self._thread.start()
        self.running = True
        self._emit("listening", port=self.port)
        self.log("receiving on TCP %d, saving to %s" % (self.port, self.save_dir))
        return self

    def stop(self):
        self._stop.set()
        if self._responder:
            self._responder.stop()
            self._responder = None
        if self._thread:
            self._thread.join(timeout=2)
        if self._srv:
            self._srv.close()
            self._srv = None
        self.running = False
        self.log("receiving stopped")

    def set_save_dir(self, path):
        self.save_dir = os.path.abspath(path)
        os.makedirs(self.save_dir, exist_ok=True)

    # ------------------------------------------------------------------
    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                sock, addr = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            if not self._slots.acquire(blocking=False):
                ch = Channel(sock)
                try:
                    ch.send(Msg.REJECT, reason="receiver is busy with too many transfers")
                except ConnectionLost:
                    pass
                ch.close()
                continue
            tune_socket(sock)
            tid = next(self._ids)
            threading.Thread(target=self._session, args=(sock, addr, tid),
                             name="transfer-%d-%s" % (tid, addr[0]), daemon=True).start()

    def _session(self, sock, addr, tid):
        try:
            _Transfer(self, Channel(sock), tid).run()
        finally:
            self._slots.release()

    # ------------------------------------------------------------------
    def _claim(self, top, tops):
        """Map a top-level name to a free name in the save folder (never overwrite)."""
        if top in tops:
            return tops[top]
        with self._names_lock:
            stem, ext = os.path.splitext(top)
            candidate, i = top, 2
            while (os.path.exists(os.path.join(self.save_dir, candidate))
                   or os.path.exists(os.path.join(self.save_dir, candidate + ".part"))
                   or candidate.lower() in self._reserved):
                candidate = "%s (%d)%s" % (stem, i, ext)
                i += 1
            self._reserved.add(candidate.lower())
        tops[top] = candidate
        return candidate

    def _release(self, tops):
        with self._names_lock:
            for name in tops.values():
                self._reserved.discard(name.lower())

    def target(self, rel, tops):
        parts = safe_parts(rel)
        parts[0] = self._claim(parts[0], tops)
        dest = os.path.abspath(os.path.join(self.save_dir, *parts))
        if os.path.commonpath([self.save_dir, dest]) != self.save_dir:
            raise ValueError("path escapes the save folder: %r" % rel)
        return dest


class _Transfer:
    """One incoming connection, from HELLO to BYE."""

    def __init__(self, receiver, ch, tid):
        self.r = receiver
        self.ch = ch
        self.id = tid
        self.tops = {}
        self.peer = ch.peer_ip
        self.files_ok = 0
        self.bytes_ok = 0
        self.failed = []
        self.saved = []
        self.texts = 0
        self.meter = None
        self._last = 0.0

    def emit(self, kind, **data):
        self.r._emit(kind, id=self.id, **data)

    def run(self):
        r, ch = self.r, self.ch
        started = time.perf_counter()
        hello = {}
        status, error = "failed", None
        try:
            ch.sock.settimeout(HELLO_TIMEOUT)
            hello = ch.expect(Msg.HELLO)
            ch.sock.settimeout(30.0)
            self.peer = str(hello.get("name") or ch.peer_ip)[:64]
            if hello.get("version") != PROTOCOL_VERSION:
                ch.send(Msg.REJECT, reason="version mismatch: receiver speaks v%d" % PROTOCOL_VERSION)
                raise RemoteError("sender uses protocol v%s" % hello.get("version"))
            total = int(hello.get("bytes") or 0)
            os.makedirs(r.save_dir, exist_ok=True)
            free = shutil.disk_usage(r.save_dir).free
            if total + DISK_MARGIN > free:
                reason = "not enough disk space on %s: need %s, free %s" % (r.name, human_size(total),
                                                                             human_size(free))
                ch.send(Msg.REJECT, reason=reason)
                raise RemoteError(reason)
            ch.send(Msg.ACCEPT, name=r.name, save_dir=os.path.basename(r.save_dir))
            self.meter = SpeedMeter(total)
            self.emit("incoming", peer=self.peer, peer_ip=ch.peer_ip, files=hello.get("files", 0),
                      bytes=total, items=hello.get("items", []))
            r.log("[%d] %s (%s) is sending %d file(s), %s"
                  % (self.id, self.peer, ch.peer_ip, hello.get("files", 0), human_size(total)))
            status = self._loop()
        except RemoteError as e:
            error = str(e)
            r.log("[%d] rejected: %s" % (self.id, e), "warn")
        except (ConnectionLost, ProtocolError, OSError, ValueError) as e:
            error = str(e)
            r.log("[%d] transfer from %s failed: %s" % (self.id, self.peer, e), "error")
            try:
                ch.send(Msg.ERROR, reason=error)
            except (ConnectionLost, OSError):
                pass
        finally:
            ch.close()
            r._release(self.tops)

        seconds = time.perf_counter() - started
        avg = self.bytes_ok / seconds if seconds else 0.0
        if status != "ok":
            error = error or "cancelled by sender"
        if r.keep_history and hello:          # written before the event so the GUI sees it at once
            history.record("received", status, peer=self.peer, peer_ip=self.ch.peer_ip,
                           items=hello.get("items", []), files=self.files_ok, bytes=self.bytes_ok,
                           seconds=round(seconds, 3), avg_speed=avg, saved_to=r.save_dir, error=error)
        if status == "ok":
            self.emit("finished", peer=self.peer, files=self.files_ok, bytes=self.bytes_ok,
                      seconds=round(seconds, 3), avg_speed=avg, saved_to=r.save_dir, saved=self.saved)
            r.log("[%d] received %d file(s), %s from %s in %.2f s (%s), all SHA-256 verified"
                  % (self.id, self.files_ok, human_size(self.bytes_ok), self.peer, seconds, human_speed(avg)))
        else:
            self.emit("failed", peer=self.peer, error=error, cancelled=(status == "cancelled"))

    # ------------------------------------------------------------------
    def _loop(self):
        ch = self.ch
        while True:
            msg = ch.recv()
            t = msg["type"]
            if t == Msg.DIR:
                os.makedirs(self.r.target(msg.get("path", ""), self.tops), exist_ok=True)
            elif t == Msg.FILE:
                self._receive_file(msg)
            elif t == Msg.TEXT:
                self._receive_text(msg)
            elif t == Msg.DONE:
                ch.send(Msg.SUMMARY, files_ok=self.files_ok, bytes=self.bytes_ok, failed=self.failed,
                        saved=self.r.save_dir)
                self.failed = []          # the sender re-sends these next
            elif t == Msg.BYE:
                return "ok"
            elif t == Msg.CANCEL:
                self.r.log("[%d] %s cancelled the transfer" % (self.id, self.peer), "warn")
                return "cancelled"
            else:
                raise ProtocolError("unexpected %s" % t)

    def _progress(self, n, file_done, file_size, force=False):
        self.meter.add(n)
        now = time.perf_counter()
        if force or now - self._last >= 0.1:
            self._last = now
            self.emit("progress", file_done=file_done, file_size=file_size, **self.meter.snapshot())

    def _receive_file(self, msg):
        rel = msg.get("path", "")
        size = int(msg.get("size") or 0)
        if size < 0:
            raise ProtocolError("negative file size")
        extract = msg.get("extract")
        if extract == "zip":
            folder = self.r.target(rel, self.tops)
            tmp = os.path.join(self.r.save_dir, ".lanshare-%s.zip.part" % uuid.uuid4().hex[:8])
        else:
            dest = self.r.target(rel, self.tops)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".part"
        self.emit("file", path=rel, size=size)

        done = [0]

        def on_chunk(n):
            done[0] += n
            self._progress(n, done[0], size)

        try:
            with open(tmp, "wb") as f:
                digest = self.ch.recv_into_file(f, size, on_chunk)
            end = self.ch.expect(Msg.FILE_END)
        except BaseException:
            _remove(tmp)                  # never leave a half file that looks complete
            raise
        self._progress(0, size, size, force=True)

        if digest != end.get("sha256"):
            _remove(tmp)
            self.failed.append(rel)
            self.r.log("[%d] checksum mismatch on %s, asking for it again" % (self.id, rel), "warn")
            return
        if extract == "zip":
            try:
                count = _extract_zip(tmp, folder)
            finally:
                _remove(tmp)
            self.files_ok += count
            self.saved.append(folder)
        else:
            os.replace(tmp, dest)
            if msg.get("mtime"):
                try:
                    os.utime(dest, (msg["mtime"], msg["mtime"]))
                except (OSError, TypeError, ValueError):
                    pass
            self.files_ok += 1
            if os.path.dirname(dest) == self.r.save_dir:
                self.saved.append(dest)
        self.bytes_ok += size

    def _receive_text(self, msg):
        text = str(msg.get("text", ""))
        folder = os.path.join(self.r.save_dir, "Messages")
        os.makedirs(folder, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H-%M-%S")
        safe_peer = "".join(c if c.isalnum() or c in "-_" else "_" for c in self.peer)
        path = os.path.join(folder, "%s from %s.txt" % (stamp, safe_peer))
        if os.path.exists(path):
            path = path[:-4] + " (%d).txt" % (self.texts + 2)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        self.texts += 1
        n = len(text.encode("utf-8"))
        self.bytes_ok += n
        self._progress(n, n, n, force=True)
        self.emit("text", peer=self.peer, text=text, saved=path)
        self.r.log("[%d] text message from %s (%d chars) saved to %s" % (self.id, self.peer, len(text), path))


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _extract_zip(zip_path, folder):
    """Extract a received zip into `folder`, refusing any entry that would escape it."""
    os.makedirs(folder, exist_ok=True)
    root = os.path.abspath(folder)
    count = 0
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            parts = safe_parts(info.filename)
            out = os.path.abspath(os.path.join(root, *parts))
            if os.path.commonpath([root, out]) != root:
                raise ValueError("zip entry escapes the folder: %r" % info.filename)
            if info.is_dir():
                os.makedirs(out, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(info) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
            count += 1
    return count
