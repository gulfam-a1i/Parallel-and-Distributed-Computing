"""
End-to-end tests: a real Receiver and a real Sender talking over TCP on
127.0.0.1. Run with:  python -m pytest tests -q
"""

import hashlib
import os
import socket
import threading
import time
import zipfile

import pytest

from lanshare import history
from lanshare.protocol import HEADER, Channel, Msg, RemoteError
from lanshare.receiver import Receiver, _extract_zip
from lanshare.sender import Item, Sender, TransferCancelled


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LANSHARE_HOME", str(tmp_path / "home"))


@pytest.fixture
def receiver(tmp_path):
    events = []
    r = Receiver(tmp_path / "inbox", port=0, discoverable=False,
                 on_event=lambda k, d: events.append((k, d))).start()
    r.events = events
    yield r
    r.stop()


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def tree(root):
    """{relative path: sha256 or 'DIR'} for every file and folder under root."""
    out = {}
    for base, dirs, files in os.walk(root):
        for d in dirs:
            out[os.path.relpath(os.path.join(base, d), root).replace(os.sep, "/")] = "DIR"
        for f in files:
            p = os.path.join(base, f)
            out[os.path.relpath(p, root).replace(os.sep, "/")] = sha(p)
    return out


def make_folder(root):
    os.makedirs(root / "sub" / "deeper")
    os.makedirs(root / "empty")
    (root / "a.txt").write_text("hello LAN")
    (root / "zero.bin").write_bytes(b"")
    (root / "sub" / "b.bin").write_bytes(os.urandom(3 * 1024 * 1024 + 17))   # crosses chunk boundaries
    (root / "sub" / "deeper" / "c.txt").write_text("x" * 5000)
    (root / "sub" / "deeper" / "unicode ñame.txt").write_text("ok")
    return root


