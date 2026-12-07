"""Transfer history log (bonus)."""

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from lanshare import history
from lanshare.gui.style import BLUE, GREEN, RED
from lanshare.utils import human_size, human_speed, human_time

COLUMNS = ["Time", "Direction", "PC", "Items", "Files", "Size", "Duration", "Avg speed", "Status"]


class HistoryTab(QWidget):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        top = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setObjectName("Muted")
        top.addWidget(self.summary, 1)
        for text, slot in (("Refresh", self.refresh), ("Export CSV...", self.export),
                           ("Open log folder", self.open_folder), ("Clear history", self.clear)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            if text.startswith("Clear"):
                b.setProperty("kind", "danger")
            top.addWidget(b)
        lay.addLayout(top)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        for i in range(len(COLUMNS)):
            hh.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        lay.addWidget(self.table)
        self.refresh()

    def refresh(self):
        rows = history.load()
        self.table.setRowCount(len(rows))
        sent = sum(r.get("bytes") or 0 for r in rows if r["direction"] == "sent" and r["status"] == "ok")
        recv = sum(r.get("bytes") or 0 for r in rows if r["direction"] == "received" and r["status"] == "ok")
        self.summary.setText("%d transfers logged  -  sent %s, received %s  -  %s"
                             % (len(rows), human_size(sent), human_size(recv), history.path()))
        for i, r in enumerate(rows):
            ok = r.get("status") == "ok"
            vals = [
                r.get("time", ""),
                "Sent  ->" if r["direction"] == "sent" else "<-  Received",
                "%s (%s)" % (r.get("peer", ""), r.get("peer_ip", "")) if r.get("peer_ip") != r.get("peer") else r.get("peer", ""),
                r.get("items", ""),
                str(r.get("files", "")),
                human_size(r.get("bytes", 0)),
                human_time(r.get("seconds")) if r.get("seconds") is not None else "",
                human_speed(r.get("avg_speed") or 0) if ok else "",
                r.get("status", "") + ("" if ok or not r.get("error") else ": " + str(r["error"])),
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 1:
                    it.setForeground(QColor(BLUE if r["direction"] == "sent" else GREEN))
                if c == 8:
                    it.setForeground(QColor(GREEN if ok else RED))
                if c in (4, 5, 6, 7):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(i, c, it)

    def export(self):
        dest, _ = QFileDialog.getSaveFileName(self, "Export history", "lanshare_history.csv", "CSV (*.csv)")
        if dest:
            n = history.export_csv(dest)
            QMessageBox.information(self, "LANShare", "Exported %d transfers to\n%s" % (n, dest))

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(history.path())))

    def clear(self):
        if QMessageBox.question(self, "LANShare", "Delete the whole transfer history?") == QMessageBox.Yes:
            history.clear()
            self.refresh()
