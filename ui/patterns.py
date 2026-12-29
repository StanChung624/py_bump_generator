"""Grid and array dialogs with a live, bounded XY preview."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from ui.i18n import tr
from VBump.Array import ArraySpec
from VBump.CreateRectangularArea import GridLayout, resolve_grid


def _number(value):
    return f"{value:.10g}" if value else "0"


def _samples(n, limit):
    size = min(n, limit)
    return [i * (n - 1) // max(1, size - 1) for i in range(size)]


@dataclass(frozen=True)
class GridParameters:
    grid: GridLayout
    group: int
    z: float
    height: float
    outer_edges: bool


class XYPreview(QWidget):
    """Draw actual XY proportions. A large pattern samples both endpoints."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(350, 192)
        self.pattern = None
        self.box = None

    def show_pattern(self, pattern, box=None):
        self.pattern = pattern
        self.box = box
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        dark = palette.window().color().lightness() < 128
        ink = QColor("#bac3cf" if dark else "#49586c")
        line = QColor("#5e7088" if dark else "#96a5b9")
        first = QColor("#54dbc1" if dark else "#007764")
        last = QColor("#ffb96c" if dark else "#bc5500")
        blue = QColor("#82b5ff" if dark else "#286cca")
        frame = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(line, 0.6))
        painter.setBrush(QColor("#191e26" if dark else "#f6f9fd"))
        painter.drawRoundedRect(frame, 7, 7)
        if self.pattern is None:
            painter.setPen(ink)
            painter.drawText(frame, Qt.AlignCenter, tr("Check the input values"))
            return
        pattern = self.pattern
        grid = isinstance(pattern, GridLayout)
        if grid:
            nx, ny = pattern.x.count, pattern.y.count
            (x0, y0), (x1, y1) = pattern.bounds
            (sx, sy), (ex, ey) = self.box
            x0, y0 = min(x0, sx, ex), min(y0, sy, ey)
            x1, y1 = max(x1, sx, ex), max(y1, sy, ey)
        else:
            nx, ny = pattern.columns, pattern.rows
            (left, bottom), (right, top) = self.box
            dx, dy = (nx - 1) * pattern.x_pitch, (ny - 1) * pattern.y_pitch
            x0, x1 = left + min(0, dx), right + max(0, dx)
            y0, y1 = bottom + min(0, dy), top + max(0, dy)

        area = frame.adjusted(38, 12, -22, -32)
        scale = min(area.width() / max(x1 - x0, 1e-100), area.height() / max(y1 - y0, 1e-100))

        def screen(x, y):
            return QPointF(area.center().x() + ((x - x0) - (x1 - x0) / 2) * scale,
                           area.center().y() - ((y - y0) - (y1 - y0) / 2) * scale)

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(line, 1, Qt.DashLine))
        if grid:
            painter.drawRect(QRectF(screen(sx, sy), screen(ex, ey)).normalized())
        else:
            painter.drawRect(QRectF(screen(x0, y1), screen(x1, y0)))
        limit = 25 if grid else 16
        for ix in _samples(nx, limit):
            for iy in _samples(ny, limit):
                color = first if ix == iy == 0 else last if (ix, iy) == (nx - 1, ny - 1) else blue
                fill = QColor(color)
                fill.setAlpha(46)
                painter.setPen(QPen(color, 1.2))
                painter.setBrush(fill)
                if grid:
                    point = screen(pattern.x.coordinate(ix), pattern.y.coordinate(iy))
                    radius = max(1, pattern.diameter / 2 * scale)
                    painter.drawEllipse(point, radius, radius)
                else:
                    x = left + ix * pattern.x_pitch
                    y = top + iy * pattern.y_pitch
                    rect = QRectF(screen(x, y), screen(x + (right - left), y + (bottom - top))).normalized()
                    painter.drawRect(rect)
                    point = rect.center()
                if color != blue:
                    painter.setBrush(color)
                    painter.drawEllipse(point, 3, 3)
        painter.setPen(ink)
        painter.drawText(12, 20, "↑ Y")
        painter.drawText(self.width() - 38, self.height() - 11, "X →")
        baseline = self.height() - 11
        legend = [(15, first, tr("First") if grid else tr("Original")), (101, last, tr("Last"))]
        if nx == ny == 1:
            legend = [(15, first, tr("Single center"))]
        for x, color, label in legend:
            painter.setPen(color)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(x, baseline - 4), 3, 3)
            painter.drawText(x + 9, baseline, label)
        if nx > limit or ny > limit:
            painter.setPen(ink)
            painter.drawText(172, baseline, tr("Sampled"))


