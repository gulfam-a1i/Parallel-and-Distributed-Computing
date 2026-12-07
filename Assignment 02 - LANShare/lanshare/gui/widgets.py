"""Reusable widgets: stat tiles, live speed graph, log box, drop-enabled table."""

import collections
import html
import time

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QFrame, QLabel, QPlainTextEdit, QTableWidget, QVBoxLayout, QWidget)

from lanshare.gui.style import BLUE, LINE, MUTED
from lanshare.utils import human_speed


class Tile(QFrame):
    """A small box with a big value and a caption (Speed, Time left, ...)."""

    def __init__(self, label, value="--"):
        super().__init__()
        self.setObjectName("Tile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(0)
        self.value = QLabel(value)
        self.value.setObjectName("TileValue")
        cap = QLabel(label)
        cap.setObjectName("TileLabel")
        lay.addWidget(self.value)
        lay.addWidget(cap)

    def set(self, text):
        self.value.setText(text)


class SpeedGraph(QWidget):
    """Scrolling line graph of the transfer speed over the last minute."""

    def __init__(self, color=BLUE, seconds=60):
        super().__init__()
        self.color = QColor(color)
        self.seconds = seconds
        self.samples = collections.deque()
        self.setMinimumHeight(90)

    def clear(self):
        self.samples.clear()
        self.update()

    def add(self, speed):
        now = time.monotonic()
        if self.samples and now - self.samples[-1][0] < 0.2:
            return
        self.samples.append((now, speed))
        while self.samples and now - self.samples[0][0] > self.seconds:
            self.samples.popleft()
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#f6f8fc"))
        p.setPen(QPen(QColor(LINE), 1))
        for i in range(1, 4):
            y = h * i / 4
            p.drawLine(0, int(y), w, int(y))
        p.setPen(QColor(MUTED))
        if len(self.samples) < 2:
            p.drawText(self.rect(), Qt.AlignCenter, "live speed graph")
            return
        peak = max(s for _, s in self.samples) or 1.0
        t_end = self.samples[-1][0]
        pts = [QPointF(w - (t_end - t) / self.seconds * w, h - 6 - (s / peak) * (h - 22))
               for t, s in self.samples]
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        fill = QPainterPath(path)
        fill.lineTo(pts[-1].x(), h)
        fill.lineTo(pts[0].x(), h)
        c = QColor(self.color)
        c.setAlpha(45)
        p.fillPath(fill, c)
        p.setPen(QPen(self.color, 2))
        p.drawPath(path)
        p.setPen(QColor(MUTED))
        p.drawText(6, 14, "peak " + human_speed(peak))


class LogBox(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.setObjectName("Log")
        self.setReadOnly(True)
        self.setMaximumBlockCount(2000)
        self.setMinimumHeight(90)

    def add(self, text, level="info"):
        color = {"error": "#ff8a80", "warn": "#ffd27f", "ok": "#9be7a8"}.get(level, "#d6e2f5")
        stamp = time.strftime("%H:%M:%S")
        self.appendHtml('<span style="color:#7d8ba3">%s</span> <span style="color:%s">%s</span>'
                        % (stamp, color, html.escape(text)))


class DropTable(QTableWidget):
    """Table that accepts files and folders dragged in from Explorer/Finder."""

    pathsDropped = Signal(list)

    def __init__(self, *a):
        super().__init__(*a)
        self.setAcceptDrops(True)
        self.setDragDropMode(QTableWidget.DropOnly)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.pathsDropped.emit(paths)
            e.acceptProposedAction()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if self.rowCount() == 0:
            p = QPainter(self.viewport())
            p.setPen(QColor(MUTED))
            p.drawText(self.viewport().rect(), Qt.AlignCenter,
                       "Drag files or folders here\nor use the buttons below")


def pill(text, color):
    return ('<span style="background:%s;color:white;border-radius:8px;padding:2px 8px;'
            'font-weight:700">&nbsp;%s&nbsp;</span>' % (color, html.escape(text)))

