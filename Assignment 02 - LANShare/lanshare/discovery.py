"""
Auto-discovery of other LANShare PCs (UDP, port 50501).

Every PC that is in receive mode runs a DiscoveryResponder. A sender looking
for PCs broadcasts one small DISCOVER datagram out of every network
interface; each receiver answers straight back with HERE {name, port, ...}.
No server, router or IP list is needed: broadcast reaches every machine on
the same cable or switch.

    sender  --- UDP broadcast  DISCOVER --->  255.255.255.255:50501 (all PCs)
    sender  <-- UDP unicast    HERE {name, port} ---  each receiver
"""

import json
import select
import socket
import threading
import time
import uuid

from lanshare import netinfo
from lanshare.protocol import APP_ID, DISCOVERY_PORT, PROTOCOL_VERSION, TRANSFER_PORT
from lanshare.utils import os_name, pc_name

INSTANCE_ID = uuid.uuid4().hex[:12]       # tells our own replies apart from other PCs'


def _packet(mtype, **fields):
    fields.update(app=APP_ID, type=mtype, v=PROTOCOL_VERSION)
    return json.dumps(fields).encode("utf-8")


def _parse(data):
    try:
        msg = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(msg, dict) or msg.get("app") != APP_ID:
        return None
    return msg


class DiscoveryResponder:
    """Answers DISCOVER broadcasts so senders can list this PC."""

    def __init__(self, transfer_port=TRANSFER_PORT, name=None, port=DISCOVERY_PORT, bind="0.0.0.0"):
        self.transfer_port = transfer_port
        self.name = name or pc_name()
        self.port = port
        self.bind = bind
        self._sock = None
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self.bind, self.port))
        self.port = s.getsockname()[1]
        s.settimeout(0.5)
        self._sock = s
        self._thread = threading.Thread(target=self._run, name="discovery-responder", daemon=True)
        self._thread.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            try:
                data, addr = self._sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                continue
            msg = _parse(data)
            if not msg or msg.get("type") != "DISCOVER":
                continue
            reply = _packet("HERE", name=self.name, port=self.transfer_port, os=os_name(),
                            id=INSTANCE_ID, nonce=msg.get("nonce"))
            try:
                self._sock.sendto(reply, addr)
            except OSError:
                pass

    def stop(self):
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._thread:
            self._thread.join(timeout=2)


def discover(timeout=1.2, port=DISCOVERY_PORT, extra_targets=(), include_self=False):
    """
    Broadcast DISCOVER on every interface and collect the replies.

    Returns a list of {name, ip, port, os, id, rtt_ms, via}, nearest first.
    `extra_targets` lets you also probe specific IPs (used by tests and when
    broadcast is blocked).
    """
    nonce = uuid.uuid4().hex[:8]
    packet = _packet("DISCOVER", nonce=nonce, name=pc_name())
    socks = []

    def make(bind_ip):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.bind((bind_ip, 0))
        s.setblocking(False)
        socks.append(s)
        return s

    sent_at = time.perf_counter()
    # One socket per interface: on Windows a broadcast from an unbound socket
    # only leaves through the "main" adapter, which may be Wi-Fi, not the cable.
    for itf in netinfo.interfaces():
        try:
            s = make(itf["ip"])
        except OSError:
            continue
        for target in {"255.255.255.255", itf.get("broadcast") or "255.255.255.255"}:
            try:
                s.sendto(packet, (target, port))
            except OSError:
                pass
    try:
        s = make("0.0.0.0")
        for target in ["255.255.255.255"] + list(extra_targets):
            try:
                s.sendto(packet, (target, port))
            except OSError:
                pass
    except OSError:
        pass

    peers = {}
    deadline = sent_at + timeout
    while socks:
        left = deadline - time.perf_counter()
        if left <= 0:
            break
        try:
            ready, _, _ = select.select(socks, [], [], left)
        except (OSError, ValueError):
            break
        for s in ready:
            try:
                data, addr = s.recvfrom(2048)
            except OSError:
                continue
            msg = _parse(data)
            if not msg or msg.get("type") != "HERE" or msg.get("nonce") != nonce:
                continue
            if msg.get("id") == INSTANCE_ID and not include_self:
                continue
            key = (msg.get("id"), addr[0])
            if key in peers:
                continue
            peers[key] = {
                "name": str(msg.get("name", "?"))[:64],
                "ip": addr[0],
                "port": int(msg.get("port") or TRANSFER_PORT),
                "os": str(msg.get("os", ""))[:64],
                "id": msg.get("id"),
                "rtt_ms": round((time.perf_counter() - sent_at) * 1000, 2),
                "via": s.getsockname()[0],
            }
    for s in socks:
        s.close()

    # The same PC can answer on two interfaces (cable + Wi-Fi). Prefer the
    # cable: link-local or the fastest reply.
    best = {}
    for p in peers.values():
        cur = best.get(p["id"])
        rank = (not p["ip"].startswith("169.254."), p["rtt_ms"])
        if cur is None or rank < (not cur["ip"].startswith("169.254."), cur["rtt_ms"]):
            p["other_ips"] = sorted({q["ip"] for q in peers.values() if q["id"] == p["id"]} - {p["ip"]})
            best[p["id"]] = p
    return sorted(best.values(), key=lambda p: p["rtt_ms"])
