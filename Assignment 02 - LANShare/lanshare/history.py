"""
Transfer history log (bonus feature).

One JSON object per line in ~/.lanshare/history.jsonl (set LANSHARE_HOME to
move it). JSON Lines can be appended to safely by several threads and is
still readable if the app is killed in the middle of a write.
"""

import csv
import json
import os
import threading
import time

_lock = threading.Lock()

FIELDS = ["time", "direction", "peer", "peer_ip", "items", "files", "bytes", "seconds",
          "avg_speed", "status", "saved_to", "error"]


def home():
    path = os.environ.get("LANSHARE_HOME") or os.path.join(os.path.expanduser("~"), ".lanshare")
    os.makedirs(path, exist_ok=True)
    return path


def path():
    return os.path.join(home(), "history.jsonl")


def record(direction, status, **fields):
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "direction": direction, "status": status}
    entry.update(fields)
    if isinstance(entry.get("items"), (list, tuple)):
        entry["items"] = ", ".join(map(str, entry["items"]))
    if isinstance(entry.get("avg_speed"), float):
        entry["avg_speed"] = round(entry["avg_speed"], 1)
    line = json.dumps(entry, ensure_ascii=False)
    with _lock, open(path(), "a", encoding="utf-8") as f:
        f.write(line + "\n")
    return entry


def load(limit=500):
    if not os.path.exists(path()):
        return []
    rows = []
    with _lock, open(path(), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue                 # half-written line: skip it
    return rows[-limit:][::-1]           # newest first


def clear():
    with _lock:
        try:
            os.remove(path())
        except FileNotFoundError:
            pass


def export_csv(dest):
    rows = load(limit=10 ** 9)
    with open(dest, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return len(rows)
