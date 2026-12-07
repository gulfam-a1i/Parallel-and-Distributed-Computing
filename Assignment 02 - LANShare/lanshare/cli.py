"""
Command-line version of LANShare, for testing without the GUI and for scripts.

    python -m lanshare.cli receive [--dir FOLDER]
    python -m lanshare.cli discover
    python -m lanshare.cli send --to 169.254.20.5 file.mp4 "My Folder" --text "hello"
    python -m lanshare.cli send --auto  file.mp4          (send to the first PC found)
    python -m lanshare.cli ifaces
    python -m lanshare.cli history
"""

import argparse
import os
import sys
import threading
import time

from lanshare import discovery, history, netinfo
from lanshare.protocol import DISCOVERY_PORT, TRANSFER_PORT
from lanshare.receiver import Receiver, default_save_dir
from lanshare.sender import Item, Sender, TransferCancelled
from lanshare.utils import human_size, human_speed, human_time

_print_lock = threading.Lock()


def _bar(label, pct, extra):
    width = 28
    filled = int(width * min(pct, 100) / 100)
    with _print_lock:
        sys.stdout.write("\r\033[K%s [%s%s] %5.1f%%  %s" % (label, "#" * filled, "." * (width - filled), pct, extra))
        sys.stdout.flush()


def _line(text):
    with _print_lock:
        sys.stdout.write("\r\033[K" + text + "\n")
        sys.stdout.flush()


def print_event(kind, data):
    if kind in ("log", "status"):
        _line(data["text"])
    elif kind == "file" and data.get("count"):
        _line("-> [%d/%d] %s (%s)" % (data["index"], data["count"], data["path"], human_size(data["size"])))
    elif kind == "file":
        _line("<- %s (%s)" % (data["path"], human_size(data["size"])))
    elif kind == "progress":
        _bar("transfer", data["percent"], "%s/%s  %s  ETA %s" % (
            human_size(data["done"]), human_size(data["total"]), human_speed(data["speed"]), human_time(data["eta"])))
    elif kind == "text":
        _line("message from %s:\n%s" % (data["peer"], data["text"]))


def cmd_receive(args):
    r = Receiver(args.dir, port=args.port, name=args.name, on_event=print_event,
                 discovery_port=args.discovery_port).start()
    for d in netinfo.interfaces():
        _line("  reachable at " + netinfo.describe(d))
    _line("Waiting for files. Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        r.stop()
    return 0


def cmd_discover(args):
    peers = discovery.discover(timeout=args.timeout, port=args.discovery_port)
    if not peers:
        print("No LANShare receivers found. Is receive mode on at the other PC, and the cable plugged in?")
        return 1
    for p in peers:
        print("%-20s %-16s port %-5d %6.2f ms  %s%s" % (p["name"], p["ip"], p["port"], p["rtt_ms"], p["os"],
              ("  (also " + ", ".join(p["other_ips"]) + ")") if p.get("other_ips") else ""))
    return 0


def cmd_send(args):
    host, port = args.to, args.port
    if not host:
        peers = discovery.discover(port=args.discovery_port)
        if not peers:
            print("No receiver found on the network. Use --to <IP>.")
            return 1
        host, port = peers[0]["ip"], peers[0]["port"]
        print("found %s at %s" % (peers[0]["name"], host))
    items = [Item.from_path(p) for p in args.paths] + [Item.text(t) for t in args.text]
    cancel = threading.Event()
    sender = Sender(host, port, on_event=print_event, cancel_event=cancel)
    try:
        res = sender.send(items, compress=args.compress)
    except KeyboardInterrupt:
        cancel.set()
        print("\ncancelled")
        return 130
    except TransferCancelled:
        return 130
    except Exception as e:
        _line("FAILED: %s" % e)
        history.record("sent", "failed", peer=host, peer_ip=host, items=[i.name for i in items], error=str(e))
        return 1
    history.record("sent", "ok", peer=res["peer"], peer_ip=res["peer_ip"], items=res["items"], files=res["files"],
                   bytes=res["bytes"], seconds=res["seconds"], avg_speed=res["avg_speed"])
    _line("sent %d file(s), %s in %.2f s, average %s" % (res["files"], human_size(res["bytes"]), res["seconds"],
                                                         human_speed(res["avg_speed"])))
    return 0


def cmd_ifaces(args):
    for d in netinfo.interfaces():
        print(netinfo.describe(d))
    return 0


def cmd_history(args):
    for h in history.load(args.limit):
        print("%s  %-8s %-6s %-18s %4s files %10s  %s" % (h["time"], h["direction"], h["status"], h.get("peer", ""),
              h.get("files", 0), human_size(h.get("bytes", 0)), h.get("items", "")))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m lanshare.cli", description="LANShare command line")
    p.add_argument("--port", type=int, default=TRANSFER_PORT, help="TCP transfer port")
    p.add_argument("--discovery-port", type=int, default=DISCOVERY_PORT, help="UDP discovery port")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("receive", help="receiver mode: wait for files and save them")
    r.add_argument("--dir", default=default_save_dir(), help="save folder")
    r.add_argument("--name", help="name shown to senders (default: computer name)")
    r.set_defaults(func=cmd_receive)

    d = sub.add_parser("discover", help="list LANShare PCs on the network")
    d.add_argument("--timeout", type=float, default=1.5)
    d.set_defaults(func=cmd_discover)

    s = sub.add_parser("send", help="sender mode: send files, folders or text")
    s.add_argument("paths", nargs="*", help="files and folders")
    s.add_argument("--to", help="receiver IP (default: first PC found by auto-discovery)")
    s.add_argument("--text", action="append", default=[], help="send a text message (repeatable)")
    s.add_argument("--compress", action="store_true", help="zip folders before sending")
    s.set_defaults(func=cmd_send)

    sub.add_parser("ifaces", help="show this PC's network addresses").set_defaults(func=cmd_ifaces)
    h = sub.add_parser("history", help="show the transfer history")
    h.add_argument("--limit", type=int, default=30)
    h.set_defaults(func=cmd_history)

    args = p.parse_args(argv)
    if os.name == "nt":
        os.system("")             # turn on ANSI colours/cursor codes in the Windows console
    if args.cmd == "send" and not args.paths and not args.text:
        p.error("give at least one file/folder or --text")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
