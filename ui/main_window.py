from __future__ import annotations

from concurrent.futures import CancelledError
from pathlib import Path
from typing import Tuple

import h5py
from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib import font_manager

from ui.i18n import set_language, tr
from ui.patterns import ArrayDialog, GridDialog
from ui.streaming import run_task
from VBump.Layout import Edit, Layout
from VBump.VBumpPlot import plot_vbumps, plot_vbumps_aabb
from ui.dialogs import (
    request_modify_value,
    request_move_parameters,
    request_substrate_box,
    request_dxf_import_parameters,
)
from ui.logic import VBumpLogic
from ui.workspace import ArrayMark, DETAIL_LIMIT, GROUP_COLORS, PlanView

PARAVIEW_URL = "https://www.paraview.org/download/"


class VBumpUI(QMainWindow):
    def __init__(self, logic: VBumpLogic, settings=None):
        super().__init__()
        self.logic = logic
        self.settings = settings if settings is not None else QSettings("VBump", "Generator")
        self._labels = []
        self.setWindowTitle("Virtual Bump CSV Generator (GUI)")
        self.setMinimumSize(920, 610)
        self.resize(1090, 740)
        self.substrate_p0: Tuple[float, float, float] | None = None
        self.substrate_p1: Tuple[float, float, float] | None = None
        self.is_dark_mode = True
        self._large_source = self.logic.current_source_count() > DETAIL_LIMIT
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(20, 15, 20, 16)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(9)
        header.addWidget(ArrayMark())
        title = QLabel("VBump Generator")
        title.setObjectName("brand")
        header.addWidget(title)
        header.addStretch()
        self.languages = QButtonGroup(self)
        self.lang_zh = QPushButton("繁中")
        self.lang_en = QPushButton("EN")
        for button, code in ((self.lang_zh, "zh_TW"), (self.lang_en, "en")):
            button.setCheckable(True)
            button.setFixedWidth(54)
            button.clicked.connect(lambda checked, lang=code: self._set_language(lang))
            self.languages.addButton(button)
            header.addWidget(button)
        self.btn_toggle_theme = QPushButton()
        header.addWidget(self.btn_toggle_theme)
        layout.addLayout(header)
        layout.addWidget(self._line())
        body = QHBoxLayout()
        body.setSpacing(18)
        layout.addLayout(body, 1)
        self._build_tools(body)
        body.addWidget(self._line(vertical=True))
        self._build_preview(body)

        self.btn_toggle_theme.clicked.connect(self.toggle_theme)
        self.btn_load.clicked.connect(self.load_csv)
        self.btn_save.clicked.connect(self.save_csv)
        self.btn_create_pitch.clicked.connect(self.create_pitch)
        self.btn_create_count.clicked.connect(self.create_count)
        self.btn_array.clicked.connect(self.create_array)
        self.btn_modify_diam.clicked.connect(self.modify_diameter)
        self.btn_modify_height.clicked.connect(self.modify_height)
        self.btn_move.clicked.connect(self.move_bumps)
        self.btn_delete_group.clicked.connect(self.delete_group)
        self.btn_paraview.clicked.connect(self.open_paraview_download)
        self.btn_vtp.clicked.connect(self.export_vtp)
        self.btn_plot.clicked.connect(self.plot_aabb)

        self._style_workspace()
        self.plan.set_layout(logic)
        self._set_language(self.settings.value("language", "en"), remember=False)
        self.log(tr("Workspace ready."))

    @staticmethod
    def _line(vertical=False):
        line = QFrame()
        line.setObjectName("divider")
        if vertical:
            line.setFixedWidth(1)
        else:
            line.setFixedHeight(1)
        return line

    def _build_tools(self, body):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFixedWidth(286)
        tools = QWidget()
        scroll.setWidget(tools)
        body.addWidget(scroll)
        panel = QVBoxLayout(tools)
        panel.setContentsMargins(0, 0, 4, 0)
        panel.setSpacing(15)

        def section(title):
            if panel.count():
                panel.addWidget(self._line())
            grid = QGridLayout()
            grid.setSpacing(8)
            heading = self._label(QLabel, title)
            heading.setObjectName("heading")
            grid.addWidget(heading, 0, 0, 1, 2)
            for column in range(2):
                grid.setColumnStretch(column, 1)
            panel.addLayout(grid)
            return grid

        def action(text, row, col=0, span=1):
            button = self._label(QPushButton, text)
            button.setMinimumHeight(30)
            grid.addWidget(button, row, col, 1, span)
            return button

        grid = section("Workspace")
        self.btn_load = action("Import Data", 1)
        self.btn_save = action("Save Data", 1, 1)
        grid = section("Pattern Generation")
        self.btn_create_pitch = action("Grid by Pitch", 1)
        self.btn_create_count = action("Grid by Count", 1, 1)
        self.btn_array = action("Rectangular Array…", 2, span=2)
        self.btn_array.setObjectName("array")
        grid = section("Edit & Transform")
        self.btn_modify_diam = action("Edit Diameter", 1)
        self.btn_modify_height = action("Edit Height", 1, 1)
        self.btn_move = action("Move/Duplicate", 2)
        self.btn_delete_group = action("Delete Group", 2, 1)
        grid = section("Export")
        self.btn_vtp = action("Export VTP", 1, span=2)
        self.btn_paraview = action("Download ParaView (free) ↗", 2, span=2)
        self.btn_paraview.setObjectName("download")
        self.vtp_hint = self._label(QLabel, "In ParaView, choose File → Open, select the .vtp file, then click Apply.")
        self.vtp_hint.setWordWrap(True)
        self.vtp_hint.setObjectName("hint")
        grid.addWidget(self.vtp_hint, 3, 0, 1, 2)
        self.btn_weldline = action("Weldline (WDL) · Unsupported", 4, span=2)
        self.btn_airtrap = action("Airtrap (WDL) · Unsupported", 5, span=2)
        for button in (self.btn_weldline, self.btn_airtrap):
            button.setEnabled(False)
            button.setMinimumHeight(20)
            button.setObjectName("unsupported")
        panel.addStretch()

    def _build_preview(self, body):
        preview = QVBoxLayout()
        preview.setSpacing(10)
        body.addLayout(preview, 1)
        self.workspace_status = QLabel()
        self.workspace_status.setWordWrap(True)
        preview.addWidget(self.workspace_status)
        toolbar = QHBoxLayout()
        self.preview_title = QLabel()
        self.preview_title.setObjectName("heading")
        toolbar.addWidget(self.preview_title)
        toolbar.addStretch()
        self.btn_plan = self._label(QPushButton, "XY Preview")
        self.btn_plot = self._label(QPushButton, "Render 3D Plot")
        self.btn_plan.clicked.connect(lambda: self._show_preview(False))
        toolbar.addWidget(self.btn_plan)
        toolbar.addWidget(self.btn_plot)
        preview.addLayout(toolbar)
        self.views = QStackedWidget()
        self.plan = PlanView()
        self.figure = Figure(figsize=(6, 4))
        self.canvas = FigureCanvas(self.figure)
        self.views.addWidget(self.plan)
        self.views.addWidget(self.canvas)
        preview.addWidget(self.views, 1)

        self.view_buttons = QWidget()
        controls = QHBoxLayout(self.view_buttons)
        controls.setContentsMargins(0, 0, 0, 0)

        def camera(text, elev, azim):
            button = self._label(QPushButton, text)
            button.clicked.connect(lambda: self._set_camera(elev, azim))
            controls.addWidget(button, 1)
            return button

        self.btn_view_top = camera("Top (XY)", 90, -90)
        self.btn_view_front = camera("Front (XZ)", 0, -90)
        self.btn_view_right = camera("Side (YZ)", 0, 0)
        self.btn_view_default = camera("Isometric", 30, -60)
        preview.addWidget(self.view_buttons)
        self.view_buttons.hide()
        self.log_toggle = QPushButton()
        self.log_toggle.setObjectName("logToggle")
        self.log_toggle.setCheckable(True)
        self.log_toggle.setChecked(True)
        self.log_toggle.toggled.connect(self._show_log)
        preview.addWidget(self.log_toggle, 0, Qt.AlignLeft)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(102)
        preview.addWidget(self.log_view)

    def _set_camera(self, elev, azim):
        if self.figure.axes:
            self.figure.axes[0].view_init(elev=elev, azim=azim)
            self.canvas.draw_idle()

    def _show_log(self, visible):
        self.log_toggle.setText(("▾  " if visible else "▸  ") + tr("Log Output"))
        self.log_view.setVisible(visible)

    def _show_preview(self, three_d):
        self.views.setCurrentWidget(self.canvas if three_d else self.plan)
        self.view_buttons.setVisible(three_d)
        self.btn_plan.setVisible(three_d)
        if three_d:
            title = "3D Preview" if self.logic.current_source_count() <= DETAIL_LIMIT else "3D · Group bounds"
        elif self.plan.overall_only:
            title = "XY · Outer bounds"
        elif self.plan.bounds and not self.plan.detailed:
            title = "XY · Group bounds"
        else:
            title = "XY Preview"
        self.preview_title.setText(tr(title))
        self.plan.update()

    def _style_workspace(self):
        line, muted, surface = (("#3c414a", "#a9b4c4", "#191e26") if self.is_dark_mode
                                else ("#d9dfe8", "#536478", "#f6f9fd"))
        self.centralWidget().setStyleSheet(f"""
            QLabel#brand {{font-size: 19px; font-weight: bold}}
            QLabel#heading, QPushButton#logToggle {{font-size: 14px; font-weight: bold}}
            QLabel#hint {{color: {muted}; padding-bottom: 4px}}
            QFrame#divider {{background-color: {line}; border: 0}}
            QPushButton#array:enabled {{background: #89b5ff; border: 1px solid #89b5ff; color: #122745; font-weight: bold}}
            QPushButton#array:hover:enabled {{background: #a2c5ff}}
            QPushButton#array:pressed:enabled {{background: #70a3f6}}
            QPushButton#logToggle, QPushButton#download, QPushButton#unsupported {{
                border: 0; text-align: left; padding: 2px; background: transparent
            }}
            QPushButton#unsupported {{color: {muted}}}
            QPushButton#download:hover, QPushButton#logToggle:hover {{text-decoration: underline}}
            QTextEdit {{background: {surface}; border: 1px solid {line}; padding: 6px; border-radius: 6px}}
        """)

    def _label(self, widget_type, source):
        widget = widget_type()
        self._labels.append((widget.setText, source))
        return widget

    def _set_language(self, language, remember=True):
        language = "zh_TW" if language == "zh_TW" else "en"
        set_language(language)
        if remember:
            self.settings.setValue("language", language)
        (self.lang_zh if language == "zh_TW" else self.lang_en).setChecked(True)
        for setter, source in self._labels:
            setter(tr(source))
        self.btn_array.setToolTip(tr("Repeat existing bumps. Import data or create a grid first."))
        self._update_theme_button()
        self._update_status()
        self._show_log(self.log_toggle.isChecked())
        self._show_preview(self.views.currentWidget() is self.canvas)
        if self.figure.axes:
            self._translate_legend()
            self.canvas.draw_idle()

    def _translate_legend(self):
        legend = self.figure.axes[0].get_legend()
        if legend is None:
            return
        # Matplotlib has its own font selection, independent of Qt.
        families = {font.name for font in font_manager.fontManager.ttflist}
        candidates = ("PingFang TC", "Microsoft JhengHei", "Noto Sans CJK TC", "Heiti TC", "Arial Unicode MS")
        family = next((name for name in candidates if name in families), None)
        if not family:
            return
        legend.get_title().set_fontfamily(family)
        legend.get_title().set_text(tr("Legend"))
        for label in legend.get_texts():
            label.set_fontfamily(family)
            if label.get_gid() is None:
                label.set_gid(label.get_text())
            source = label.get_gid()
            label.set_text(tr("Group {}", source[6:]) if source.startswith("Group ") else tr(source))

    def _update_theme_button(self):
        self.btn_toggle_theme.setText(tr("Light mode") if self.is_dark_mode else tr("Dark mode"))

    def _style_plot(self):
        ax = self.figure.axes[0]
        bg, fg, grid = (("#191e26", "#c7d1df", "#394657") if self.is_dark_mode
                        else ("#f6f9fd", "#36485d", "#cdd9e8"))
        self.figure.set_facecolor(bg)
        ax.set_facecolor(bg)
        ax.tick_params(colors=fg, labelsize=8)
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis.set_pane_color(bg)
            axis.label.set_color(fg)
            axis.line.set_color(grid)
            axis.get_offset_text().set_color(fg)
            axis._axinfo["grid"]["color"] = grid
        legend = ax.get_legend()
        if legend:
            legend.get_frame().set_facecolor(bg)
            legend.get_frame().set_edgecolor(grid)
            for text in (legend.get_title(), *legend.get_texts()):
                text.set_color(fg)

    def toggle_theme(self):
        import qdarktheme
        
        self.is_dark_mode = not self.is_dark_mode
        theme = "dark" if self.is_dark_mode else "light"
        QApplication.instance().setStyleSheet(qdarktheme.load_stylesheet(theme))
        self._update_theme_button()
        self._style_workspace()
        if self.figure.axes:
            self._style_plot()
            self.canvas.draw_idle()
        self.log(tr("Dark theme enabled.") if self.is_dark_mode else tr("Light theme enabled."))

    def log(self, text):
        if not text:
            return
        self.log_view.append(tr(text))
        self.log_view.moveCursor(QTextCursor.End)

    def _ensure_proxy_loaded(self) -> bool:
        if self.logic.layout is None:
            QMessageBox.warning(self, tr("Warning"), tr("No bumps loaded."))
            return False
        return True

    def _update_status(self):
        n = self.logic.current_source_count()
        for button in (self.btn_array, self.btn_modify_diam, self.btn_modify_height, self.btn_move,
                       self.btn_delete_group, self.btn_vtp, self.btn_save, self.btn_plot):
            button.setEnabled(n > 0)
        text = tr("{:,} bumps", n)
        bounds = self.logic.current_vbumps.bounding_box
        if n and bounds:
            groups = len(self.logic.current_vbumps.group_bounding_boxes)
            text += "   ·   " + (tr("1 group") if groups == 1 else tr("{:,} groups", groups))
            (x0, y0, _), (x1, y1, _) = bounds
            text += "      " + tr("Outer bounds (mm)") + f"     X  {x0:.9g} … {x1:.9g}     Y  {y0:.9g} … {y1:.9g}"
        self.workspace_status.setText(text)

    def _activate(self, layout, message, path=None):
        camera = None
        if self.views.currentWidget() is self.canvas and self.figure.axes:
            ax = self.figure.axes[0]
            camera = (ax.elev, ax.azim)
        self.logic.activate(layout, path)
        self.log(message)
        self._update_status()
        # A small result after a large deletion can still replay millions of rows.
        self._large_source = (self._large_source and path is None) or layout.stats.total > DETAIL_LIMIT
        self.plan.set_layout(self.logic, allow_detail=not self._large_source)
        if self.figure.axes:
            self.figure.clear()
        self._show_preview(False)
        if camera and self.plan.detailed:
            self._draw_plot(camera)

    def _replace_proxy(self, path, message):
        self._activate(Layout.from_file(path), message, path)

    def load_csv(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("Select File"),
            "",
            tr("CSV/h5/DXF/VBump Files (*.csv *.CSV *.hdf5 *.h5 *.vbump *.VBUMP *.dxf *.DXF);;All Files (*)"),
        )
        if not path:
            return

        incoming_proxy = None
        new_gid = None
        try:
            if path.lower().endswith(".dxf"):
                layers = self.logic.get_dxf_layers(path)
                dxf_params = request_dxf_import_parameters(self, layers)
                if not dxf_params:
                    return
                incoming_proxy = self.logic.build_proxy_from_dxf(
                    path,
                    dxf_params.group,
                    dxf_params.height,
                    dxf_params.base_z,
                    dxf_params.unit_scale,
                    selected_layers=dxf_params.selected_layers
                )
                self.log(tr("Imported DXF layers – {}", ", ".join(dxf_params.selected_layers)))
            elif h5py.is_hdf5(path):
                incoming_proxy = self.logic.copy_hdf5_to_proxy(path)
                self.log("✅ Loading hdf5 format (proxy copy)")
            else:
                incoming_proxy = run_task(
                    self, tr("Import CSV"), lambda report: self.logic.build_proxy_from_csv(path, report)
                )
                self.log("✅ Loading csv format and converting to proxy hdf5")

            if not path.lower().endswith(".dxf"):
                reply = QMessageBox.question(
                    self, tr("Reassign Group ID"),
                    tr("Do you want to assign a new group ID to the newly loaded bumps?"),
                    QMessageBox.Yes | QMessageBox.No,
                )
                if reply == QMessageBox.Yes:
                    from PySide6.QtWidgets import QInputDialog
                    gid, ok = QInputDialog.getInt(self, tr("New Group ID"), tr("Enter new group ID:"), 1, 1, 9999)
                    if ok:
                        new_gid = gid

            def prepare(report):
                incoming = Layout.from_file(incoming_proxy, report)
                if new_gid is not None:
                    incoming = incoming.edit(Edit(new_group=new_gid), report)
                return self.logic.appended(incoming, report)

            appended = self.logic.layout is not None
            result = run_task(self, tr("Read Layout"), prepare)
            message = "Appended {} ({:,} bumps total)" if appended else "Loaded {} ({:,} bumps)"
            self._activate(result, tr(message, path, result.stats.total),
                           incoming_proxy if not appended and new_gid is None else None)
            incoming_proxy = None  # The workspace now owns this source.
            if new_gid is not None:
                self.log(tr("Assigned imported bumps to group {}.", new_gid))
        except CancelledError:
            self.log(tr("Import cancelled. Workspace unchanged."))
        except Exception as e:
            QMessageBox.critical(self, tr("Error"), tr(str(e)))
        finally:
            if incoming_proxy:
                Path(incoming_proxy).unlink(missing_ok=True)

    def save_csv(self):
        if not self._ensure_proxy_loaded():
            return

        reply = QMessageBox.question(
            self, tr("Save as HDF5?"),
            tr("Save as HDF5? Choose No for CSV."),
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self._export("HDF5", tr("Save HDF5"), tr("HDF5 Files (*.h5 *.hdf5)"), self.logic.save_hdf5)
        else:
            self._export("CSV", tr("Save CSV"), tr("CSV Files (*.csv)"), self.logic.save_csv)

    def _export(self, kind, title, filters, writer):
        path, _ = QFileDialog.getSaveFileName(self, title, "", filters)
        if not path:
            return
        try:
            run_task(self, title, lambda report: writer(path, report))
        except CancelledError:
            self.log(tr("Export cancelled."))
            return
        except Exception as exc:
            QMessageBox.critical(self, title, tr(str(exc)))
            return
        self.log(tr("Exported {} to {}", kind, path))
        if kind == "VTP":
            self.log(self.vtp_hint.text())

    def create_pitch(self):
        self._create_grid(by_count=False)

    def create_count(self):
        self._create_grid(by_count=True)

    def _create_grid(self, by_count):
        dialog = GridDialog(self, by_count)
        if dialog.exec() != QDialog.Accepted:
            return
        params = dialog.parameters
        try:
            source = Layout.grid(params.grid, params.group, params.z, params.height)
            result = run_task(self, tr("Create Grid"), lambda report: self.logic.appended(source, report))
            grid = params.grid
            ref = tr("Outer edges") if params.outer_edges else tr("Bump centers")
            message = tr("Grid added {:,} bumps ({}). Centers ({:.10g}, {:.10g}) → ({:.10g}, {:.10g}) mm.",
                         grid.size, ref, grid.x.first, grid.y.first, grid.x.last, grid.y.last)
            self._activate(result, message)
        except CancelledError:
            self.log(tr("Grid creation cancelled. Workspace unchanged."))
        except Exception as exc:
            QMessageBox.critical(self, tr("Create Grid"), tr(str(exc)))

    def create_array(self):
        if not self._ensure_proxy_loaded():
            return
        try:
            layout = self.logic.require_layout()
            stats = layout.stats
            if not stats.total:
                QMessageBox.warning(self, tr("Rectangular Array"), tr("Load or create bumps first."))
                return
            dialog = ArrayDialog(self, stats)
            if dialog.exec() != QDialog.Accepted:
                return
            spec = dialog.parameters
            result = run_task(self, tr("Create Array"), lambda report: layout.array(spec, report))
            total = result.stats.total
            source = tr("All groups") if spec.group is None else tr("Group {}", spec.group)
            message = tr("Array {} × {}, {}, pitch ({:g}, {:g}) mm. Added {:,} bumps, {:,} total.",
                         spec.columns, spec.rows, source, spec.x_pitch, spec.y_pitch, total - stats.total, total)
            self._activate(result, message)
        except CancelledError:
            self.log(tr("Array cancelled. Workspace unchanged."))
        except Exception as exc:
            QMessageBox.critical(self, tr("Rectangular Array"), tr(str(exc)))

    def _edit(self, edit, describe):
        try:
            layout = self.logic.require_layout()
            result = run_task(self, tr("Edit layout"), lambda report: layout.edit(edit, report))
            self._activate(result, describe(result.stats.total))
        except CancelledError:
            self.log(tr("Edit cancelled. Workspace unchanged."))
        except Exception as exc:
            QMessageBox.critical(self, tr("Error"), tr(str(exc)))

    def modify_diameter(self):
        if not self._ensure_proxy_loaded():
            return
        params = request_modify_value(self, tr("Modify Diameter"), tr("New Diameter:"))
        if params:
            self._edit(Edit(params.group_filter, diameter=params.new_value),
                       lambda n: tr("Diameter set to {} mm ({:,} bumps total).", params.new_value, n))

    def modify_height(self):
        if not self._ensure_proxy_loaded():
            return
        params = request_modify_value(self, tr("Modify Height"), tr("New Height:"))
        if params:
            self._edit(Edit(params.group_filter, height=params.new_value),
                       lambda n: tr("Height set to {} mm ({:,} bumps total).", params.new_value, n))

    def delete_group(self):
        if not self._ensure_proxy_loaded():
            return
        from PySide6.QtWidgets import QInputDialog
        gid, ok = QInputDialog.getInt(self, tr("Delete Group"), tr("Enter group ID to delete:"), 1, -(2**31), 2**31 - 1)
        if ok:
            before = self.logic.current_source_count()
            self._edit(Edit(gid, delete=True), lambda n: tr("Deleted group {} ({:,} bumps removed).", gid, before - n))

    def move_bumps(self):
        if not self._ensure_proxy_loaded():
            return
        params = request_move_parameters(self)
        if not params:
            return
        delta = tuple(t - r for t, r in zip(params.target, params.reference))
        edit = Edit(params.group_filter, diameter=params.new_diameter, delta=delta,
                    duplicate=params.keep_original, new_group=params.new_group)

        def describe(n):
            message = tr("Move/Copy applied ({:,} bumps total).", n)
            if edit.duplicate and edit.group is None and edit.new_group is None:
                ids = edit.targets(self.logic.require_layout().stats).values()
                message += " " + tr("New groups – {}", ", ".join(map(str, ids)))
            return message

        self._edit(edit, describe)

    def open_paraview_download(self):
        if not QDesktopServices.openUrl(QUrl(PARAVIEW_URL)):
            QMessageBox.information(self, "ParaView", tr("Download ParaView for free at {}", PARAVIEW_URL))

    def export_vtp(self):
        if self._ensure_proxy_loaded():
            self._export("VTP", tr("Save VTP"), tr("VTP Files (*.vtp)"), self.logic.save_vtp)

    def plot_aabb(self):
        if self.logic.current_source_count() and self.set_substrate_box():
            self._draw_plot()

    def _draw_plot(self, camera=None):
        self.figure.clear()
        ax = self.figure.add_subplot(111, projection="3d")
        source_count = self.logic.current_source_count()
        
        if source_count <= DETAIL_LIMIT:
            vbumps = ([b for group in self.plan.groups.values() for b in group]
                       if self.plan.detailed else self.logic.materialize_current())
            plot_vbumps(vbumps, self.substrate_p0, self.substrate_p1, ax=ax, palette=GROUP_COLORS)
            self.log(tr("Plotted {:,} bumps.", len(vbumps)))
        else:
            plot_vbumps_aabb(self.logic.current_vbumps, self.substrate_p0, self.substrate_p1, ax=ax, palette=GROUP_COLORS)
            self.log(tr("Showing group bounds for {:,} bumps.", source_count))
            
        if camera:
            ax.view_init(*camera)
        self._translate_legend()
        self._style_plot()
        self._show_preview(True)
        self.canvas.draw_idle()

    def set_substrate_box(self):
        auto_bounds = None
        if self.logic.current_vbumps:
            bounds = self.logic.compute_bounding_box(self.logic.current_vbumps)
            if bounds:
                min_pt, max_pt = bounds
                auto_bounds = (min_pt, (max_pt[0], max_pt[1], max_pt[2] * -1))
        initial = (self.substrate_p0, self.substrate_p1) if self.substrate_p0 and self.substrate_p1 else None
        res = request_substrate_box(self, initial=initial, auto_bounds=auto_bounds)
        if res:
            self.substrate_p0, self.substrate_p1 = res.p0, res.p1
            self.log(tr("Substrate box {} → {}", res.p0, res.p1))
            return True
        return False

    def closeEvent(self, event):
        if hasattr(self, "canvas") and self.canvas:
            self.canvas.setParent(None)
            del self.canvas
        super().closeEvent(event)
