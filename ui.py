"""las-desktop(Qt 앱)의 색상을 가져온 메신저 화면 스타일."""
from __future__ import annotations
PALETTES = {
    "dark": dict(
        bg="#171717", side="#1b1b1b", surface="#242424", surface2="#222222", hover="#303030",
        border="#303030", text="#f3f3f3", muted="#a0a0a0", accent="#087cf0", accentHover="#1688fa",
        accentDis="#315f91", accentSoft="rgba(8,124,240,0.16)", onAccent="#ffffff", userbg="#087cf0",
        ok="#4cc17f", warn="#e0a33c", danger="#ef6b5b", dangerSoft="rgba(239,107,91,0.14)",
    ),
    "light": dict(
        bg="#f5f6f8", side="#ffffff", surface="#ffffff", surface2="#f0f1f4", hover="#e9ebef",
        border="#e3e5ea", text="#1a1d23", muted="#6b7280", accent="#2f5bea", accentHover="#2549cb",
        accentDis="#a9b9f2", accentSoft="rgba(47,91,234,0.12)", onAccent="#ffffff", userbg="#2f5bea",
        ok="#1f8a4c", warn="#b7791f", danger="#c0392b", dangerSoft="rgba(192,57,43,0.10)",
    ),
}

QSS = """
QWidget{background:@bg;color:@text;font-size:10.5pt;}
QLabel,QCheckBox{background:transparent;}
QFrame#Sidebar{background:@side;border-right:1px solid @border;}
QLabel#Brand{font-size:12pt;font-weight:700;padding:6px 8px;}
QPushButton#Nav{background:transparent;text-align:left;padding:11px 14px;border-radius:12px;color:@muted;}
QPushButton#Nav:checked{background:@accentSoft;color:@text;font-weight:700;}
QListWidget#PanelList{background:@surface;border:1px solid @border;border-radius:14px;padding:8px;}
QListWidget#PanelList::item{padding:12px 10px;border-bottom:1px solid @border;}
QLabel#AgentInfo{background:@surface;border:1px solid @border;border-radius:14px;padding:16px;line-height:1.5;}
QFrame#Composer{background:#303030;border:1px solid #383838;border-radius:30px;min-height:56px;}\nQFrame#Composer QLineEdit{selection-background-color:@accent;}
QFrame#Composer QLineEdit{background:transparent;border:0;padding:6px 8px;font-size:11pt;}
QFrame#BubbleUser{background:@userbg;border-radius:20px;}
QFrame#BubbleUser QLabel{color:#ffffff;}
QFrame#BubbleAgent{background:#222222;border-radius:20px;}
QFrame#BubbleAgent QLabel{background:transparent;}
QFrame#BubbleAgent QWidget{background:transparent;}
QFrame#BubbleAgent QPushButton{background:@hover;}
QFrame#BubbleAgent QPushButton#Primary{background:@accent;}
QPushButton{background:@surface2;border:0;border-radius:12px;padding:8px 14px;}
QPushButton:hover{background:@hover;}
QPushButton#Primary,QPushButton#Send{background:@accent;color:@onAccent;font-weight:600;}
QPushButton#Send{min-width:40px;max-width:40px;min-height:40px;border-radius:20px;padding:0;font-size:13pt;}
QPushButton#Suggest{background:@surface;border:1px solid @border;border-radius:16px;padding:14px 16px;text-align:left;}
QPushButton#Suggest:hover{background:@hover;}
QPushButton#TaskHead{background:transparent;text-align:left;color:@muted;padding:4px 0;}
QLabel#Muted,QLabel#TaskTarget{color:@muted;}
QLabel#Title{font-size:19pt;font-weight:700;}
QFrame#TaskLine{background:@border;}
QScrollArea{border:0;}
QScrollBar:vertical{background:transparent;width:10px;}
QScrollBar::handle:vertical{background:@border;border-radius:4px;min-height:32px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}
QMenu,QListWidget,QPlainTextEdit{background:@surface;border:1px solid @border;border-radius:10px;padding:4px;}
QMenu::item{padding:7px 18px;}
QPushButton::menu-indicator{width:0;}
QMenu::item:selected,QListWidget::item:selected{background:@hover;color:@text;}
"""


def stylesheet(dark: bool) -> str:
    colors = PALETTES["dark" if dark else "light"]
    text = QSS
    for key in sorted(colors, key=len, reverse=True):
        text = text.replace("@" + key, colors[key])
    return text
