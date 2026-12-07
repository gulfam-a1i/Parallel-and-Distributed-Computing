# LANShare protocol (version 1)

Two channels:

| Channel | Transport | Port | Purpose |
|---|---|---|---|
| Discovery | UDP broadcast + unicast reply | 50501 | find LANShare PCs on the cable |
| Transfer | TCP | 50500 | send files, folders and text |

## 1. Discovery (UDP)

The sender sends one JSON datagram out of **every** IPv4 interface, to `255.255.255.255` and to that
interface's directed broadcast address (for example `169.254.255.255`):

```json
{"app": "LANShare", "type": "DISCOVER", "v": 1, "nonce": "a1b2c3d4", "name": "PC-A"}
```

Every receiver listening on UDP 50501 answers straight back to the sender's address and port:

```json
{"app": "LANShare", "type": "HERE", "v": 1, "nonce": "a1b2c3d4",
 "name": "PC-B", "port": 50500, "os": "Windows 11", "id": "9f2c1e7a0b3d"}
```

- `nonce` pairs a reply with the request it answers, so a late reply from an old scan is ignored.
- `id` is random for each running app. It is used to hide this PC's own reply and to merge one PC
  that answers on two adapters (cable and Wi-Fi). The cable answer is preferred: a 169.254 address
  first, then the fastest reply.
- The sender waits about 1 second and collects all replies. The GUI repeats this every 3 s.

## 2. Transfer (TCP)

### Framing
Every control message is

```
+-------------------------+-----------------------------------+
| length: 4 bytes, BE u32 | body: UTF-8 JSON object with type |
+-------------------------+-----------------------------------+
```

A frame of 0 bytes or more than 16 MiB, invalid JSON, or a missing `type` is a protocol error and
closes that connection. File contents are **never** inside JSON. They follow a `FILE` frame as raw
bytes, exactly `size` of them.

### Messages

| Direction | Type | Fields | Meaning |
|---|---|---|---|
| S → R | `HELLO` | `version, name, os, files, bytes, items[]` | start; announces the totals |
| R → S | `ACCEPT` | `name, save_dir` | go ahead |
| R → S | `REJECT` | `reason` | version mismatch, not enough disk space, busy |
| S → R | `DIR` | `path` | create a folder (also sent for empty folders) |
| S → R | `FILE` | `path, size, mtime, extract` | header; then `size` raw bytes follow |
| S → R | `FILE_END` | `path, sha256` | digest of the bytes just sent |
| S → R | `TEXT` | `text` | a text / data message |
| S → R | `DONE` | – | everything sent; please report |
| R → S | `SUMMARY` | `files_ok, bytes, failed[], saved` | result; `failed` lists files whose digest did not match |
| S → R | `CANCEL` | – | user cancelled |
| S → R | `BYE` | – | finished, close |
| R → S | `ERROR` | `reason` | fatal problem (for example a bad path) |

`path` is always relative, uses `/`, and starts with the top-level item name, for example
`Photos/2024/a.jpg`. `extract: "zip"` means the bytes are a zip of the folder `path`, to be unpacked
there (compression bonus).

### Sequence

```
S: HELLO {files: 3, bytes: 7340032}
R: ACCEPT {name: "PC-B"}
S: DIR {path: "Photos"}
S: FILE {path: "Photos/a.jpg", size: 5242880, mtime: 1733550000.0}
S: <5242880 raw bytes>
S: FILE_END {sha256: "9b1c..."}
S: FILE {path: "notes.txt", size: 2097152}
S: <2097152 raw bytes>
S: FILE_END {sha256: "77aa..."}
S: TEXT {text: "hello"}
S: DONE
R: SUMMARY {files_ok: 1, failed: ["notes.txt"]}     <- one file arrived corrupted
S: FILE {path: "notes.txt", size: 2097152} ... FILE_END
S: DONE
R: SUMMARY {files_ok: 2, failed: []}
S: BYE
```

### Receiver rules
1. Each connection is handled by its own thread. Up to 8 transfers can run at the same time.
2. `HELLO` must arrive within 10 s. After that the I/O timeout is 30 s.
3. Free disk space is checked against `bytes` before `ACCEPT`.
4. Paths are cleaned (`utils.safe_parts`): absolute paths, drive letters and `..` are refused;
   characters that are invalid on Windows become `_`; the final path must be inside the save folder.
5. The top-level name is claimed once per transfer. If it is taken (on disk or by another running
   transfer) it becomes `name (2)`, `name (3)`, and so on, so nothing is overwritten.
6. Bytes are written to `<name>.part` and hashed as they arrive. If the digest matches, the file is
   renamed and its modified time set. Otherwise the `.part` is deleted and the path is added to `failed`.
7. A connection that drops deletes the `.part` that was being written.
8. Zip entries go through the same path checks (zip-slip protection).

### Sender rules
- Reads each file once: read, hash and send in 1 MiB chunks.
- Before each file it checks, without waiting, whether the receiver sent an `ERROR`.
- Re-sends files listed in `failed` for up to 2 rounds, then gives up with an error.
- Temporary zip files are always deleted.
