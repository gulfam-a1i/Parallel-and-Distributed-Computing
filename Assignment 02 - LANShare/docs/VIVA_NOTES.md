# LANShare viva notes

## In one minute
LANShare sends files, folders and text from one PC to another over an Ethernet cable.
- **Finding the other PC:** each PC listens on **UDP 50501**. The sender broadcasts `DISCOVER` and
  every receiver replies `HERE {name, port}`. That is how PCs are "detected".
- **Sending:** the sender opens a **TCP** connection to port **50500**. It sends a `HELLO` with the
  totals, then for each file a `FILE` header, the raw bytes, and a `FILE_END` with the **SHA-256**.
- **Saving:** the receiver writes to a `.part` file, hashes while writing, and renames it only if the
  hash matches. At the end it sends a `SUMMARY`, and the sender re-sends any file that failed.
- **No IP setup:** with no router, Windows gives both PCs automatic **169.254.x.x** addresses (APIPA),
  so they share a subnet with no configuration.

## Where each thing is in the code
| Thing | File |
|---|---|
| Framing (`[4-byte length][JSON]`), message names, socket options | `lanshare/protocol.py` |
| Sender: list files, zip, stream, hash, re-send | `lanshare/sender.py` |
| Receiver: server, thread per sender, safe paths, `.part` → rename | `lanshare/receiver.py` |
| Auto-discovery | `lanshare/discovery.py` |
| Adapter list, 169.254 detection, link speed | `lanshare/netinfo.py` |
| Real-time speed (sliding 1 s window) | `lanshare/utils.py` → `SpeedMeter` |
| GUI (PySide6) | `lanshare/gui/` |
| History log | `lanshare/history.py` |

## Concepts to name
1. **Peer-to-peer:** no central server; every PC is both a sender and a receiver.
2. **TCP vs UDP:** TCP for the data, because it is reliable and ordered. UDP broadcast for discovery,
   because it reaches every PC on the link without knowing their addresses.
3. **Framing:** TCP is a byte stream, so a length prefix marks where each message ends.
4. **Multithreading:**
   - the receiver has one accept thread and **one thread per connection**, so two PCs can send at once
   - the GUI does network work in background threads
   - a Qt Signal moves events safely to the GUI thread, because Qt widgets may only be touched from the GUI thread
5. **Synchronisation:**
   - a lock on socket sends
   - a lock on "reserved names", so two parallel transfers can't both pick `a (2).txt`
   - a lock on the history file
   - a `threading.Event` for cancel
6. **Integrity:** SHA-256 per file, checked end to end, with an automatic re-send.
7. **Throughput:**
   - 1 MiB chunks and 4 MiB socket buffers
   - the file is read once (hash while sending)
   - no acknowledgement per file (pipelining), only one SUMMARY at the end
8. **Security:**
   - path traversal (`../`) and zip-slip are blocked
   - invalid file names are cleaned
   - the disk-space check stops the disk from filling up

## Likely questions
**Q: How does it detect connected PCs?**
UDP broadcast `DISCOVER` on port 50501, sent from every adapter. Receivers answer `HERE` with their
name and TCP port. The list refreshes every 3 s.

**Q: Why send the broadcast from every adapter?**
On Windows, a broadcast from an unbound socket leaves only through the main adapter, which is often
Wi-Fi. Binding one socket to each adapter's IP makes sure the broadcast also goes down the cable.

**Q: How does it work without setting an IP?**
With no DHCP server on the cable, Windows assigns itself a 169.254.x.x/16 address (APIPA / IPv4
link-local). Both PCs are then on the same /16 network and can reach each other directly.

**Q: Why TCP for files?**
Every byte must arrive, in order. TCP handles retransmission and ordering. UDP could lose or reorder data.

**Q: TCP already has a checksum. Why SHA-256 too?**
The TCP checksum is only 16 bits and covers each segment, not the file on disk. SHA-256 proves that
the saved file is byte-for-byte the same as the original.

**Q: How is the real-time speed calculated?**
`SpeedMeter` keeps (time, bytes) samples from the last 1 second. Speed now = bytes in that window ÷
time span. Average = total bytes ÷ elapsed time. Time left = remaining bytes ÷ current speed.

**Q: What if the cable is pulled out?**
The socket raises an error, or times out after 30 s. The receiver deletes the unfinished `.part` file
and logs "failed". The sender shows the error. Files already finished stay saved.

**Q: How do you avoid overwriting?**
The receiver "claims" a free top-level name (`Photos`, else `Photos (2)`, …) under a lock and remembers
it for the whole transfer.

**Q: When does compression help?**
Only for compressible data (documents, CSV, code) on a slow link. Video and JPEG are already
compressed. On gigabit, zipping takes longer than just sending (see the E4 results).

**Q: Where is it parallel?**
- The receiver serves several senders in parallel threads.
- The GUI keeps running while transfers happen in background threads.
- The sender's reading, hashing and sending overlap with the receiver's writing and hashing on the
  other PC, like a two-stage pipeline.

**Q: What would you improve?**
- encryption (TLS) and pairing with a PIN
- resuming a broken transfer from the last offset instead of from the start
- several TCP streams at once for many small files
- a choice of save folder for each sender
