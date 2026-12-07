"""
Sender: connects to a receiver over TCP and streams files, folders and text.

Usage (no GUI):

    s = Sender("169.254.10.20", on_event=print)
    result = s.send([Item.file("a.mp4"), Item.folder("Photos"), Item.text("hello")])

Events go to `on_event(kind, data)` so the GUI, CLI and experiments can show
them their own way:

    status    {"text"}
    start     {"files", "bytes", "peer"}
    file      {"path", "index", "count", "size"}
    progress  {"done", "total", "percent", "speed", "avg_speed", "eta", "elapsed", "file_done", "file_size"}
    log       {"text", "level"}
"""

import hashlib
import os
import socket
import tempfile
import time
import zipfile

from lanshare.protocol import (CONNECT_TIMEOUT, CHUNK, IO_TIMEOUT, PROTOCOL_VERSION, TRANSFER_PORT,
                               Channel, ConnectionLost, Msg, RemoteError, tune_socket)
from lanshare.utils import SpeedMeter, human_size, human_speed, os_name, pc_name

MAX_RESEND_ROUNDS = 2


class TransferCancelled(Exception):
    pass


class Item:
    """One thing the user picked: a file, a folder or a piece of text."""

    def __init__(self, kind, value):
        self.kind = kind            # "file" | "folder" | "text"
        self.value = value

    @classmethod
    def file(cls, path):
        return cls("file", os.path.abspath(path))

    @classmethod
    def folder(cls, path):
        return cls("folder", os.path.abspath(path))

    @classmethod
    def text(cls, text):
        return cls("text", text)

    @classmethod
    def from_path(cls, path):
        return cls.folder(path) if os.path.isdir(path) else cls.file(path)

    @property
    def name(self):
        if self.kind == "text":
            first = self.value.strip().splitlines()[0] if self.value.strip() else ""
            return "Text: " + (first[:40] + ("..." if len(first) > 40 else ""))
        return os.path.basename(self.value.rstrip("/\\")) or self.value

    def __repr__(self):
        return "Item(%s, %r)" % (self.kind, self.value)


def folder_stats(path):
    """(file count, total bytes) of a folder, without following links."""
    files = size = 0
    for root, _dirs, names in os.walk(path):
        for n in names:
            try:
                size += os.path.getsize(os.path.join(root, n))
                files += 1
            except OSError:
                pass
    return files, size


class _Entry:
    """One step of the plan: a DIR, a FILE (maybe a zip to extract) or a TEXT."""

    def __init__(self, kind, rel, src=None, size=0, mtime=None, text=None, extract=None):
        self.kind, self.rel, self.src, self.size = kind, rel, src, size
        self.mtime, self.text, self.extract = mtime, text, extract


