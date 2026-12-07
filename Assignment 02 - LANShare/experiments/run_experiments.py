"""
LANShare experiments (the "Suggested Experiments" in the assignment brief).

    E1  speed for different file sizes (1 MB ... large)
    E2  multi-file transfers: same total size as 1, 10, 100, 1000 files
    E3  a large nested folder (sub-folders, empty folder, mixed sizes), checked for correct size and path
    E4  folder compression on/off for compressible (text) and incompressible (media-like) data
    E5  which address was used, i.e. whether it ran without IP configuration (169.254.x.x)

Over the real cable (receiver = LANShare open on the other PC):

    python experiments/run_experiments.py --to 169.254.x.x

On one PC (a local receiver on 127.0.0.1; measures software overhead, not the cable):

    python experiments/run_experiments.py

Results are written to experiments/results/<label>_<date>.md and .csv.
"""

import argparse
import csv
import hashlib
import os
import random
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from lanshare import netinfo                                        # noqa: E402
from lanshare.receiver import Receiver                              # noqa: E402
from lanshare.sender import Item, Sender                            # noqa: E402
from lanshare.utils import human_size, pc_name                      # noqa: E402

MB = 1024 * 1024


# ---------------------------------------------------------------- data
def write_random(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        left = size
        while left:
            n = min(left, 4 * MB)
            f.write(os.urandom(n))
            left -= n


def write_text(path, size, rng):
    words = ("lan cable socket thread packet python transfer folder receiver sender speed "
             "parallel distributed computing ethernet byte stream checksum").split()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        written = 0
        while written < size:
            line = "%d,%s,%s,%.3f\n" % (written, rng.choice(words), " ".join(rng.choices(words, k=8)), rng.random())
            f.write(line)
            written += len(line)


def many_files(root, count, size):
    for i in range(count):
        write_random(os.path.join(root, "f%05d.bin" % i), size)
    return root


def nested_folder(root, total, rng):
    """Mixed sizes over 3 levels of sub-folders plus an empty folder."""
    os.makedirs(os.path.join(root, "empty folder"), exist_ok=True)
    sizes = [0, 1, 1000, 50_000, 500_000, 2 * MB, 8 * MB]
    used, i = 0, 0
    while used < total:
        size = min(rng.choice(sizes), total - used) if i else 0
        sub = os.path.join(root, "level1_%d" % (i % 4), "level2_%d" % (i % 3), "level3" if i % 2 else "")
        write_random(os.path.join(sub, "file_%04d.dat" % i), size)
        used += size
        i += 1
    return root


def tree_digest(root):
    out = {}
    for base, dirs, files in os.walk(root):
        for d in dirs:
            out[os.path.relpath(os.path.join(base, d), root)] = ("DIR", 0)
        for name in files:
            p = os.path.join(base, name)
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for block in iter(lambda: f.read(MB), b""):
                    h.update(block)
            out[os.path.relpath(p, root)] = (h.hexdigest(), os.path.getsize(p))
    return out


def count_files(path):
    if os.path.isfile(path):
        return 1, os.path.getsize(path)
    n = s = 0
    for base, _, files in os.walk(path):
        for f in files:
            n += 1
            s += os.path.getsize(os.path.join(base, f))
    return n, s


# ---------------------------------------------------------------- runner
class Runner:
    def __init__(self, host, port, local_inbox):
        self.host, self.port = host, port
        self.local_inbox = local_inbox
        self.rows = []

    def run(self, exp, label, path, compress=False):
        files, size = count_files(path)
        item = Item.from_path(path)
        before = set(os.listdir(self.local_inbox)) if self.local_inbox else None
        t0 = time.perf_counter()
        res = Sender(self.host, self.port).send([item], compress=compress)
        secs = time.perf_counter() - t0
        verified = "receiver SHA-256 OK (%d files)" % res["files"]
        if self.local_inbox:          # same machine: also compare every path, size and hash
            new = sorted(set(os.listdir(self.local_inbox)) - before)
            out = os.path.join(self.local_inbox, new[0])
            if os.path.isdir(path):
                ok = tree_digest(out) == tree_digest(path)
            else:
                ok = tree_digest(os.path.dirname(out)).get(new[0]) == tree_digest(os.path.dirname(path)).get(
                    os.path.basename(path))
            verified = "paths+sizes+hashes identical" if ok else "MISMATCH"
            if not ok:
                print("!! verification failed for", label)
            shutil.rmtree(out, ignore_errors=True) if os.path.isdir(out) else os.remove(out)
        row = {
            "experiment": exp, "case": label, "files": files, "size_bytes": size, "size": human_size(size),
            "compressed": "yes" if compress else "no", "sent_bytes": res["bytes"],
            "seconds": round(secs, 3), "MB_per_s": round(size / MB / secs, 1) if secs else 0,
            "files_per_s": round(files / secs, 1) if secs else 0, "verified": verified,
        }
        self.rows.append(row)
        print("%-4s %-34s %6d files %10s  %8.3f s  %8.1f MB/s  %s" % (
            exp, label, files, row["size"], secs, row["MB_per_s"], verified))
        return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--to", help="receiver IP (LANShare running on the other PC). Omit for a local test.")
    ap.add_argument("--port", type=int, default=50500)
    ap.add_argument("--large-mb", type=int, default=500, help="size of the largest single file / folder")
    ap.add_argument("--quick", action="store_true", help="smaller data set (fast check)")
    ap.add_argument("--data", help="where to create the test data (default: temp folder, deleted after)")
    args = ap.parse_args()
    if args.quick:
        args.large_mb = min(args.large_mb, 100)

    rng = random.Random(334)
    data = args.data or tempfile.mkdtemp(prefix="lanshare-exp-")
    receiver = None
    inbox = None
    if args.to:
        host, port, label = args.to, args.port, "cable"
    else:
        inbox = tempfile.mkdtemp(prefix="lanshare-inbox-")
        receiver = Receiver(inbox, port=0, discoverable=False, keep_history=False).start()
        host, port, label = "127.0.0.1", receiver.port, "loopback"

    print("LANShare experiments  -  sender %s -> %s:%d (%s)" % (pc_name(), host, port, label))
    print("creating test data in", data)
    r = Runner(host, port, inbox)
    big = args.large_mb * MB
    try:
        # E1: single files of different sizes
        for mb in sorted({1, 10, 100, args.large_mb}):
            p = os.path.join(data, "single", "file_%dMB.bin" % mb)
            write_random(p, mb * MB)
            r.run("E1", "single file %d MB" % mb, p)

        # E2: same total, different file counts
        total = (20 if args.quick else 100) * MB
        for count in (1, 10, 100, 1000):
            p = many_files(os.path.join(data, "multi_%d" % count), count, total // count)
            r.run("E2", "%d files x %s" % (count, human_size(total // count)), p)

        # E3: large nested folder
        p = nested_folder(os.path.join(data, "Large Folder"), big // 2, rng)
        r.run("E3", "nested folder (3 levels + empty)", p)

        # E4: compression on/off
        tf = os.path.join(data, "text_folder")
        for i in range(20):
            write_text(os.path.join(tf, "log_%02d.csv" % i), (2 if args.quick else 5) * MB, rng)
        mf = many_files(os.path.join(data, "media_folder"), 20, (2 if args.quick else 5) * MB)
        for folder, name in ((tf, "text/CSV folder"), (mf, "media-like folder")):
            r.run("E4", name + ", no compression", folder)
            r.run("E4", name + ", zip compression", folder, compress=True)
    finally:
        if receiver:
            receiver.stop()
            shutil.rmtree(inbox, ignore_errors=True)
        if not args.data:
            shutil.rmtree(data, ignore_errors=True)

    # E5: addressing
    ifaces = netinfo.interfaces()
    used = [d for d in ifaces if args.to and d.get("broadcast") and _same_net(d, args.to)]
    e5 = ("receiver %s is %s" % (args.to, "a 169.254.x.x automatic address: no IP configuration was needed"
                                   if args.to.startswith("169.254.") else "a configured address")) if args.to \
        else "local run on 127.0.0.1 (no cable involved)"

    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M")
    base = os.path.join(HERE, "results", "%s_%s" % (label, stamp))
    with open(base + ".csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(r.rows[0].keys()))
        w.writeheader()
        w.writerows(r.rows)
    with open(base + ".md", "w") as f:
        f.write("# LANShare experiment results (%s)\n\n" % label)
        f.write("| | |\n|---|---|\n")
        f.write("| Date | %s |\n| Sender | %s |\n| Receiver | %s:%d |\n" % (time.strftime("%Y-%m-%d %H:%M"),
                                                                           pc_name(), host, port))
        f.write("| Sender interfaces | %s |\n" % "; ".join(netinfo.describe(d) for d in ifaces))
        if used:
            f.write("| Interface used | %s |\n" % netinfo.describe(used[0]))
        f.write("| E5 addressing | %s |\n\n" % e5)
        f.write("| Exp | Case | Files | Size | Zip | Bytes on wire | Time (s) | MB/s | Files/s | Verified |\n")
        f.write("|---|---|---:|---:|:-:|---:|---:|---:|---:|---|\n")
        for x in r.rows:
            f.write("| %s | %s | %d | %s | %s | %s | %.3f | %.1f | %.1f | %s |\n" % (
                x["experiment"], x["case"], x["files"], x["size"], x["compressed"], human_size(x["sent_bytes"]),
                x["seconds"], x["MB_per_s"], x["files_per_s"], x["verified"]))
    print("\nE5:", e5)
    print("results:", base + ".md")


def _same_net(d, ip):
    import ipaddress
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network("%s/%s" % (d["ip"], d["netmask"]), strict=False)
    except ValueError:
        return False


if __name__ == "__main__":
    main()
