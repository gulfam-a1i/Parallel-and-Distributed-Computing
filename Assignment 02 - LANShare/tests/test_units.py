"""Unit tests: path safety, speed meter, framing, discovery."""

import socket
import time

import pytest

from lanshare import discovery, netinfo
from lanshare.protocol import Channel, Msg, ProtocolError
from lanshare.utils import SpeedMeter, human_size, safe_parts


@pytest.mark.parametrize("bad", ["../x", "a/../../x", "/etc/passwd", "C:\\Windows\\x", "c:/x", "", "  ", "./.."])
def test_safe_parts_rejects(bad):
    with pytest.raises(ValueError):
        safe_parts(bad)


def test_safe_parts_cleans():
    assert safe_parts("Photos\\2024/a.jpg") == ["Photos", "2024", "a.jpg"]
    assert safe_parts("./a//b/") == ["a", "b"]
    assert safe_parts('we?ird:name*.txt') == ["we_ird_name_.txt"]


def test_human_size():
    assert human_size(0) == "0 B"
    assert human_size(1536) == "1.5 KB"
    assert human_size(5 * 1024 ** 3) == "5.0 GB"


def test_speed_meter():
    m = SpeedMeter(total=1000)
    m.add(500)
    time.sleep(0.05)
    m.add(500)
    s = m.snapshot()
    assert s["percent"] == 100.0 and s["done"] == 1000
    assert s["avg_speed"] > 0


def test_framing_roundtrip():
    a, b = socket.socketpair()
    ca, cb = Channel(a), Channel(b)
    ca.send(Msg.TEXT, text="ñ" * 1000)
    ca.send(Msg.DONE)
    assert cb.recv()["text"] == "ñ" * 1000
    assert cb.recv()["type"] == Msg.DONE
    ca.close()
    cb.close()


def test_framing_rejects_huge_length():
    a, b = socket.socketpair()
    a.sendall(b"\xff\xff\xff\xff")
    with pytest.raises(ProtocolError):
        Channel(b).recv()
    a.close()
    b.close()


def test_discovery_request_response():
    resp = discovery.DiscoveryResponder(transfer_port=12345, name="TEST-PC", port=0, bind="127.0.0.1").start()
    try:
        peers = discovery.discover(timeout=1.0, port=resp.port, extra_targets=["127.0.0.1"], include_self=True)
    finally:
        resp.stop()
    mine = [p for p in peers if p["name"] == "TEST-PC"]
    assert mine and mine[0]["port"] == 12345 and mine[0]["ip"] == "127.0.0.1"


def test_interfaces_listed():
    for d in netinfo.interfaces(include_loopback=True):
        assert d["ip"].count(".") == 3
        assert d["kind"] in ("loopback", "link-local", "private", "public")
