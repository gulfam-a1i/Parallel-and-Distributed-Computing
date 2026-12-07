# Two-PC test and demo procedure

Use this for the lab demo. It covers every "Your Tasks" item and every "Suggested Experiment" from
the brief.

## What you need
- Two PCs (Windows 10/11), each with an Ethernet port (or a USB-Ethernet adapter).
- One Ethernet cable (Cat5e or Cat6 for 1 Gbit/s).
- On each PC: LANShare (`LANShare.exe`, or Python 3.9+ with `pip install -r requirements.txt`).

Call them **PC A** (sender) and **PC B** (receiver). Both can do both jobs.

## 1. One-time setup (both PCs)
1. Run `scripts\setup_firewall.bat` and click **Yes** (Administrator).
2. Leave the Ethernet adapter on *Obtain an IP address automatically* (the default).

## 2. Connect and check
1. Plug in the cable. Wait until the Ethernet icon no longer shows a red X.
2. Open LANShare on both PCs.
3. **Network / Cable tab** on both: the wired adapter shows **169.254.x.x – automatic (no config)**
   and the link speed. Write down both addresses (table below).
4. **Send tab** on PC A: within a few seconds PC B appears with "auto IP, no setup".

## 3. Demo script (about 5 minutes)

| # | Action on PC A | Check on PC B | Shows task |
|---|---|---|---|
| 1 | Turn **Wi-Fi off** on both PCs, no USB drives plugged in | – | 8 Test without USB/Internet |
| 2 | Send tab: PC B is listed automatically | Receive tab shows RECEIVING | 4 LAN connection, bonus auto-discover |
| 3 | Add a large video (1 GB+) with **Files**, press **Send** | progress bar, speed, time left moving | 6 Direct transfer, 7 Real-time speed |
| 4 | Add a **Folder** with sub-folders and an empty folder, Send | same tree in the save folder, nothing missing | 5 File/folder selection |
| 5 | Add **Text / data**, type a message, Send | message appears in "Text / data received" | data transfer |
| 6 | Tick **Compress folders**, send a folder of documents | folder unpacked, identical | bonus compress & send |
| 7 | Send the same file again | saved as `name (2)`, original kept | error handling |
| 8 | During a big send, pull the cable for 3 s | error shown on both sides, no half file left | error handling |
| 9 | Open the **History** tab, Export CSV | all transfers listed with speed | bonus history |
| 10 | Turn receiving **off** on B, send from A | A shows "receive mode is not switched on there" | error handling |

## 4. Check correct size and path
On PC B, after step 4 (PowerShell):

```powershell
# files + total bytes, compare with the numbers shown on PC A
Get-ChildItem -Recurse "$HOME\Downloads\LANShare Received\<folder>" -File | Measure-Object Length -Sum
# hash of one file, run the same on PC A
Get-FileHash "$HOME\Downloads\LANShare Received\<file>" -Algorithm SHA256
```

## 5. Experiments
With LANShare open on PC B, on PC A run:

```bat
python experiments\run_experiments.py --to <PC B address>
```

The report is saved as `experiments\results\cable_<date>.md`. Copy the table into the README.

## 6. Results sheet

| Item | Value |
|---|---|
| Date / place | |
| PC A (name, OS) | |
| PC B (name, OS) | |
| PC A cable address | 169.254. ___ . ___ |
| PC B cable address | 169.254. ___ . ___ |
| Link speed (Network tab) | ___ Mbit/s |
| Wi-Fi off during test? | yes / no |
| Found automatically? | yes / no, after ___ s |

| Test | Size | Files | Time (s) | Avg speed (MB/s) | Verified? |
|---|---:|---:|---:|---:|:-:|
| 1 GB video | | 1 | | | |
| Folder with sub-folders | | | | | |
| 1000 small files | | 1000 | | | |
| Compressed folder | | | | | |
| Text message | – | – | – | – | |

**Expected speed:** about 110 MB/s on 1 Gbit/s, about 11 MB/s on 100 Mbit/s. A USB 2.0 flash drive
usually writes at 10–30 MB/s, so a gigabit cable is usually faster than a USB drive as well.
