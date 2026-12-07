"""Main window: header + Send / Receive / History / Network tabs."""

import sys

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMainWindow, QTabWidget, QVBoxLayout,
                               QWidget)

from lanshare import __version__
from lanshare.gui.history_tab import HistoryTab
from lanshare.gui.network_tab import NetworkTab
from lanshare.gui.receive_tab import ReceiveTab
from lanshare.gui.send_tab import SendTab
from lanshare.gui.style import GREEN, QSS, RED
from lanshare.gui.widgets import pill
from lanshare.utils import pc_name


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("LANShare - LAN file, folder & data transfer")
        self.resize(1180, 800)
        self.settings = QSettings("LANShare", "LANShare")

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.setCentralWidget(central)

        header = QWidget()
        header.setObjectName("Header")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 12, 20, 12)
        titles = QVBoxLayout()
        t = QLabel("LANShare")
        t.setObjectName("AppTitle")
        s = QLabel("Send files, folders and data PC-to-PC over a LAN cable - no USB, no internet")
        s.setObjectName("AppSub")
        titles.addWidget(t)
        titles.addWidget(s)
        hl.addLayout(titles, 1)
        self.header_state = QLabel()
        self.header_state.setTextFormat(Qt.RichText)
        hl.addWidget(self.header_state)
        lay.addWidget(header)

        self.tabs = QTabWidget()
        self.send_tab = SendTab(self.settings)
        self.recv_tab = ReceiveTab(self.settings)
        self.history_tab = HistoryTab()
        self.net_tab = NetworkTab()
        self.tabs.addTab(self.send_tab, "Send (sender mode)")
        self.tabs.addTab(self.recv_tab, "Receive (receiver mode)")
        self.tabs.addTab(self.history_tab, "History")
        self.tabs.addTab(self.net_tab, "Network / Cable")
        lay.addWidget(self.tabs, 1)

        self.recv_tab.stateChanged.connect(self._receiving_changed)
        self.send_tab.sent.connect(self.history_tab.refresh)
        self.recv_tab.received.connect(self.history_tab.refresh)
        self.statusBar().showMessage("LANShare %s  -  this PC: %s" % (__version__, pc_name()))

        # Receiver mode is on from the start so the other PC can send straight away.
        self.recv_tab.start()

    def _receiving_changed(self, on):
        self.header_state.setText("<span style='color:white'>This PC: <b>%s</b></span>&nbsp;&nbsp;%s" % (
            pc_name(), pill("RECEIVING" if on else "NOT RECEIVING", GREEN if on else RED)))

    def closeEvent(self, ev):
        self.recv_tab.shutdown()
        super().closeEvent(ev)


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("LANShare")
    app.setStyle("Fusion")
    f = QFont("Segoe UI" if sys.platform == "win32" else app.font().family(), 10)
    app.setFont(f)
    app.setStyleSheet(QSS)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
