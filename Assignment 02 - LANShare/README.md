# Assignment 02: LANShare, LAN-Based File Transfer Software

| | |
|---|---|
| **Name** | Gulfam Ali |
| **Registration No.** | FA23-BSE-030 |
| **Course** | CSC-334 Parallel and Distributed Computing |
| **Assignment** | 02: File, Folder & Data Transfer over a LAN (Ethernet) cable |

LANShare is a small Python desktop app that sends **files, whole folders and text/data** from one PC
to another over a **direct Ethernet cable**. No USB drive, router, internet or manual IP setup is needed.
Each PC runs the same app: it is always ready to **receive**, and the **Send** tab lists the other
PCs it finds on the cable automatically.

![Sending a file, a folder and a text message](docs/screenshots/01_send_in_progress.png)

> The screenshots were captured on one test machine. The second LANShare instance ("TEST-RECEIVER")
> ran on the same machine, so the speeds shown (hundreds of MB/s) are loopback speeds, not cable
> speeds. See [Experiments](#8-experiments-and-results) for how to measure the real cable.

---

## Contents

1. [Problem statement](#1-problem-statement)
2. [Task checklist: where each task is done](#2-task-checklist-where-each-task-is-done)
3. [Bonus features](#3-bonus-features)
4. [How it works](#4-how-it-works)
5. [Project structure](#5-project-structure)
6. [Install and run](#6-install-and-run)
7. [Using LANShare over a cable (step-by-step workflow)](#7-using-lanshare-over-a-cable-step-by-step-workflow)
8. [Experiments and results](#8-experiments-and-results)
9. [Error handling](#9-error-handling)
10. [Testing](#10-testing)
11. [Building the .exe (PyInstaller)](#11-building-the-exe-pyinstaller)
12. [Evaluation criteria](#12-evaluation-criteria)
13. [Screenshots](#13-screenshots)
14. [Troubleshooting](#14-troubleshooting)
15. [Further documents](#15-further-documents)

---

## 1. Problem statement

> Develop a Python-based lightweight application to transfer files, folders and data directly over a
> LAN (Ethernet) wire between two PCs without using USB drives. The software must detect connected
> PCs and send files fast without requiring internet access, featuring sender and receiver modes.

**Tech stack used:** Python 3.9+, **PySide6** (Qt GUI), **socket** programming (TCP + UDP),
**os / shutil / zipfile / hashlib**, **threading**, **PyInstaller** (to build the `.exe`).
`psutil` is optional and only adds adapter names and link speed.

---

## 2. Task checklist: where each task is done

| # | Task (from the brief) | Done | Where / how |
|---|---|:-:|---|
| 1 | Develop desktop application | ✅ | `lanshare/gui/`: PySide6 app with Send, Receive, History and Network tabs. Start with `python LANShare.py`. |
| 2 | Build Sender interface | ✅ | `gui/send_tab.py`: (1) choose PC, (2) choose files/folders/text, (3) Send with live progress. |
| 3 | Build Receiver interface | ✅ | `gui/receive_tab.py`: receiving status, this PC's addresses, save folder, incoming transfers table, received messages. |
| 4 | Implement LAN cable connection | ✅ | TCP over the Ethernet link (`protocol.py`, `sender.py`, `receiver.py`). The Network tab shows which adapter is the cable and the IP it has. |
| 5 | Enable File/Folder selection | ✅ | "Files", "Folder" and "Text / data" buttons, plus drag and drop from Explorer. Folders are sent with every sub-folder, including empty ones. |
| 6 | Implement Direct Data Transfer | ✅ | Peer to peer, PC → PC, no server in the middle. Raw bytes in 1 MiB chunks, SHA-256 verified. |
| 7 | Show Real-Time Transfer Speed | ✅ | Speed now (sliding 1 s window), average speed, transferred / total, time left, and a live speed graph, on both sender and receiver (`utils.SpeedMeter`, `widgets.SpeedGraph`). |
| 8 | Test without USB / Internet | ✅ | Only the cable is used; Wi-Fi can be off. Works with automatic **169.254.x.x** addresses, so no IP configuration is needed. See [§7](#7-using-lanshare-over-a-cable-step-by-step-workflow) and [docs/TESTING.md](docs/TESTING.md). |

---

## 3. Bonus features

| Bonus idea | Done | Details |
|---|:-:|---|
| Bulk folder compress & send | ✅ | Tick **"Compress folders (zip) before sending"**. The folder is zipped, sent as one stream, verified, and unzipped on the receiver (the receiver blocks "zip-slip" paths). |
| Transfer history log | ✅ | Every send and receive is logged to `~/.lanshare/history.jsonl`. The **History** tab shows it and can export it as CSV. |
| Auto-discover connected PCs | ✅ | UDP broadcast on port 50501, re-scanned every 3 s. Receivers answer with their name, OS and port, and the sender lists them with their response time. |

Extra things added on top of the brief:
- **Integrity:** every file is SHA-256 checked. A corrupted file is automatically sent again (up to 2 retries).
- **Never overwrites:** an existing name becomes `name (2)`.
- **Several senders at once:** the receiver runs one thread per connection.
- **Disk-space check:** a transfer that would not fit is refused before any data is sent.
- **Command-line version:** `python -m lanshare.cli` for scripts and testing.

---

## 4. How it works

```
        PC A (sender)                                         PC B (receiver)
 ┌──────────────────────────┐        Ethernet cable       ┌───────────────────────────┐
 │ Send tab                 │                             │ Receiver (always on)      │
 │  1 discover ─────────────┼── UDP broadcast :50501 ────▶│  DiscoveryResponder       │
 │            ◀─────────────┼── HERE {name, port} ────────┤                           │
 │  2 connect ──────────────┼── TCP :50500 ──────────────▶│  accept → thread per PC   │
 │  3 HELLO {files, bytes} ─┼────────────────────────────▶│  disk-space check         │
 │                     ◀────┼── ACCEPT ───────────────────┤                           │
 │  4 DIR / FILE + bytes ───┼────────────────────────────▶│  write .part, hash        │
 │    FILE_END {sha256} ────┼────────────────────────────▶│  match? rename : report   │
 │    TEXT {text} ──────────┼────────────────────────────▶│  show + save to Messages/ │
 │  5 DONE ─────────────────┼────────────────────────────▶│                           │
 │                     ◀────┼── SUMMARY {failed:[...]} ───┤                           │
 │    (re-send failed) BYE ─┼────────────────────────────▶│  history log              │
 └──────────────────────────┘                             └───────────────────────────┘
```

**Why it needs no IP configuration.** When two PCs are joined only by a cable, there is no DHCP
server. After about 10–60 seconds Windows gives each side an automatic **169.254.x.x/16** address
(APIPA, link-local). Both PCs end up in the same subnet, so they can talk. LANShare does not need to
know the address in advance, because it finds the other PC with a broadcast. The sender sends the
broadcast out of **every adapter separately**, because Windows otherwise sends it only through the
"main" adapter, which is often Wi-Fi.

**Why the messages are "framed".** TCP is a byte stream with no message boundaries. Every control
message is therefore `[4-byte length][JSON]`. File contents are not put in JSON: after a
`FILE {path, size}` header the raw bytes follow, so the receiver knows exactly how many bytes belong
to the file. The full specification is in [docs/PROTOCOL.md](docs/PROTOCOL.md).

**Why it is fast.**
- Data goes in 1 MiB chunks with 4 MiB socket buffers.
- Hashing is done on the fly (the file is read once).
- There is no wait per file: the sender streams everything and the receiver reports problems once, at the end.

**Parallel / distributed concepts used:**
- peer-to-peer architecture
- client–server sockets (TCP for reliable data, UDP broadcast for discovery)
- a thread per connection on the receiver
- background worker threads so the GUI never freezes (Qt signals carry events back to the GUI thread)
- a lock on the socket for thread-safe sending
- end-to-end integrity checks and retries (fault tolerance)

---

## 5. Project structure

```
Assignment 02 - LANShare/
├── LANShare.py                 start the desktop app (also the PyInstaller entry point)
├── requirements.txt
├── lanshare/                   the application package
│   ├── protocol.py             framing, message types, socket helpers (shared by both sides)
│   ├── sender.py               sender mode: plan files/folders/text, zip, stream, re-send
│   ├── receiver.py             receiver mode: TCP server, thread per sender, safe saving
│   ├── discovery.py            auto-discover PCs (UDP broadcast request/response)
│   ├── netinfo.py              adapters, IPs, link-local detection, link speed
│   ├── history.py              transfer history log (JSON Lines, CSV export)
│   ├── utils.py                speed meter, path safety, size/time formatting
│   ├── cli.py                  command-line version (receive / send / discover / ifaces / history)
│   └── gui/
│       ├── app.py              main window, header, tabs
│       ├── send_tab.py         Sender interface
│       ├── receive_tab.py      Receiver interface
│       ├── history_tab.py      History log
│       ├── network_tab.py      Cable / adapter status and setup guide
│       ├── widgets.py          stat tiles, live speed graph, drag-and-drop table, log box
│       └── style.py            colours and Qt style sheet
├── tests/                      31 automated tests (pytest)
├── experiments/
│   ├── run_experiments.py      the "Suggested Experiments" (speed, multi-file, folders, compression)
│   └── results/                generated result tables (.md + .csv)
├── scripts/
│   ├── START_LANSHARE.bat      double-click launcher (installs PySide6 the first time)
│   ├── setup_firewall.bat      opens TCP 50500 / UDP 50501 in Windows Firewall (run once per PC)
│   ├── build_exe.bat / .sh     builds LANShare.exe with PyInstaller
│   └── OPTIONAL_static_ip.bat  only if the automatic 169.254 address does not appear
└── docs/
    ├── PROTOCOL.md             wire protocol specification
    ├── TESTING.md              two-PC test procedure, offline test, results sheet to fill in
    ├── VIVA_NOTES.md           short explanation and likely viva questions
    └── screenshots/
```

---

## 6. Install and run

You need Python 3.9 or newer on both PCs (or the built `LANShare.exe`, see [§11](#11-building-the-exe-pyinstaller)).

```bash
pip install -r requirements.txt       # once, needs internet one time (or copy the .exe instead)
python LANShare.py                    # desktop app
```

On Windows you can just double-click `scripts\START_LANSHARE.bat`.

Command-line version, which runs without the GUI:

```bash
python -m lanshare.cli receive --dir "D:\Received"                # receiver mode
python -m lanshare.cli discover                                   # list LANShare PCs on the cable
python -m lanshare.cli send --to 169.254.20.5 video.mp4 "My Folder" --text "hello"
python -m lanshare.cli send video.mp4                             # no --to: first PC found
python -m lanshare.cli send --compress "My Folder"                # zip the folder first
python -m lanshare.cli ifaces                                     # this PC's addresses
python -m lanshare.cli history                                    # transfer log
```

| Port | Protocol | Use |
|---|---|---|
| 50500 | TCP | file / folder / text transfer |
| 50501 | UDP | auto-discovery |

---

## 7. Using LANShare over a cable (step-by-step workflow)

| Step | What to do |
|---|---|
| 0 (once per PC) | Copy the project (or `LANShare.exe`) to both PCs. Run `scripts\setup_firewall.bat` once as Administrator. If Windows asks "Allow access?", tick **Private and Public**. |
| 1. Connect LAN cable | Plug one Ethernet cable into both PCs. Any Cat5e/Cat6 cable works; modern network cards don't need a crossover cable. Wait until the **Network / Cable** tab shows an address on the wired adapter (169.254.x.x after up to a minute). |
| 2. Open LANShare | Open it on both PCs. Receiving starts automatically (green **RECEIVING** badge). |
| 3. Browse file, folder or data | On the sending PC, open the **Send** tab. The other PC appears in "Choose the receiver PC"; click it. Add files, folders or text with the buttons, or drag them in. |
| 4. Start direct transfer | Press **Send**. Watch the speed, progress, time left and graph. |
| 5. Receive & save automatically | The receiving PC saves everything to its save folder (default `Downloads\LANShare Received`), verified with SHA-256. Text goes to the "Text / data received" box and to `Messages\`. |

**Offline test (required by the brief):** turn Wi-Fi off on both PCs, unplug any USB storage, and repeat steps 3–5. It must still work, because the cable is the only link.

**Run without IP configuration:** leave both Ethernet adapters on "Obtain an IP address automatically" (the Windows default). The PCs get 169.254.x.x addresses by themselves. The device list then shows *"auto IP, no setup"* next to the other PC.

---

## 8. Experiments and results

`experiments/run_experiments.py` runs the suggested experiments and writes a Markdown and CSV report into `experiments/results/`:

| Exp | Brief's suggestion | What is measured |
|---|---|---|
| E1 | Test speeds on various files | single files of 1 MB, 10 MB, 100 MB and a large file (default 500 MB) |
| E2 | Check multi-file transfers | the same 100 MB as 1, 10, 100 and 1000 files (cost per file) |
| E3 | Transfer large folders | a nested folder (3 levels, mixed sizes, empty folder), checked for correct path and size |
| E4 | (bonus) compression | text/CSV folder and media-like folder, each with and without zip |
| E5 | Run without IP configuration | records whether the receiver was reached on an automatic 169.254.x.x address |

```bash
# on the receiving PC: just keep LANShare open
# on the sending PC:
python experiments/run_experiments.py --to 169.254.x.x        # the address shown in the Send tab
python experiments/run_experiments.py --to 169.254.x.x --quick
```

### Results so far (single machine, loopback)

These numbers come from [`experiments/results/loopback_2026-12-07_0612.md`](experiments/results/loopback_2026-12-07_0612.md).
They were measured on **one machine** (sender → receiver on 127.0.0.1), so they show how fast the
software is, **not the cable**. Every case was checked for an identical path, size and SHA-256.

| Exp | Case | Files | Size | Time (s) | MB/s |
|---|---|---:|---:|---:|---:|
| E1 | single file 1 MB | 1 | 1 MB | 0.004 | 284.9 |
| E1 | single file 100 MB | 1 | 100 MB | 0.123 | 811.9 |
| E1 | single file 500 MB | 1 | 500 MB | 0.612 | 816.5 |
| E2 | 1 file × 100 MB | 1 | 100 MB | 0.093 | 1070.6 |
| E2 | 100 files × 1 MB | 100 | 100 MB | 0.136 | 737.9 |
| E2 | 1000 files × 100 KB | 1000 | 100 MB | 0.415 | 241.1 |
| E3 | nested folder (3 levels + empty) | 133 | 250 MB | 0.326 | 767.3 |
| E4 | text folder, no zip / zip | 20 | 100 MB | 0.121 / 4.105 | 827.1 / 24.4 (sent only 20.4 MB) |
| E4 | media-like folder, no zip / zip | 20 | 100 MB | 0.108 / 2.461 | 926.5 / 40.6 (still 100 MB) |

**What the results show**
- At about 800 MB/s on one machine, the software is much faster than any cable. A 1 Gbit/s link
  carries about 110–118 MB/s and a 100 Mbit/s link about 11 MB/s, so **the cable will be the limit**,
  not LANShare.
- **Many small files are slower** (1000 files: 241 MB/s, compared with about 1000 MB/s for one file),
  because each file has its own header, its own open/rename and its own hash. On the cable this cost is
  hidden, because 241 MB/s is still above gigabit speed.
- **Compression only pays off on a slow link with compressible data.** The text folder shrank to 20%
  but zipping took about 4 s. On a 100 Mbit/s cable, sending 100 MB takes about 9 s, while zipping
  and then sending 20 MB takes about 4 + 2 = 6 s, so zip wins. On gigabit (about 1 s raw) it loses.
  Media files (video, JPEG) don't compress at all, so zipping them just wastes time.

### Results over the cable (fill in after the lab test)

Run `python experiments/run_experiments.py --to <IP>` on the two lab PCs, then paste the generated
`experiments/results/cable_<date>.md` here. A results sheet is in [docs/TESTING.md](docs/TESTING.md).

---

## 9. Error handling

| Situation | What LANShare does |
|---|---|
| Receiver not running / wrong IP | Clear message: "refused – receive mode is not on there", "no answer – firewall?", or "cannot reach – check the cable". |
| Cable unplugged during transfer | Both sides detect it (socket error or 30 s timeout). The receiver deletes the half-written `.part` file; the sender shows the error, which is also logged in History. |
| File corrupted in transit | The SHA-256 doesn't match, so the file is not kept and is listed in SUMMARY. The sender re-sends it automatically, up to 2 rounds. |
| Not enough disk space | The receiver checks free space against the announced total and sends REJECT before any data. |
| File name already exists | Never overwritten: saved as `name (2)`, `Photos (2)/…`. |
| Malicious path (`../../x`, `C:\…`, zip-slip) | Rejected (`utils.safe_parts`, `_extract_zip`); nothing is written outside the save folder. |
| Garbage / wrong-version client | ProtocolError or REJECT for that connection only; the receiver keeps serving others. |
| User cancels | CANCEL is sent and the receiver removes the partial file. |
| Unreadable file in a folder | Skipped with a warning; the rest of the folder is still sent. |
| Port already in use (app opened twice) | The receiver shows "Port 50500 is busy – is LANShare already open?" |
| Discovery blocked by a firewall | The PC is not listed, but you can still type the IP manually. |

---

## 10. Testing

```bash
python -m pytest            # 31 tests, about 8 s
```

The tests start a real receiver and a real sender on 127.0.0.1. They cover:
- one file: same bytes and modified time kept
- a folder: structure kept, including empty folders
- compressed folder
- text plus several items in one send
- never overwriting
- **two senders at the same time**
- progress reaching 100%
- cancel (no partial file left)
- unreachable receiver (clear error)
- **path traversal blocked**
- corrupted file reported and **re-sent automatically**
- version mismatch rejected
- garbage frames
- **zip-slip blocked**
- discovery request/response
- framing round-trip
- the speed meter

Result: **31 passed**.

---

## 11. Building the .exe (PyInstaller)

```bat
scripts\build_exe.bat
```

This produces `dist\LANShare.exe`: one file, no console window, and Python is **not** needed on the
target PC. Copy it to both PCs and double-click. The same PyInstaller command was tested on Linux,
where the one-file binary started correctly. The Windows `.exe` must be built on Windows, because
PyInstaller does not cross-compile. Build outputs (`build/`, `dist/`) are not committed.

---

## 12. Evaluation criteria

| Criterion | Evidence |
|---|---|
| Working transfer system | GUI + CLI, files / folders / text; 31 passing end-to-end tests; [screenshots](#13-screenshots) |
| High transfer speed | about 800 MB/s on loopback, so the software is not the bottleneck; 1 MiB chunks, 4 MiB buffers, single-pass hashing, no per-file round trip ([§8](#8-experiments-and-results)) |
| Correct file size & path | per-file SHA-256 + exact byte count; folder tree, empty folders and modified times kept; experiments compare every path, size and hash |
| User-friendly UI | 3-step Send tab, drag and drop, auto-discovered PC list, automatic receive, live speed graph, History and Network tabs |
| Error handling | [§9](#9-error-handling) and the tests |
| Final demo & report | this README, [docs/TESTING.md](docs/TESTING.md) (demo script + results sheet), [docs/VIVA_NOTES.md](docs/VIVA_NOTES.md) |

---

## 13. Screenshots

Captured on one test machine with a second LANShare instance acting as the other PC.

| | |
|---|---|
| **Send: in progress** (PC found automatically, file + folder + text, live speed) ![](docs/screenshots/01_send_in_progress.png) | **Send: finished and verified** ![](docs/screenshots/02_send_done.png) |
| **Receive: saved automatically, text message received** ![](docs/screenshots/03_receive.png) | **History log** ![](docs/screenshots/04_history.png) |
| **Network / Cable tab** ![](docs/screenshots/05_network.png) | |

---

## 14. Troubleshooting

| Problem | Fix |
|---|---|
| Other PC not in the list | Is LANShare open there with the green RECEIVING badge? Run `scripts\setup_firewall.bat` on **both** PCs. Wait for the 169.254 address (Network tab). Or type the IP shown on the other PC's Receive tab. |
| "refused the connection" | Receiving is switched off on the other PC: press **Start receiving**. |
| "no answer … firewall" | Windows Firewall is blocking TCP 50500: run `setup_firewall.bat`, or allow Python/LANShare for **Public** networks. |
| No 169.254 address after 1 minute | Check the cable LEDs or try another cable. As a last resort, run `scripts\OPTIONAL_static_ip.bat A` on one PC and `… B` on the other. |
| Slow (about 11 MB/s) | The link is running at 100 Mbit/s (old or damaged cable, or a 100 Mbit port). The Network tab shows the link speed. Use Cat5e/Cat6 for 1 Gbit/s. |
| Linux PC on the cable | NetworkManager may not assign link-local by default: `nmcli con modify "Wired connection 1" ipv4.method link-local`, then reconnect. |

---

## 15. Further documents

- [docs/PROTOCOL.md](docs/PROTOCOL.md): the full wire protocol
- [docs/TESTING.md](docs/TESTING.md): two-PC test and demo procedure, with a results sheet
- [docs/VIVA_NOTES.md](docs/VIVA_NOTES.md): short explanation and likely viva questions

[Back to the course repository](../README.md)
