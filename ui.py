"""las-desktop(Qt 앱)의 색상·별·타임라인을 그대로 가져온 화면 부품."""
from __future__ import annotations
import math
from PySide6.QtCore import QByteArray, QElapsedTimer, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

PALETTES = {
    "dark": dict(
        bg="#121316", side="#1a1c20", surface="#1a1c20", surface2="#202227", hover="#292c32",
        border="#2a2d33", text="#e8e9ec", muted="#9096a0", accent="#4d6ff0", accentHover="#6683f4",
        accentDis="#394d9b", accentSoft="rgba(77,111,240,0.14)", onAccent="#ffffff", userbg="#4d6ff0",
        ok="#4cc17f", warn="#e0a33c", danger="#ef6b5b", dangerSoft="rgba(239,107,91,0.14)",
    ),
    "light": dict(
        bg="#f5f6f8", side="#ffffff", surface="#ffffff", surface2="#f0f1f4", hover="#e9ebef",
        border="#e3e5ea", text="#1a1d23", muted="#6b7280", accent="#2f5bea", accentHover="#2549cb",
        accentDis="#a9b9f2", accentSoft="rgba(47,91,234,0.12)", onAccent="#ffffff", userbg="#2f5bea",
        ok="#1f8a4c", warn="#b7791f", danger="#c0392b", dangerSoft="rgba(192,57,43,0.10)",
    ),
}

TASK_ICONS = {
    "workspace": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5"/>',
    "memory": '<path d="M6 4h12v16l-6-4-6 4z"/>',
    "todo": '<path d="M9 6h11M9 12h11M9 18h11M4 6h.5M4 12h.5M4 18h.5"/>',
    "time": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "done": '<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 5-6"/>',
    "fail": '<circle cx="12" cy="12" r="9"/><path d="M12 7v6M12 16.5v.5"/>',
}


class SpinStar(QWidget):
    """돌면서 커졌다 작아지는 별. 태스크가 진행 중임을 알려 준다."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(22, 22)
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.timer.start(30)

    def paintEvent(self, event) -> None:
        seconds = self.clock.elapsed() / 1000
        phase = (seconds % 1.6) / 1.6
        eased = phase * phase * (3 - 2 * phase)
        size = 7.5 + 2.5 * math.sin(phase * math.pi)
        path = QPainterPath(QPointF(0, -size))
        for x, y in ((size, 0), (0, size), (-size, 0), (0, -size)):
            path.quadTo(QPointF(0, 0), QPointF(x, y))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.rotate(eased * 180)
        painter.fillPath(path, QColor(PALETTES["dark"]["accent"]))


class TaskTimeline(QWidget):
    """제미나이식 진행 타임라인: 생각은 세로선, 도구는 아이콘 줄, 끝나면 접힌다."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.steps: list[dict] = []
        self.rows: list[QWidget] = []
        self.running, self.expanded, self.title, self.frame = True, False, "", 0
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 8)
        box.setSpacing(2)
        self.head = QPushButton()
        self.head.setObjectName("TaskHead")
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.clicked.connect(lambda checked=False: self.toggle())
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(6)
        self.star = SpinStar()
        head_row.addWidget(self.star)
        head_row.addWidget(self.head, 1)
        box.addLayout(head_row)
        self.body = QVBoxLayout()
        self.body.setSpacing(0)
        box.addLayout(self.body)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(420)
        self.update_head()

    def tick(self) -> None:
        self.frame += 1
        self.update_head()

    def toggle(self) -> None:
        self.expanded = not self.expanded
        self.refresh()

    def update_head(self) -> None:
        arrow = "⌄" if self.expanded else "›"
        self.star.setVisible(self.running)
        if not self.running:
            self.star.timer.stop()
        if self.running:
            self.head.setText(f"생각하는 중{'.' * (self.frame % 3 + 1)}   {arrow}")
        else:
            self.head.setText(f"{self.title}   {arrow}")

    def add(self, step: dict) -> None:
        """같은 key 의 단계는 새 줄을 만들지 않고 바꿔 그린다."""
        key = step.get("key")
        index = next((i for i, old in enumerate(self.steps) if key and old.get("key") == key), None)
        row = self.make_row(step)
        if index is None:
            self.steps.append(step)
            self.rows.append(row)
            self.body.addWidget(row)
        else:
            old, self.rows[index], self.steps[index] = self.rows[index], row, step
            self.body.insertWidget(index, row)
            old.hide()
            old.deleteLater()
        self.refresh()

    def make_row(self, step: dict) -> QWidget:
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(12)
        holder = QWidget()
        holder.setFixedWidth(22)
        mark = QHBoxLayout(holder)
        mark.setContentsMargins(0, 0, 0, 0)
        icon = step.get("icon")
        if icon:
            pixmap = QPixmap(36, 36)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#8b8f98" '
                   f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{TASK_ICONS[icon]}</svg>')
            QSvgRenderer(QByteArray(svg.encode())).render(painter)
            painter.end()
            pixmap.setDevicePixelRatio(2)
            picture = QLabel()
            picture.setPixmap(pixmap)
            mark.addWidget(picture, 0, Qt.AlignmentFlag.AlignCenter)
        else:
            rule = QFrame()
            rule.setObjectName("TaskLine")
            rule.setFixedWidth(2)
            mark.addWidget(rule, 0, Qt.AlignmentFlag.AlignHCenter)
        line.addWidget(holder)
        column = QVBoxLayout()
        column.setContentsMargins(0, 9, 0, 9)
        column.setSpacing(2)
        for value, name in ((step.get("text"), "TaskText"), (step.get("detail"), "TaskTarget")):
            if value and value != ".":
                label = QLabel(value)
                label.setObjectName(name)
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                column.addWidget(label)
        line.addLayout(column, 1)
        return row

    def refresh(self) -> None:
        first = max(0, len(self.rows) - 3)
        for index, row in enumerate(self.rows):
            visible = self.expanded or (self.running and index >= first)
            row.setVisible(visible)
            faded = not self.expanded and self.running and index == first and len(self.rows) > 2
            if faded:
                effect = QGraphicsOpacityEffect(row)
                effect.setOpacity(0.4)
                row.setGraphicsEffect(effect)
            else:
                row.setGraphicsEffect(None)
        self.update_head()

    def finish(self, title: str, failed: str = "") -> None:
        self.add({"icon": "fail" if failed else "done", "text": failed or "완료"})
        self.running, self.title = False, title
        self.timer.stop()
        self.refresh()

    def restore(self, title: str, steps: list[dict]) -> None:
        for step in steps:
            self.add(step)
        self.running, self.title = False, title
        self.timer.stop()
        self.refresh()


QSS = """
QWidget{background:@bg;color:@text;font-size:10.5pt;}
QLabel,QCheckBox{background:transparent;}
QFrame#Composer{background:@surface;border:1px solid @border;border-radius:26px;}
QFrame#Composer QLineEdit{background:transparent;border:0;padding:6px 8px;font-size:11pt;}
QFrame#BubbleUser{background:@userbg;border-radius:18px;}
QFrame#BubbleUser QLabel{color:#ffffff;}
QPushButton{background:@surface2;border:0;border-radius:12px;padding:8px 14px;}
QPushButton:hover{background:@hover;}
QPushButton#Primary,QPushButton#Send{background:@accent;color:@onAccent;font-weight:600;}
QPushButton#Send{min-width:36px;max-width:36px;min-height:36px;border-radius:18px;padding:0;font-size:13pt;}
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