def wait_for(events, kind, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        hits = [d for k, d in events if k == kind]
        if hits:
            return hits
        time.sleep(0.02)
    raise AssertionError("no %s event" % kind)


def test_single_file_is_identical(receiver, tmp_path):
    src = tmp_path / "movie.bin"
    src.write_bytes(os.urandom(2_500_000))
    res = Sender("127.0.0.1", receiver.port).send([Item.file(src)])
    out = os.path.join(receiver.save_dir, "movie.bin")
    assert sha(out) == sha(src)
    assert os.path.getsize(out) == os.path.getsize(src)
    assert res["files"] == 1 and res["bytes"] == 2_500_000
    assert int(os.path.getmtime(out)) == int(os.path.getmtime(src))     # modified time kept


def test_folder_keeps_structure_and_empty_dirs(receiver, tmp_path):
    src = make_folder(tmp_path / "Project")
    res = Sender("127.0.0.1", receiver.port).send([Item.folder(src)])
    assert tree(os.path.join(receiver.save_dir, "Project")) == tree(src)
    assert res["files"] == 5


def test_compressed_folder_matches(receiver, tmp_path):
    src = make_folder(tmp_path / "Zipped")
    Sender("127.0.0.1", receiver.port).send([Item.folder(src)], compress=True)
    assert tree(os.path.join(receiver.save_dir, "Zipped")) == tree(src)
    assert not [f for f in os.listdir(receiver.save_dir) if f.endswith(".part")]


def test_text_and_multiple_items(receiver, tmp_path):
    f1 = tmp_path / "one.txt"
    f1.write_text("1")
    folder = make_folder(tmp_path / "F")
    Sender("127.0.0.1", receiver.port).send([Item.file(f1), Item.folder(folder), Item.text("Salam, data!")])
    texts = wait_for(receiver.events, "text")
    assert texts[0]["text"] == "Salam, data!"
    assert open(texts[0]["saved"], encoding="utf-8").read() == "Salam, data!"
    assert os.path.exists(os.path.join(receiver.save_dir, "one.txt"))
    assert tree(os.path.join(receiver.save_dir, "F")) == tree(folder)


def test_never_overwrites(receiver, tmp_path):
    src = tmp_path / "report.txt"
    src.write_text("v1")
    Sender("127.0.0.1", receiver.port).send([Item.file(src)])
    src.write_text("v2")
    Sender("127.0.0.1", receiver.port).send([Item.file(src)])
    assert open(os.path.join(receiver.save_dir, "report.txt")).read() == "v1"
    assert open(os.path.join(receiver.save_dir, "report (2).txt")).read() == "v2"


def test_two_senders_at_once(receiver, tmp_path):
    """The receiver runs one thread per connection, so parallel senders both succeed."""
    files = []
    for i in range(2):
        p = tmp_path / ("par%d.bin" % i)
        p.write_bytes(os.urandom(4_000_000))
        files.append(p)
    errors = []

    def go(p):
        try:
            Sender("127.0.0.1", receiver.port).send([Item.file(p)])
        except Exception as e:      # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=go, args=(p,)) for p in files]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert not errors
    for p in files:
        assert sha(os.path.join(receiver.save_dir, p.name)) == sha(p)


def test_history_is_written(receiver, tmp_path):
    src = tmp_path / "h.txt"
    src.write_text("abc")
    Sender("127.0.0.1", receiver.port).send([Item.file(src)])
    wait_for(receiver.events, "finished")
    rows = history.load()
    assert rows[0]["direction"] == "received" and rows[0]["status"] == "ok" and rows[0]["files"] == 1


def test_progress_events_reach_100(receiver, tmp_path):
    src = tmp_path / "p.bin"
    src.write_bytes(os.urandom(3_000_000))
    events = []
    Sender("127.0.0.1", receiver.port, on_event=lambda k, d: events.append((k, d))).send([Item.file(src)])
    prog = [d for k, d in events if k == "progress"]
    assert prog and prog[-1]["percent"] == 100.0 and prog[-1]["done"] == 3_000_000
    assert all(p["speed"] >= 0 for p in prog)


def test_cancel_removes_partial_file(receiver, tmp_path):
    src = tmp_path / "huge.bin"
    with open(src, "wb") as f:
        f.truncate(300 * 1024 * 1024)        # sparse 300 MB
    cancel = threading.Event()

    def on_event(kind, d):
        if kind == "progress" and d["done"] > 5 * 1024 * 1024:
            cancel.set()

    with pytest.raises(TransferCancelled):
        Sender("127.0.0.1", receiver.port, on_event=on_event, cancel_event=cancel).send([Item.file(src)])
    wait_for(receiver.events, "failed")
    time.sleep(0.2)
    assert not os.listdir(receiver.save_dir)


def test_unreachable_receiver_gives_clear_error():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                               # nothing listens there now
    with pytest.raises(ConnectionError) as e:
        Sender("127.0.0.1", port).send([Item.text("x")])
    assert "refused" in str(e.value)


def _raw_client(port):
    sock = socket.create_connection(("127.0.0.1", port))
    ch = Channel(sock)
    return ch


def test_path_traversal_is_blocked(receiver, tmp_path):
    ch = _raw_client(receiver.port)
    ch.send(Msg.HELLO, version=1, name="evil", files=1, bytes=4)
    ch.expect(Msg.ACCEPT)
    ch.send(Msg.FILE, path="../../escape.txt", size=4)
    ch.sendall(b"evil")
    with pytest.raises((RemoteError, ConnectionError)):
        ch.send(Msg.FILE_END, sha256="x")
        ch.expect(Msg.SUMMARY)
    ch.close()
    assert not (tmp_path / "escape.txt").exists()
    assert not os.path.exists(os.path.join(os.path.dirname(receiver.save_dir), "escape.txt"))


def test_corrupted_file_is_reported_and_not_kept(receiver):
    ch = _raw_client(receiver.port)
    ch.send(Msg.HELLO, version=1, name="t", files=1, bytes=5)
    ch.expect(Msg.ACCEPT)
    ch.send(Msg.FILE, path="bad.txt", size=5)
    ch.sendall(b"hello")
    ch.send(Msg.FILE_END, sha256=hashlib.sha256(b"HELLO").hexdigest())    # wrong digest
    ch.send(Msg.DONE)
    summary = ch.expect(Msg.SUMMARY)
    assert summary["failed"] == ["bad.txt"]
    ch.send(Msg.BYE)
    ch.close()
    assert not os.path.exists(os.path.join(receiver.save_dir, "bad.txt"))
    assert not os.path.exists(os.path.join(receiver.save_dir, "bad.txt.part"))


def test_version_mismatch_rejected(receiver):
    ch = _raw_client(receiver.port)
    ch.send(Msg.HELLO, version=99, name="old", files=0, bytes=0)
    with pytest.raises(RemoteError, match="version"):
        ch.expect(Msg.ACCEPT)
    ch.close()


def test_garbage_frame_does_not_crash_receiver(receiver, tmp_path):
    sock = socket.create_connection(("127.0.0.1", receiver.port))
    sock.sendall(HEADER.pack(5) + b"nope!")
    sock.close()
    src = tmp_path / "after.txt"
    src.write_text("still works")
    Sender("127.0.0.1", receiver.port).send([Item.file(src)])
    assert open(os.path.join(receiver.save_dir, "after.txt")).read() == "still works"


def test_zip_slip_is_blocked(tmp_path):
    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("../outside.txt", "x")
    with pytest.raises(ValueError):
        _extract_zip(str(z), str(tmp_path / "dest"))
    assert not (tmp_path / "outside.txt").exists()


def test_corrupted_file_is_sent_again(receiver, tmp_path, monkeypatch):
    """Simulate one corrupted arrival: the receiver reports it, the sender re-sends, the copy is correct."""
    real = Channel.recv_into_file
    calls = {"n": 0}

    def flaky(self, f, size, on_chunk=None):
        digest = real(self, f, size, on_chunk)
        calls["n"] += 1
        return "0" * 64 if calls["n"] == 1 else digest

    monkeypatch.setattr(Channel, "recv_into_file", flaky)
    src = tmp_path / "flaky.bin"
    src.write_bytes(os.urandom(1_000_000))
    events = []
    Sender("127.0.0.1", receiver.port, on_event=lambda k, d: events.append((k, d))).send([Item.file(src)])
    assert calls["n"] == 2
    assert sha(os.path.join(receiver.save_dir, "flaky.bin")) == sha(src)
    assert any("sending again" in d.get("text", "") for k, d in events if k == "log")