class Sender:
    def __init__(self, host, port=TRANSFER_PORT, on_event=None, cancel_event=None, name=None):
        self.host = host
        self.port = int(port)
        self.on_event = on_event or (lambda kind, data: None)
        self.cancel_event = cancel_event
        self.name = name or pc_name()
        self._temp_files = []

    # ------------------------------------------------------------------
    def _emit(self, kind, **data):
        try:
            self.on_event(kind, data)
        except Exception:
            pass                       # a broken UI callback must never stop the transfer

    def log(self, text, level="info"):
        self._emit("log", text=text, level=level)

    def _check_cancel(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise TransferCancelled("transfer cancelled")

    # ------------------------------------------------------------------
    def _plan(self, items, compress):
        """Expand the picked items into an ordered list of DIR/FILE/TEXT steps."""
        plan = []
        for item in items:
            self._check_cancel()
            if item.kind == "text":
                plan.append(_Entry("text", None, text=item.value, size=len(item.value.encode("utf-8"))))
            elif item.kind == "file":
                st = os.stat(item.value)
                plan.append(_Entry("file", os.path.basename(item.value), item.value, st.st_size, st.st_mtime))
            elif item.kind == "folder":
                top = os.path.basename(item.value.rstrip("/\\")) or "folder"
                if compress:
                    plan.append(self._zip_folder(item.value, top))
                    continue
                for root, dirs, names in os.walk(item.value):
                    dirs.sort()
                    rel_root = os.path.relpath(root, item.value)
                    rel_root = top if rel_root == "." else top + "/" + rel_root.replace(os.sep, "/")
                    plan.append(_Entry("dir", rel_root))       # keeps empty folders too
                    for n in sorted(names):
                        p = os.path.join(root, n)
                        try:
                            st = os.stat(p)
                        except OSError as e:
                            self.log("skipped %s: %s" % (p, e.strerror or e), "warn")
                            continue
                        plan.append(_Entry("file", rel_root + "/" + n, p, st.st_size, st.st_mtime))
            else:
                raise ValueError("unknown item kind %r" % item.kind)
        return plan

    def _zip_folder(self, folder, top):
        """Bonus: compress a whole folder into one zip before sending it."""
        self._emit("status", text="Compressing %s ..." % top)
        fd, tmp = tempfile.mkstemp(prefix="lanshare-", suffix=".zip")
        os.close(fd)
        self._temp_files.append(tmp)
        t0 = time.perf_counter()
        raw = 0
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for root, dirs, names in os.walk(folder):
                dirs.sort()
                rel_root = os.path.relpath(root, folder)
                if rel_root != "." and not names and not dirs:
                    z.writestr(rel_root.replace(os.sep, "/") + "/", b"")   # empty folder
                for n in sorted(names):
                    self._check_cancel()
                    p = os.path.join(root, n)
                    try:
                        z.write(p, os.path.relpath(p, folder).replace(os.sep, "/"))
                        raw += os.path.getsize(p)
                    except OSError as e:
                        self.log("skipped %s: %s" % (p, e.strerror or e), "warn")
        size = os.path.getsize(tmp)
        self.log("compressed %s: %s -> %s (%.0f%%) in %.2f s"
                 % (top, human_size(raw), human_size(size), size * 100.0 / raw if raw else 100,
                    time.perf_counter() - t0))
        return _Entry("file", top, tmp, size, None, extract="zip")

    # ------------------------------------------------------------------
    def connect(self):
        self._emit("status", text="Connecting to %s:%d ..." % (self.host, self.port))
        try:
            sock = socket.create_connection((self.host, self.port), timeout=CONNECT_TIMEOUT)
        except socket.timeout:
            raise ConnectionLost("no answer from %s:%d - is LANShare receiving on that PC and the "
                                 "firewall open?" % (self.host, self.port))
        except ConnectionRefusedError:
            raise ConnectionLost("%s refused the connection - receive mode is not switched on there"
                                 % self.host)
        except OSError as e:
            raise ConnectionLost("cannot reach %s (%s) - check the cable and the IP"
                                 % (self.host, e.strerror or e))
        tune_socket(sock)
        return Channel(sock, timeout=IO_TIMEOUT)

    def send(self, items, compress=False):
        """Send everything in `items`. Returns a result dict; raises on failure."""
        if not items:
            raise ValueError("nothing to send")
        started = time.perf_counter()
        ch = None
        try:
            self._emit("status", text="Preparing...")
            plan = self._plan(items, compress)
            files = [e for e in plan if e.kind == "file"]
            total = sum(e.size for e in plan if e.kind in ("file", "text"))

            ch = self.connect()
            ch.send(Msg.HELLO, version=PROTOCOL_VERSION, name=self.name, os=os_name(),
                    files=len(files), bytes=total, items=[i.name for i in items][:20])
            accept = ch.expect(Msg.ACCEPT)
            peer_name = accept.get("name", self.host)
            self.log("connected to %s (%s)" % (peer_name, ch.peer))
            self._emit("start", files=len(files), bytes=total, peer=peer_name)

            meter = SpeedMeter(total)
            by_rel = {}
            index = 0
            for e in plan:
                self._check_cancel()
                self._check_incoming(ch)
                if e.kind == "dir":
                    ch.send(Msg.DIR, path=e.rel)
                elif e.kind == "text":
                    ch.send(Msg.TEXT, text=e.text)
                    meter.add(e.size)
                    self._emit("progress", file_done=e.size, file_size=e.size, **meter.snapshot())
                else:
                    index += 1
                    by_rel[e.rel] = e
                    self._send_file(ch, e, index, len(files), meter)

            # Ask the receiver what it verified; re-send anything that failed.
            summary = None
            for round_no in range(MAX_RESEND_ROUNDS + 1):
                ch.send(Msg.DONE)
                summary = ch.expect(Msg.SUMMARY)
                failed = summary.get("failed") or []
                if not failed:
                    break
                if round_no == MAX_RESEND_ROUNDS:
                    raise RemoteError("%d file(s) failed verification after %d retries: %s"
                                      % (len(failed), MAX_RESEND_ROUNDS, ", ".join(failed[:5])))
                self.log("receiver reported %d corrupted file(s), sending again" % len(failed), "warn")
                for rel in failed:
                    e = by_rel.get(rel)
                    if e:
                        meter.total += e.size
                        self._send_file(ch, e, 0, len(failed), meter)
            try:
                ch.send(Msg.BYE)
            except ConnectionLost:
                pass

            elapsed = time.perf_counter() - started
            result = {
                "peer": peer_name,
                "peer_ip": ch.peer_ip,
                "files": summary.get("files_ok", len(files)),
                "bytes": total,
                "seconds": round(elapsed, 3),
                "avg_speed": total / elapsed if elapsed else 0.0,
                "saved_to": summary.get("saved"),
                "items": [i.name for i in items],
            }
            self.log("done: %d file(s), %s in %.2f s (%s average), all verified"
                     % (result["files"], human_size(total), elapsed, human_speed(result["avg_speed"])))
            return result
        except TransferCancelled:
            if ch:
                try:
                    ch.send(Msg.CANCEL)
                except ConnectionLost:
                    pass
            raise
        finally:
            if ch:
                ch.close()
            for tmp in self._temp_files:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            self._temp_files = []

    def _check_incoming(self, ch):
        """The receiver normally stays quiet; if it says something mid-transfer it is an error."""
        if ch.readable(0):
            msg = ch.recv()
            if msg["type"] in (Msg.ERROR, Msg.REJECT, Msg.CANCEL):
                raise RemoteError(msg.get("reason", "receiver stopped the transfer"))

    def _send_file(self, ch, e, index, count, meter):
        try:
            f = open(e.src, "rb")
        except OSError as err:
            raise OSError("cannot read %s: %s" % (e.src, err.strerror or err))
        with f:
            self._emit("file", path=e.rel, index=index, count=count, size=e.size)
            ch.send(Msg.FILE, path=e.rel, size=e.size, mtime=e.mtime, extract=e.extract)
            h = hashlib.sha256()
            sent = 0
            last = 0.0
            while sent < e.size:
                self._check_cancel()
                block = f.read(min(CHUNK, e.size - sent))
                if not block:
                    raise OSError("%s got shorter while it was being sent" % e.src)
                ch.sendall(block)
                h.update(block)
                sent += len(block)
                meter.add(len(block))
                now = time.perf_counter()
                if now - last >= 0.1 or sent == e.size:
                    self._emit("progress", file_done=sent, file_size=e.size, **meter.snapshot())
                    last = now
            if e.size == 0:
                self._emit("progress", file_done=0, file_size=0, **meter.snapshot())
            ch.send(Msg.FILE_END, path=e.rel, sha256=h.hexdigest())


def send_items(host, paths=(), texts=(), port=TRANSFER_PORT, compress=False, on_event=None):
    """Convenience wrapper used by the CLI and the experiments."""
    items = [Item.from_path(p) for p in paths] + [Item.text(t) for t in texts]
    return Sender(host, port, on_event=on_event).send(items, compress=compress)

