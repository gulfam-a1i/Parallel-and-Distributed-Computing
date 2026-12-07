"""Network / cable status: which adapter is the cable, which IP it got, link speed."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QGroupBox, QHeaderView, QLabel, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from lanshare import netinfo
from lanshare.gui.style import GREEN, MUTED, ORANGE, RED
from lanshare.protocol import DISCOVERY_PORT, TRANSFER_PORT

HELP = """
<b>How LANShare uses the cable</b>
<ol>
<li>Plug one Ethernet cable directly between the two PCs (any Cat5e/Cat6 cable; modern network cards
    do not need a crossover cable).</li>
<li><b>No IP setup is needed.</b> With no router on the cable, each PC gives itself an automatic
    <b>169.254.x.x</b> address after about 10-60 seconds (Windows APIPA / link-local). It shows up
    below as <i>cable, automatic IP</i>.</li>
<li>Open LANShare on both PCs. Receiving starts by itself. The sender finds the other PC with a UDP
    broadcast on port %d and sends over TCP port %d.</li>
<li>Internet and Wi-Fi are not used. You can switch Wi-Fi off and it still works.</li>
</ol>
<span style="color:%s">If the other PC is not found: allow LANShare through the Windows Firewall
(<i>scripts\\setup_firewall.bat</i>), and check that both PCs show an address on the Ethernet
adapter here.</span>
""" % (DISCOVERY_PORT, TRANSFER_PORT, MUTED)


class NetworkTab(QWidget):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 6, 14, 10)
        g = QGroupBox("Network adapters on this PC")
        gl = QVBoxLayout(g)
        self.verdict = QLabel()
        self.verdict.setTextFormat(Qt.RichText)
        gl.addWidget(self.verdict)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Adapter", "IPv4 address", "Type", "Link speed", "Cable?"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        gl.addWidget(self.table)
        lay.addWidget(g, 1)
        h = QGroupBox("Setup guide")
        hl = QVBoxLayout(h)
        lbl = QLabel(HELP)
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.RichText)
        hl.addWidget(lbl)
        lay.addWidget(h)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(3000)
        self.refresh()

    def refresh(self):
        rows = netinfo.interfaces()
        self.table.setRowCount(len(rows))
        cable = None
        for i, d in enumerate(rows):
            kind = {"link-local": "automatic (169.254, no config)", "private": "LAN / private",
                    "public": "public"}.get(d["kind"], d["kind"])
            wired = "yes" if d["wired"] else ("no" if d["wired"] is False else "?")
            vals = [d["iface"], d["ip"], kind, ("%d Mbit/s" % d["speed_mbps"]) if d.get("speed_mbps") else "-", wired]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if d["wired"] and c in (0, 4):
                    it.setForeground(QColor(GREEN))
                self.table.setItem(i, c, it)
            if d["wired"] and cable is None:
                cable = d
        if cable:
            self.verdict.setText("<b style='color:%s'>Cable connected</b> on %s, address %s%s." % (
                GREEN, cable["iface"], cable["ip"],
                " (automatic, no IP configuration needed)" if cable["kind"] == "link-local" else ""))
        elif rows:
            self.verdict.setText("<b style='color:%s'>No wired adapter with an address yet.</b> "
                                 "Plug in the cable and wait up to a minute for the automatic IP." % ORANGE)
        else:
            self.verdict.setText("<b style='color:%s'>No network connection.</b>" % RED)
