"""Main-window plan view. Cache small layouts once, never read files in paintEvent."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ui.i18n import tr

DETAIL_LIMIT = 10_000
BOX_LIMIT = 2_000

# Same group order and colors in XY and 3D, in both themes.
GROUP_COLORS = ("#5d9cf1", "#24b59e", "#ef9b49", "#ac86ed", "#e97591",
                "#37b6da", "#9cb94c", "#d28551", "#d478cc", "#8796ad")


def draw_mark(painter, center, spacing):
    painter.setPen(Qt.NoPen)
    for j in range(-1, 2):
        for i in range(-1, 2):
            painter.setBrush(QColor(GROUP_COLORS[1 if i == j == -1 else 2 if i == j == 1 else 0]))
            painter.drawEllipse(center + QPointF(i * spacing, j * spacing), spacing * .34, spacing * .34)


class ArrayMark(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(28, 28)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            draw_mark(painter, QPointF(14, 14), 9)


class PlanView(QWidget):
    """Show projected axes with their diameters, or summarized physical bounds."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(390, 225)
        self.bounds = None
        self.groups = {}
        self.detailed = False
        self.overall_only = False

    def set_layout(self, logic, allow_detail=True):
        data = logic.current_vbumps
        self.bounds = data.bounding_box
        self.groups = {}
        self.detailed = False
        self.overall_only = False
        self.update()
        if self.bounds is None:
            return
        boxes = data.group_bounding_boxes
        if len(boxes) > BOX_LIMIT:
            self.overall_only = True
            return
        self.groups = {gid: boxes[gid] for gid in sorted(boxes)}
        if allow_detail and data.source_count <= DETAIL_LIMIT:
            details = {gid: [] for gid in self.groups}
            try:
                for bump in logic.materialize_current():
                    details[bump.group].append(bump)
            except (OSError, ValueError, KeyError) as exc:
                # Preview is optional. Keep the imported source and its bounds.
                logic.log(tr("Showing group bounds. Preview unavailable ({})", exc))
                return
            self.groups = details
            self.detailed = True

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            self._paint(painter)

    def _paint(self, p):
        dark = self.palette().window().color().lightness() < 128
        ink = QColor("#b9c6d7" if dark else "#485c72")
        edge = QColor("#586d85" if dark else "#93a8c1")
        frame = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor("#394454" if dark else "#d2dce8"), 1))
        p.setBrush(QColor("#191e26" if dark else "#f6f9fd"))
        p.drawRoundedRect(frame, 8, 8)
        p.setPen(QPen(QColor("#303c4b" if dark else "#d3deed"), 1.6))
        for x in range(self.width() // 2 % 24 + 12, self.width() - 5, 24):
            for y in range(self.height() // 2 % 24 + 12, self.height() - 5, 24):
                p.drawPoint(x, y)

        if self.bounds is None:
            center = frame.center()
            draw_mark(p, center - QPointF(0, 34), 16)
            font = p.font()
            title = p.font()
            title.setBold(True)
            title.setPointSizeF(font.pointSizeF() + 2)
            p.setFont(title)
            p.setPen(self.palette().windowText().color())
            p.drawText(frame.translated(0, 14), Qt.AlignCenter, tr("No layout yet"))
            p.setFont(font)
            p.setPen(ink)
            p.drawText(frame.translated(0, 40), Qt.AlignCenter, tr("Import data or create a grid to start."))
            return

        (x0, y0, _), (x1, y1, _) = self.bounds
        metrics = p.fontMetrics()
        y_width = max(metrics.horizontalAdvance(f"{v:.9g}") for v in (y0, y1))
        area = frame.adjusted(max(60, y_width + 20), 38, -42, -76)
        sx, sy = x1 - x0, y1 - y0
        scale = min(area.width() / max(sx, 1e-100), area.height() / max(sy, 1e-100))

        def xy(x, y):
            return QPointF(area.center().x() + ((x - x0) - sx / 2) * scale,
                           area.center().y() - ((y - y0) - sy / 2) * scale)

        rect = QRectF(xy(x0, y1), xy(x1, y0))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(edge, 1, Qt.DashLine))
        p.drawRect(rect)
        p.setPen(ink)
        p.drawText(16, 24, "↑ Y")
        p.drawText(self.width() - 42, self.height() - 15, "X →")
        # Only label both ends when their screen positions are far enough apart.
        y_ticks = [(y1, rect.top())]
        if rect.height() > metrics.height():
            y_ticks.append((y0, rect.bottom()))
        for value, y in y_ticks:
            p.drawText(QRectF(4, y - 12, rect.left() - 14, 24), Qt.AlignRight | Qt.AlignVCenter, f"{value:.9g}")
        label_width = max(metrics.horizontalAdvance(f"{v:.9g}") for v in (x0, x1)) + 10
        x_ticks = [(x0, rect.left())]
        if rect.width() > label_width:
            x_ticks.append((x1, rect.right()))
        for value, x in x_ticks:
            left = min(max(4, x - label_width / 2), self.width() - label_width - 4)
            p.drawText(QRectF(left, rect.bottom() + 4, label_width, 24), Qt.AlignCenter, f"{value:.9g}")

        baseline = self.height() - 15
        legend_x = 18
        for i, (gid, items) in enumerate(self.groups.items()):
            color = QColor(GROUP_COLORS[i % len(GROUP_COLORS)])
            fill = QColor(color)
            fill.setAlpha(85 if self.detailed else 40)
            p.setPen(QPen(color, 1.1))
            p.setBrush(fill)
            if self.detailed:
                for b in items:
                    pos = xy(b.x0, b.y0)
                    radius = max(.7, b.D * scale / 2)
                    if b.x0 == b.x1 and b.y0 == b.y1:
                        p.drawEllipse(pos, radius, radius)
                    else:
                        p.setPen(QPen(color, 2 * radius, Qt.SolidLine, Qt.RoundCap))
                        p.drawLine(pos, xy(b.x1, b.y1))
                        p.setPen(QPen(color, 1.1))
            else:
                low, high = items
                p.drawRect(QRectF(xy(low[0], high[1]), xy(high[0], low[1])))
            if legend_x is None:
                continue
            label = tr("Group {}", gid)
            width = metrics.horizontalAdvance(label) + 28
            p.setPen(ink)
            if legend_x + width > self.width() - 95:
                p.drawText(legend_x, baseline, f"+{len(self.groups) - i:,}")
                legend_x = None
            else:
                p.drawText(legend_x + 12, baseline, label)
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawEllipse(QPointF(legend_x + 3, baseline - 4), 4, 4)
                legend_x += width