class PatternDialog(QDialog):
    def __init__(self, parent, title, action):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.finished.connect(self.deleteLater)
        self.parameters = None
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)
        body = QHBoxLayout()
        body.setSpacing(24)
        root.addLayout(body)
        left = QVBoxLayout()
        left.setSpacing(10)
        body.addLayout(left, 1)
        heading = QLabel(title)
        font = heading.font()
        font.setPointSizeF(font.pointSizeF() + 3)
        font.setBold(True)
        heading.setFont(font)
        left.addWidget(heading)
        self.form = QGridLayout()
        self.form.setSpacing(9)
        self.form.setColumnMinimumWidth(1, 96)
        self.form.setColumnMinimumWidth(2, 96)
        left.addLayout(self.form)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        left.addWidget(self.hint)
        left.addStretch()
        right = QVBoxLayout()
        body.addLayout(right, 1)
        self.caption = QLabel()
        right.addWidget(self.caption)
        self.preview = XYPreview()
        right.addWidget(self.preview, 1)
        self.metrics = QGridLayout()
        self.metrics.setVerticalSpacing(7)
        self.metrics.setColumnStretch(1, 1)
        self.metrics.setColumnStretch(2, 1)
        self.cells = []
        for i in range(6):
            row = []
            for j in range(3):
                label = QLabel()
                if j:
                    label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if not i:
                    heading_font = label.font()
                    heading_font.setBold(True)
                    label.setFont(heading_font)
                self.metrics.addWidget(label, i, j)
                row.append(label)
            self.cells.append(row)
        right.addLayout(self.metrics)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        dark = self.palette().window().color().lightness() < 128
        self.notice.setStyleSheet("color: " + ("#ffbe7d" if dark else "#a04a00"))
        root.addWidget(self.notice)
        footer = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        footer.addWidget(self.summary, 1)
        cancel = QPushButton(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.create = QPushButton(action)
        self.create.setDefault(True)
        self.create.setMinimumWidth(120)
        self.create.clicked.connect(self.accept)
        footer.addWidget(self.create)
        root.addLayout(footer)
        self.resize(782, 500)

    def accept(self):
        if self.parameters is not None:
            super().accept()

    def pair(self, name, a, b):
        row = self.form.rowCount() if self.form.count() else 0
        edits = (QLineEdit(str(a)), QLineEdit(str(b)))
        self.form.addWidget(QLabel(name), row, 0)
        for col, edit in enumerate(edits, start=1):
            edit.setMinimumWidth(84)
            edit.setAccessibleName(f"{name} {'X' if col == 1 else 'Y'}")
            self.form.addWidget(edit, row, col)
        return edits

    def single(self, name, widget):
        row = self.form.rowCount() if self.form.count() else 0
        self.form.addWidget(QLabel(name), row, 0)
        self.form.addWidget(widget, row, 1, 1, 2)
        widget.setAccessibleName(name)
        return widget

    def watch(self):
        for edit in self.findChildren(QLineEdit):
            edit.textChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.parameters = None
        self.notice.clear()
        try:
            self.update_preview()
        except (ValueError, OverflowError) as exc:
            self.preview.show_pattern(None)
            self.summary.clear()
            for row in self.cells:
                for cell in row:
                    cell.clear()
            self.notice.setText(tr(str(exc)))
        self.notice.setVisible(bool(self.notice.text()))
        self.create.setEnabled(self.parameters is not None)

    def show_size(self, rows, row_bytes):
        if rows >= 1_000_000:
            size = rows * row_bytes / 2**20
            message = tr("{:,.1f} MiB of uncompressed row data. Check the count before creating.", size)
            self.notice.setText(" ".join(filter(None, [self.notice.text(), message])))

    def show_metrics(self, rows):
        for cells, (name, values) in zip(self.cells, [(tr("Position (mm)"), ("X", "Y")), *rows]):
            cells[0].setText(name)
            for label, value in zip(cells[1:], values):
                label.setText(value if isinstance(value, str) else _number(value))
                label.setToolTip(str(value))


def _parse(edit, name, kind=float):
    try:
        value = kind(edit.text())
        if math.isfinite(value):
            return value
    except (ValueError, OverflowError):
        pass
    message = "Enter an integer for {}." if kind == int else "Enter a finite number for {}."
    raise ValueError(tr(message, edit.accessibleName() or name))


class GridDialog(PatternDialog):
    def __init__(self, parent, by_count):
        super().__init__(parent, tr("Grid by Count") if by_count else tr("Grid by Pitch"), tr("Create Grid"))
        self.by_count = by_count
        self.caption.setText(tr("XY preview   ·   Dashed box marks Start and End"))
        self.reference = self.single(tr("Start / end"), QComboBox())
        self.reference.addItems([tr("Bump centers"), tr("Outer edges")])
        self.form.addWidget(QLabel("X"), 1, 1)
        self.form.addWidget(QLabel("Y"), 1, 2)
        self.start = self.pair(tr("Start (mm)"), 0, 0)
        self.end = self.pair(tr("End (mm)"), 100, 100)
        self.spacing = self.pair(tr("Count"), 11, 11) if by_count else self.pair(tr("Pitch (mm)"), 10, 10)
        self.diameter = self.single(tr("Diameter (mm)"), QLineEdit("10"))
        self.group = self.single(tr("Group"), QLineEdit("1"))
        self.z = self.single(tr("Base Z (mm)"), QLineEdit("0"))
        self.height = self.single(tr("Height (mm)"), QLineEdit("5"))
        self.reference.currentIndexChanged.connect(self.refresh)
        self.watch()

    def update_preview(self):
        outer = self.reference.currentIndex() == 1
        self.hint.setText(
            (tr("Centers start half a diameter inside the edges.") if outer else
             tr("The first center is at Start. Each axis runs toward End."))
            + (tr(" A count of 1 uses the first center.") if self.by_count else
               tr(" Pitch stops at the last position that fits. Use 0 for one position."))
        )
        start = tuple(_parse(e, e.accessibleName()) for e in self.start)
        end = tuple(_parse(e, e.accessibleName()) for e in self.end)
        spacing = [_parse(e, e.accessibleName(), int if self.by_count else float) for e in self.spacing]
        diameter = _parse(self.diameter, "diameter")
        if diameter <= 0:
            raise ValueError("Diameter must be greater than zero.")
        group = _parse(self.group, "group", int)
        if not -(2**31) <= group < 2**31:
            raise ValueError(tr("Group must fit in a signed 32-bit integer."))
        z, height = _parse(self.z, "base Z"), _parse(self.height, "height")
        if not math.isfinite(z + height):
            raise ValueError(tr("The end Z coordinate is too large."))
        grid = resolve_grid(start, end, *spacing, diameter, by_count=self.by_count, outer_edges=outer)
        x, y = grid.x, grid.y
        self.preview.show_pattern(grid, (start, end))
        self.show_metrics([
            (tr("First center"), (x.first, y.first)), (tr("Last center"), (x.last, y.last)),
            (tr("Outer min"), grid.bounds[0]), (tr("Outer max"), grid.bounds[1]),
            (tr("Unused span"), (x.remainder, y.remainder)),
        ])
        if any(a.count > 1 and abs(a.step) < diameter and not math.isclose(abs(a.step), diameter, rel_tol=1e-13) for a in (x, y)):
            self.notice.setText(tr("Pitch is smaller than the diameter. Adjacent bumps overlap."))
        total = tr("{:,} bumps", grid.size)
        pitch = tr("Pitch (X, Y)")
        self.summary.setText(f"<b>{x.count:,} × {y.count:,} = {total}</b><br>"
                             f"{pitch}   {_number(abs(x.step))}, {_number(abs(y.step))} mm")
        self.show_size(grid.size, 60)
        self.parameters = GridParameters(grid, group, z, height, outer)


class ArrayDialog(PatternDialog):
    def __init__(self, parent, stats):
        super().__init__(parent, tr("Rectangular Array"), tr("Create Array"))
        self.stats = stats
        self.caption.setText(tr("XY preview   ·   Selected layout bounds per position"))
        self.source = self.single(tr("Source"), QComboBox())
        self.source.addItem(tr("All groups") + "   ·   " + tr("{:,} bumps", stats.total), None)
        for gid in sorted(stats.counts):
            self.source.addItem(tr("Group {}", gid) + "   ·   " + tr("{:,} bumps", stats.counts[gid]), gid)
        self.form.addWidget(QLabel(tr("Columns (X)")), 1, 1)
        self.form.addWidget(QLabel(tr("Rows (Y)")), 1, 2)
        self.counts = self.pair(tr("Count"), 2, 1)
        self.pitches = self.pair(tr("Pitch (mm)"), 0, 0)
        self.new_groups = QCheckBox(tr("New group IDs for each copy"))
        self.form.addWidget(self.new_groups, self.form.rowCount(), 0, 1, 3)
        self.source.currentIndexChanged.connect(self.set_defaults)
        self.new_groups.toggled.connect(self.refresh)
        self.set_defaults()
        self.watch()

    def set_defaults(self):
        gid = self.source.currentData()
        box = self.stats.bounds if gid is None else self.stats.boxes[gid]
        self.box = box[:, :2].copy()
        for edit, span in zip(self.pitches, self.box[1] - self.box[0]):
            if not edit.isModified():
                edit.setText(str(float(span) or 1.0))
        self.refresh()

    def update_preview(self):
        self.hint.setText(
            tr("Counts include the original. Pitch shifts each copy by the same distance. Use a negative pitch to reverse an axis.")
            + "\n\n"
            + (tr("Each source group gets a separate ID at each new position.") if self.new_groups.isChecked()
               else tr("Copies keep their group IDs. Large plots show one box per group."))
        )
        counts = [_parse(e, e.accessibleName(), int) for e in self.counts]
        pitches = []
        for count, edit in zip(counts, self.pitches):
            edit.setEnabled(count != 1)
            pitches.append(0.0 if count == 1 else _parse(edit, edit.accessibleName()))
        spec = ArraySpec(*counts, *pitches, self.source.currentData(), self.new_groups.isChecked())
        total = spec.validate(self.stats)
        self.preview.show_pattern(spec, self.box)
        shift = ((spec.columns - 1) * spec.x_pitch, (spec.rows - 1) * spec.y_pitch)
        size = self.box[1] - self.box[0]
        self.show_metrics([
            (tr("Source size"), size), (tr("First offset"), (0, 0)), (tr("Last offset"), shift),
            (tr("Outer min"), [a + min(0, d) for a, d in zip(self.box[0], shift)]),
            (tr("Outer max"), [b + max(0, d) for b, d in zip(self.box[1], shift)]),
        ])
        warnings = []
        if any(n > 1 and abs(p) < s for n, p, s in zip(counts, pitches, size)):
            warnings.append(tr("Layout bounds overlap. Check the pitch before creating copies."))
        if spec.new_groups:
            new_ids = (spec.placements - 1) * (len(self.stats.counts) if spec.group is None else 1)
            if new_ids > 1000:
                warnings.append(tr("{:,} new groups may slow loading and plotting.", new_ids))
        self.notice.setText(" ".join(warnings))
        copies = spec.placements - 1
        positions = tr("{:,} positions", spec.placements)
        added = tr("1 copy") if copies == 1 else tr("{:,} copies", copies)
        result = tr("+{:,} bumps   ·   {:,} total", total - self.stats.total, total)
        self.summary.setText(f"<b>{positions}   ·   {added}</b><br>{result}")
        self.show_size(total, self.stats.dtype.itemsize)
        self.parameters = spec
