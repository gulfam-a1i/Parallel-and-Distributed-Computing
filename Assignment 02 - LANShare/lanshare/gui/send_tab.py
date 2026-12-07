"""Sender mode: pick a PC, pick files/folders/text, send, watch the speed."""

import os
import threading

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QGridLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
                               QSpinBox, QStyle, QTableWidgetItem, QVBoxLayout, QWidget)

from lanshare import discovery, history
from lanshare.gui.style import BLUE, GREEN, MUTED, RED
from lanshare.gui.widgets import DropTable, LogBox, SpeedGraph, Tile
from lanshare.protocol import TRANSFER_PORT
from lanshare.sender import Item, Sender, TransferCancelled, folder_stats
from lanshare.utils import human_size, human_speed, human_time


class _Bridge(QObject):
    """Carries events from worker threads to the GUI thread (Qt queues them)."""
    event = Signal(str, object)


class SendTab(QWidget):
    sent = Signal()                 # a transfer finished (history tab refreshes)

    def __init__(self, settings: QSettings):
        super().__init__()
        self.settings = settings
        self.items = []             # (Item, files, bytes)
        self.peers = []
        self.cancel_event = None
        self.busy = False
        self._scanning = False
        self.bridge = _Bridge()
        self.bridge.event.connect(self._on_event)
        self._build()

        self.scan_timer = QTimer(self)
        self.scan_timer.timeout.connect(self.scan)
        self.scan_timer.start(3000)
        QTimer.singleShot(300, self.scan)

    # ------------------------------------------------------------------
    def _build(self):
        st = self.style()
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 6, 14, 10)

        top = QHBoxLayout()
        root.addLayout(top, 3)

        # 1. receiver PC -----------------------------------------------
        g1 = QGroupBox("1.  Choose the receiver PC")
        g1.setProperty("role", "send")
        l1 = QVBoxLayout(g1)
        self.peer_status = QLabel("Searching the LAN cable for LANShare PCs...")
        self.peer_status.setObjectName("Muted")
        l1.addWidget(self.peer_status)
        self.peer_list = QListWidget()
        self.peer_list.setIconSize(self.peer_list.iconSize() * 1.6)
        self.peer_list.currentItemChanged.connect(self._peer_selected)
        l1.addWidget(self.peer_list, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("IP address:"))
        self.ip_edit = QLineEdit(self.settings.value("send/last_ip", ""))
        self.ip_edit.setPlaceholderText("picked automatically, or type one")
        row.addWidget(self.ip_edit, 1)
        row.addWidget(QLabel("Port:"))
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(TRANSFER_PORT)
        row.addWidget(self.port_spin)
        l1.addLayout(row)
        self.scan_btn = QPushButton(st.standardIcon(QStyle.SP_BrowserReload), " Scan now")
        self.scan_btn.clicked.connect(self.scan)
        l1.addWidget(self.scan_btn)
        top.addWidget(g1, 2)

        # 2. what to send ----------------------------------------------
        g2 = QGroupBox("2.  Choose files, folders or data")
        g2.setProperty("role", "send")
        l2 = QVBoxLayout(g2)
        self.table = DropTable(0, 3)
        self.table.setHorizontalHeaderLabels(["Name", "Type", "Size"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.pathsDropped.connect(self.add_paths)
        l2.addWidget(self.table, 1)
        btns = QHBoxLayout()
        for text, icon, slot in ((" Files", QStyle.SP_FileIcon, self.pick_files),
                                 (" Folder", QStyle.SP_DirIcon, self.pick_folder),
                                 (" Text / data", QStyle.SP_FileDialogContentsView, self.add_text)):
            b = QPushButton(st.standardIcon(icon), text)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch()
        rm = QPushButton("Remove")
        rm.clicked.connect(self.remove_selected)
        clr = QPushButton("Clear")
        clr.setProperty("kind", "danger")
        clr.clicked.connect(self.clear_items)
        btns.addWidget(rm)
        btns.addWidget(clr)
        l2.addLayout(btns)
        foot = QHBoxLayout()
        self.total_label = QLabel("Nothing selected")
        self.total_label.setObjectName("Muted")
        foot.addWidget(self.total_label, 1)
        self.compress_box = QCheckBox("Compress folders (zip) before sending")
        self.compress_box.setChecked(self.settings.value("send/compress", False, type=bool))
        self.compress_box.toggled.connect(lambda v: self.settings.setValue("send/compress", v))
        foot.addWidget(self.compress_box)
        l2.addLayout(foot)
        top.addWidget(g2, 3)

        # 3. transfer ----------------------------------------------------
        g3 = QGroupBox("3.  Send directly over the LAN")
        g3.setProperty("role", "send")
        l3 = QGridLayout(g3)
        self.send_btn = QPushButton(st.standardIcon(QStyle.SP_ArrowRight), "  Send")
        self.send_btn.setProperty("kind", "primary")
        self.send_btn.clicked.connect(self.start_send)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel_send)
        self.state_label = QLabel("Ready.")
        self.state_label.setTextFormat(Qt.RichText)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFormat("%p%")
        self.file_label = QLabel("")
        self.file_label.setObjectName("Muted")
        self.file_bar = QProgressBar()
        self.file_bar.setRange(0, 1000)
        self.file_bar.setTextVisible(False)
        self.file_bar.setMaximumHeight(6)
        self.t_speed = Tile("Speed now")
        self.t_avg = Tile("Average speed")
        self.t_done = Tile("Transferred")
        self.t_eta = Tile("Time left")
        self.graph = SpeedGraph(BLUE)
        self.log = LogBox()

        l3.addWidget(self.send_btn, 0, 0)
        l3.addWidget(self.cancel_btn, 0, 1)
        l3.addWidget(self.state_label, 0, 2, 1, 3)
        l3.addWidget(self.bar, 1, 0, 1, 6)
        l3.addWidget(self.file_label, 2, 0, 1, 6)
        l3.addWidget(self.file_bar, 3, 0, 1, 6)
        tiles = QHBoxLayout()
        for t in (self.t_speed, self.t_avg, self.t_done, self.t_eta):
            tiles.addWidget(t)
        l3.addLayout(tiles, 4, 0, 1, 3)
        l3.addWidget(self.graph, 4, 3, 1, 3)
        l3.addWidget(self.log, 5, 0, 1, 6)
        l3.setColumnStretch(2, 1)
        l3.setColumnStretch(5, 1)
        root.addWidget(g3, 4)

    # ------------------------------------------------------------------
    # discovery
    # ------------------------------------------------------------------
    def scan(self):
        if self._scanning or self.busy:
            return
        self._scanning = True
        self.scan_btn.setEnabled(False)

        def run():
            try:
                peers = discovery.discover(timeout=1.0)
            except Exception as e:                    # noqa: BLE001 - shown to the user
                peers = e
            self.bridge.event.emit("peers", peers)

        threading.Thread(target=run, name="discover", daemon=True).start()

    def _show_peers(self, peers):
        self._scanning = False
        self.scan_btn.setEnabled(True)
        if isinstance(peers, Exception):
            self.peer_status.setText("Auto-discovery error: %s" % peers)
            return
        current = self.peer_list.currentItem().data(Qt.UserRole)["id"] if self.peer_list.currentItem() else None
        self.peers = peers
        self.peer_list.blockSignals(True)
        self.peer_list.clear()
        icon = self.style().standardIcon(QStyle.SP_ComputerIcon)
        for p in peers:
            extra = "   auto IP, no setup" if p["ip"].startswith("169.254.") else ""
            it = QListWidgetItem(icon, "%s\n%s  -  %s  -  %.1f ms%s" % (p["name"], p["ip"], p["os"] or "?",
                                                                       p["rtt_ms"], extra))
            it.setData(Qt.UserRole, p)
            self.peer_list.addItem(it)
            if p["id"] == current:
                self.peer_list.setCurrentItem(it)
        self.peer_list.blockSignals(False)
        if peers and self.peer_list.currentItem() is None and not self.ip_edit.text().strip():
            self.peer_list.setCurrentRow(0)
        if peers:
            self.peer_status.setText("%d PC(s) found on the network - click one to send to it." % len(peers))
        else:
            self.peer_status.setText("No receiver found yet. Turn on Receive on the other PC, check the "
                                     "cable, or type its IP below.")

    def _peer_selected(self, item, _prev=None):
        if item:
            p = item.data(Qt.UserRole)
            self.ip_edit.setText(p["ip"])
            self.port_spin.setValue(p["port"])

    # ------------------------------------------------------------------
    # picking items
    # ------------------------------------------------------------------
    def pick_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose files to send")
        self.add_paths(paths)

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to send")
        if path:
            self.add_paths([path])

    def add_text(self):
        text, ok = QInputDialog.getMultiLineText(self, "Send text / data",
                                                 "Type or paste the text to send (notes, links, code...):")
        if ok and text.strip():
            self._add(Item.text(text), 0, len(text.encode("utf-8")))

    def add_paths(self, paths):
        known = {i.value for i, _, _ in self.items if i.kind != "text"}
        for p in paths:
            p = os.path.abspath(p)
            if p in known or not os.path.exists(p):
                continue
            if os.path.isdir(p):
                files, size = folder_stats(p)
                self._add(Item.folder(p), files, size)
            else:
                self._add(Item.file(p), 1, os.path.getsize(p))

    def _add(self, item, files, size):
        self.items.append((item, files, size))
        r = self.table.rowCount()
        self.table.insertRow(r)
        icon = {"file": QStyle.SP_FileIcon, "folder": QStyle.SP_DirIcon,
                "text": QStyle.SP_FileDialogContentsView}[item.kind]
        name = QTableWidgetItem(self.style().standardIcon(icon), item.name)
        name.setToolTip(item.value if item.kind != "text" else item.value[:500])
        kind = {"file": "File", "folder": "Folder (%d files)" % files, "text": "Text"}[item.kind]
        self.table.setItem(r, 0, name)
        self.table.setItem(r, 1, QTableWidgetItem(kind))
        sz = QTableWidgetItem(human_size(size))
        sz.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.setItem(r, 2, sz)
        self._update_total()

    def remove_selected(self):
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)
            del self.items[r]
        self._update_total()

    def clear_items(self):
        self.table.setRowCount(0)
        self.items = []
        self._update_total()

    def _update_total(self):
        if not self.items:
            self.total_label.setText("Nothing selected")
            return
        files = sum(f for _, f, _ in self.items)
        size = sum(s for _, _, s in self.items)
        self.total_label.setText("%d item(s), %d file(s), %s" % (len(self.items), files, human_size(size)))

    # ------------------------------------------------------------------
    # sending
    # ------------------------------------------------------------------
    def start_send(self):
        host = self.ip_edit.text().strip()
        if not self.items:
            QMessageBox.information(self, "LANShare", "Add at least one file, folder or text first.")
            return
        if not host:
            QMessageBox.information(self, "LANShare", "Choose a receiver PC from the list or type its IP address.")
            return
        self.settings.setValue("send/last_ip", host)
        port = self.port_spin.value()
        items = [i for i, _, _ in self.items]
        compress = self.compress_box.isChecked()
        self.cancel_event = threading.Event()
        self._set_busy(True)
        self.graph.clear()
        self.bar.setValue(0)
        self.file_bar.setValue(0)
        self.log.add("sending %d item(s) to %s:%d%s" % (len(items), host, port, " (compressed)" if compress else ""))
        cancel = self.cancel_event

        def run():
            sender = Sender(host, port, on_event=lambda k, d: self.bridge.event.emit(k, d), cancel_event=cancel)
            try:
                res = sender.send(items, compress=compress)
                history.record("sent", "ok", peer=res["peer"], peer_ip=res["peer_ip"], items=res["items"],
                               files=res["files"], bytes=res["bytes"], seconds=res["seconds"],
                               avg_speed=res["avg_speed"])
                self.bridge.event.emit("finished", res)
            except TransferCancelled:
                history.record("sent", "cancelled", peer=host, peer_ip=host, items=[i.name for i in items])
                self.bridge.event.emit("cancelled", {})
            except Exception as e:                      # noqa: BLE001 - every error is shown to the user
                history.record("sent", "failed", peer=host, peer_ip=host, items=[i.name for i in items],
                               error=str(e))
                self.bridge.event.emit("error", {"text": str(e)})

        threading.Thread(target=run, name="sender", daemon=True).start()

    def cancel_send(self):
        if self.cancel_event:
            self.cancel_event.set()
            self.state_label.setText("Cancelling...")

    def _set_busy(self, busy):
        self.busy = busy
        self.send_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)
        self.scan_btn.setEnabled(not busy)

    def _status(self, text, color=MUTED):
        self.state_label.setText('<b style="color:%s">%s</b>' % (color, text))

    def _on_event(self, kind, d):
        if kind == "peers":
            self._show_peers(d)
        elif kind == "status":
            self._status(d["text"], BLUE)
        elif kind == "log":
            self.log.add(d["text"], d.get("level", "info"))
        elif kind == "start":
            self._status("Sending to %s ..." % d["peer"], BLUE)
            self.t_done.set("0 B / " + human_size(d["bytes"]))
        elif kind == "file":
            n = ("%d/%d  " % (d["index"], d["count"])) if d.get("index") else "resend  "
            self.file_label.setText("%s%s  (%s)" % (n, d["path"], human_size(d["size"])))
        elif kind == "progress":
            self.bar.setValue(int(d["percent"] * 10))
            self.file_bar.setValue(int(d["file_done"] * 1000 / d["file_size"]) if d["file_size"] else 1000)
            self.t_speed.set(human_speed(d["speed"]))
            self.t_avg.set(human_speed(d["avg_speed"]))
            self.t_done.set("%s / %s" % (human_size(d["done"]), human_size(d["total"])))
            self.t_eta.set(human_time(d["eta"]))
            self.graph.add(d["speed"])
        elif kind == "finished":
            self._set_busy(False)
            self.bar.setValue(1000)
            self.t_eta.set("done")
            self.t_avg.set(human_speed(d["avg_speed"]))
            self._status("Sent %d file(s), %s to %s in %s - verified" % (
                d["files"], human_size(d["bytes"]), d["peer"], human_time(d["seconds"])), GREEN)
            self.sent.emit()
        elif kind == "cancelled":
            self._set_busy(False)
            self._status("Cancelled.", RED)
            self.log.add("transfer cancelled", "warn")
            self.sent.emit()
        elif kind == "error":
            self._set_busy(False)
            self._status("Failed", RED)
            self.log.add(d["text"], "error")
            self.sent.emit()
            QMessageBox.warning(self, "Transfer failed", d["text"])
