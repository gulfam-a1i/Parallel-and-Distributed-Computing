"""Colours and the Qt style sheet."""

BLUE = "#1f5fbf"        # sender
GREEN = "#1e8e4e"       # receiver
ORANGE = "#e08a00"
RED = "#c62828"
INK = "#1d2433"
MUTED = "#5b6577"
BG = "#f3f6fb"
CARD = "#ffffff"
LINE = "#dde3ee"

QSS = """
QWidget { font-size: 10pt; color: %(INK)s; }
QMainWindow, QTabWidget::pane { background: %(BG)s; }
QTabWidget::pane { border: none; }
QTabBar::tab {
    background: transparent; padding: 9px 20px; margin-right: 4px; color: %(MUTED)s;
    border-bottom: 3px solid transparent; font-weight: 600;
}
QTabBar::tab:selected { color: %(BLUE)s; border-bottom: 3px solid %(BLUE)s; }
QTabBar::tab:hover { color: %(INK)s; }

#Header { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #163d7a, stop:1 %(BLUE)s); }
#Header QLabel { color: white; }
#AppTitle { font-size: 20pt; font-weight: 800; }
#AppSub { color: #d7e3ff; font-size: 10pt; }

QGroupBox {
    background: %(CARD)s; border: 1px solid %(LINE)s; border-radius: 10px;
    margin-top: 14px; padding: 14px 10px 10px 10px; font-weight: 700;
}
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; color: %(INK)s; }
QGroupBox[role="send"]::title { color: %(BLUE)s; }
QGroupBox[role="recv"]::title { color: %(GREEN)s; }

QPushButton {
    background: white; border: 1px solid #c6cfdd; border-radius: 6px; padding: 6px 12px;
}
QPushButton:hover { background: #eef3fb; }
QPushButton:disabled { color: #9aa3b2; background: #f2f4f7; }
QPushButton[kind="primary"] {
    background: %(BLUE)s; color: white; border: none; font-weight: 700; padding: 9px 22px; font-size: 11pt;
}
QPushButton[kind="primary"]:hover { background: #2a6fd6; }
QPushButton[kind="primary"]:disabled { background: #9db6de; }
QPushButton[kind="green"] { background: %(GREEN)s; color: white; border: none; font-weight: 700; padding: 8px 18px; }
QPushButton[kind="green"]:hover { background: #239c57; }
QPushButton[kind="danger"] { color: %(RED)s; }

QLineEdit, QSpinBox, QPlainTextEdit, QTextEdit {
    background: white; border: 1px solid #c6cfdd; border-radius: 6px; padding: 5px;
}
QListWidget, QTableWidget, QTreeWidget {
    background: white; border: 1px solid %(LINE)s; border-radius: 6px; alternate-background-color: #f7f9fc;
}
QHeaderView::section { background: #eef2f8; border: none; padding: 5px; font-weight: 600; color: %(MUTED)s; }
QListWidget::item { padding: 6px; }
QListWidget::item:selected, QTableWidget::item:selected { background: #dce8fb; color: %(INK)s; }

QProgressBar {
    border: none; border-radius: 6px; background: #e6ebf3; height: 14px; text-align: center; color: %(INK)s;
}
QProgressBar::chunk { border-radius: 6px; background: %(BLUE)s; }
QProgressBar[role="recv"]::chunk { background: %(GREEN)s; }

#Tile { background: #f6f8fc; border: 1px solid %(LINE)s; border-radius: 8px; }
#TileValue { font-size: 14pt; font-weight: 800; }
#TileLabel { color: %(MUTED)s; font-size: 8.5pt; }
#Muted { color: %(MUTED)s; }
#Hint { color: %(MUTED)s; font-style: italic; }
#Log { font-family: Consolas, "DejaVu Sans Mono", monospace; font-size: 9pt; background: #0f1724; color: #d6e2f5; }
""" % dict(INK=INK, MUTED=MUTED, BG=BG, CARD=CARD, LINE=LINE, BLUE=BLUE, GREEN=GREEN, RED=RED)
