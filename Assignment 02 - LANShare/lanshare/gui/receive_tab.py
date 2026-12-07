"""Receiver mode: always listening, saves everything automatically."""

import os
import time

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QProgressBar,
                               QPushButton, QStyle, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from lanshare import netinfo
from lanshare.gui.style import GREEN, MUTED, RED
from lanshare.gui.widgets import LogBox, SpeedGraph, Tile, pill
from lanshare.protocol import TRANSFER_PORT
from lanshare.receiver import Receiver, default_save_dir
from lanshare.utils import human_size, human_speed, human_time, pc_name


class _Bridge(QObject):
    event = Signal(str, object)


class ReceiveTab(QWidget):
    received = Signal()
    stateChanged = Signal(bool)

    def __init__(self, settings: QSettings):
        super().__init__()
        self.settings = settings
        self.receiver = None
        self.rows = {}              # transfer id -> table row
        self.bridge = _Bridge()
        self.bridge.event.connect(self._on_event)
        self._build()
        self.addr_timer = QTimer(self)
        self.addr_timer.timeout.connect(self._refresh_addresses)
        self.addr_timer.start(4000)
        self._refresh_addresses()

    # ------------------------------------------------------------------
    def _build(self):
        st = self.style()
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 6, 14, 10)

        left = QVBoxLayout()
        root.addLayout(left, 2)

        g1 = QGroupBox("This PC (receiver)")
        g1.setProperty("role", "recv")
        l1 = QGridLayout(g1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.RichText)
        l1.addWidget(QLabel("<b style='font-size:13pt'>%s</b>" % pc_name()), 0, 0, 1, 2)
        l1.addWidget(self.status, 1, 0, 1, 2)
        l1.addWidget(QLabel("Reachable at:"), 2, 0, Qt.AlignTop)
        self.addr_label = QLabel()
        self.addr_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.addr_label.setWordWrap(True)
        l1.addWidget(self.addr_label, 2, 1)
        self.toggle_btn = QPushButton()
        self.toggle_btn.clicked.connect(self.toggle)
        l1.addWidget(self.toggle_btn, 3, 0, 1, 2)
        left.addWidget(g1)

        g2 = QGroupBox("Save received files to")
        g2.setProperty("role", "recv")
        l2 = QVBoxLayout(g2)
        self.dir_edit = QLineEdit(self.settings.value("recv/save_dir", default_save_dir()))
        self.dir_edit.setReadOnly(True)
        l2.addWidget(self.dir_edit)
        row = QHBoxLayout()
        b = QPushButton(st.standardIcon(QStyle.SP_DirOpenIcon), " Change...")
        b.clicked.connect(self.pick_dir)
        o = QPushButton(st.standardIcon(QStyle.SP_DirIcon), " Open folder")
        o.clicked.connect(self.open_dir)
        row.addWidget(b)
        row.addWidget(o)
        l2.addLayout(row)
        hint = QLabel("Files are saved automatically. Existing files are never overwritten: "
                      "a second copy becomes \"name (2)\".")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        l2.addWidget(hint)
        left.addWidget(g2)

        g3 = QGroupBox("Text / data received")
        g3.setProperty("role", "recv")
        l3 = QVBoxLayout(g3)
        self.messages = QPlainTextEdit()
        self.messages.setReadOnly(True)
        self.messages.setPlaceholderText("Text messages sent from the other PC appear here "
                                         "(also saved in the Messages folder).")
        l3.addWidget(self.messages)
        c = QPushButton("Copy last message")
        c.clicked.connect(self.copy_last)
        l3.addWidget(c)
        self._last_text = ""
        left.addWidget(g3, 1)

        right = QVBoxLayout()
        root.addLayout(right, 3)
        g4 = QGroupBox("Incoming transfers")
        g4.setProperty("role", "recv")
        l4 = QVBoxLayout(g4)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["From", "Items", "Progress", "Speed", "Status"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        for i in (0, 3, 4):
            hh.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 150)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        l4.addWidget(self.table, 1)
        self.file_label = QLabel("Waiting for a sender...")
        self.file_label.setObjectName("Muted")
        l4.addWidget(self.file_label)
        tiles = QHBoxLayout()
        self.t_speed = Tile("Speed now")
        self.t_done = Tile("Received")
        self.t_eta = Tile("Time left")
        for t in (self.t_speed, self.t_done, self.t_eta):
            tiles.addWidget(t)
        l4.addLayout(tiles)
        self.graph = SpeedGraph(GREEN)
        l4.addWidget(self.graph)
        right.addWidget(g4, 3)
        self.log = LogBox()
        right.addWidget(self.log, 1)

    # ------------------------------------------------------------------
    def start(self):
        if self.receiver and self.receiver.running:
            return True
        save_dir = self.dir_edit.text()
        self.receiver = Receiver(save_dir, port=TRANSFER_PORT,
                                 on_event=lambda k, d: self.bridge.event.emit(k, d))
        try:
            self.receiver.start()
        except OSError as e:
            self.receiver = None
            self.log.add("cannot listen on TCP %d: %s" % (TRANSFER_PORT, e.strerror or e), "error")
            self._show_state(False, "Port %d is busy - is LANShare already open?" % TRANSFER_PORT)
            return False
        self._show_state(True)
        return True

    def stop(self):
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
        self._show_state(False)

    def toggle(self):
        if self.receiver and self.receiver.running:
            self.stop()
        else:
            self.start()

    def _show_state(self, on, why=None):
        if on:
            self.status.setText(pill("RECEIVING", GREEN) +
                                "&nbsp; visible to other PCs, port %d" % self.receiver.port)
            self.toggle_btn.setText("Stop receiving")
            self.toggle_btn.setProperty("kind", "")
        else:
            self.status.setText(pill("OFF", RED) + "&nbsp; " + (why or "other PCs cannot send to this PC"))
            self.toggle_btn.setText("Start receiving")
            self.toggle_btn.setProperty("kind", "green")
        self.toggle_btn.style().unpolish(self.toggle_btn)
        self.toggle_btn.style().polish(self.toggle_btn)
        self.stateChanged.emit(on)

    def _refresh_addresses(self):
        lines = []
        for d in netinfo.interfaces():
            tag = {"link-local": "cable, automatic IP", "private": "LAN", "public": "public"}.get(d["kind"], "")
            speed = (", %d Mbit/s" % d["speed_mbps"]) if d.get("speed_mbps") else ""
            lines.append("<b>%s</b> <span style='color:%s'>(%s, %s%s)</span>" % (d["ip"], MUTED, d["iface"], tag, speed))
        self.addr_label.setText("<br>".join(lines) or "<span style='color:%s'>no network connection - "
                                "plug in the LAN cable</span>" % RED)

    def pick_dir(self):
        path = QFileDialog.getExistingDirectory(self, "Save received files to", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)
            self.settings.setValue("recv/save_dir", path)
            if self.receiver:
                self.receiver.set_save_dir(path)
            self.log.add("save folder: " + path)

    def open_dir(self):
        path = self.dir_edit.text()
        os.makedirs(path, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def copy_last(self):
        if self._last_text:
            QGuiApplication.clipboard().setText(self._last_text)

    # ------------------------------------------------------------------
    def _row(self, tid):
        if tid not in self.rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            bar = QProgressBar()
            bar.setProperty("role", "recv")
            bar.setRange(0, 1000)
            self.table.setCellWidget(r, 2, bar)
            for c in (0, 1, 3, 4):
                self.table.setItem(r, c, QTableWidgetItem(""))
            self.rows[tid] = r
        return self.rows[tid]

    def _set(self, tid, col, text, color=None):
        item = self.table.item(self._row(tid), col)
        item.setText(text)
        if color:
            item.setForeground(Qt.GlobalColor.darkGreen if color == GREEN else Qt.GlobalColor.red)

    def _on_event(self, kind, d):
        tid = d.get("id")
        if kind == "log":
            self.log.add(d["text"], d.get("level", "info"))
        elif kind == "incoming":
            self.graph.clear()
            items = ", ".join(d.get("items") or [])
            self._set(tid, 0, "%s\n%s" % (d["peer"], d["peer_ip"]))
            self._set(tid, 1, "%s  (%d files, %s)" % (items, d["files"], human_size(d["bytes"])))
            self._set(tid, 4, "receiving")
            self.table.resizeRowsToContents()
            self.table.scrollToBottom()
        elif kind == "file":
            self.file_label.setText("Receiving %s  (%s)" % (d["path"], human_size(d["size"])))
        elif kind == "progress":
            self.table.cellWidget(self._row(tid), 2).setValue(int(d["percent"] * 10))
            self._set(tid, 3, human_speed(d["speed"]))
            self.t_speed.set(human_speed(d["speed"]))
            self.t_done.set("%s / %s" % (human_size(d["done"]), human_size(d["total"])))
            self.t_eta.set(human_time(d["eta"]))
            self.graph.add(d["speed"])
        elif kind == "text":
            self._last_text = d["text"]
            self.messages.appendPlainText("[%s] from %s:\n%s\n" % (time.strftime("%H:%M:%S"), d["peer"], d["text"]))
        elif kind == "finished":
            self.table.cellWidget(self._row(tid), 2).setValue(1000)
            self._set(tid, 3, human_speed(d["avg_speed"]) + " avg")
            self._set(tid, 4, "saved, verified", GREEN)
            self.file_label.setText("Last transfer: %d file(s), %s from %s in %s - saved to %s" % (
                d["files"], human_size(d["bytes"]), d["peer"], human_time(d["seconds"]), d["saved_to"]))
            self.t_eta.set("done")
            self.received.emit()
        elif kind == "failed":
            self._set(tid, 4, "cancelled" if d.get("cancelled") else "failed", RED)
            self._set(tid, 1, self.table.item(self._row(tid), 1).text() + "\n" + d["error"])
            self.table.resizeRowsToContents()
            self.received.emit()

    def shutdown(self):
        if self.receiver:
            self.receiver.stop()

