"""Small helpers shared by the sender, receiver, GUI and CLI."""

import collections
import os
import platform
import re
import time

_BAD_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')


def human_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%.1f TB" % n


def human_speed(bytes_per_s):
    return human_size(bytes_per_s) + "/s"


def human_time(seconds):
    if seconds is None:
        return "--"
    if seconds < 10:
        return "%.1fs" % max(seconds, 0)
    seconds = int(round(seconds))
    if seconds < 60:
        return "%ds" % seconds
    m, s = divmod(seconds, 60)
    if m < 60:
        return "%dm %02ds" % (m, s)
    h, m = divmod(m, 60)
    return "%dh %02dm" % (h, m)


def pc_name():
    return platform.node() or "this-pc"


def os_name():
    return "%s %s" % (platform.system(), platform.release())


def safe_parts(rel_path):
    """
    Turn a relative path that came over the network into safe path parts.

    Rejects absolute paths, drive letters and '..' so a sender can never
    write outside the receiver's save folder (path traversal). Characters
    Windows does not allow in names are replaced with '_'.
    """
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError("empty path")
    p = rel_path.replace("\\", "/")
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise ValueError("absolute path not allowed: %r" % rel_path)
    parts = []
    for part in p.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise ValueError("'..' not allowed in path: %r" % rel_path)
        part = _BAD_CHARS.sub("_", part).rstrip(" .")
        if not part:
            part = "_"
        parts.append(part)
    if not parts:
        raise ValueError("empty path")
    return parts


def unique_path(path):
    """'a.txt' -> 'a (2).txt' if it already exists (same for folders)."""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    if os.path.isdir(path):
        stem, ext = path, ""
    i = 2
    while os.path.exists("%s (%d)%s" % (stem, i, ext)):
        i += 1
    return "%s (%d)%s" % (stem, i, ext)


class SpeedMeter:
    """
    Real-time transfer speed.

    `current` is the speed over the last `window` seconds (what the user sees
    moving), `average` is total bytes / total time.
    """

    def __init__(self, total=0, window=1.0):
        self.total = total
        self.window = window
        self.done = 0
        self.started = time.perf_counter()
        self._samples = collections.deque([(self.started, 0)])

    def add(self, n):
        self.done += n
        now = time.perf_counter()
        self._samples.append((now, self.done))
        while len(self._samples) > 2 and now - self._samples[0][0] > self.window:
            self._samples.popleft()

    @property
    def elapsed(self):
        return time.perf_counter() - self.started

    @property
    def current(self):
        if len(self._samples) < 2:
            return 0.0
        (t0, b0), (t1, b1) = self._samples[0], self._samples[-1]
        return (b1 - b0) / (t1 - t0) if t1 > t0 else 0.0

    @property
    def average(self):
        e = self.elapsed
        return self.done / e if e > 0 else 0.0

    @property
    def eta(self):
        speed = self.current or self.average
        if not speed or not self.total:
            return None
        return max(self.total - self.done, 0) / speed

    def snapshot(self):
        return {
            "done": self.done,
            "total": self.total,
            "percent": round(self.done * 100.0 / self.total, 2) if self.total else 100.0,
            "speed": self.current,
            "avg_speed": self.average,
            "eta": self.eta,
            "elapsed": self.elapsed,
        }
