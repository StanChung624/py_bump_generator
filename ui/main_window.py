from __future__ import annotations

from concurrent.futures import CancelledError
from pathlib import Path
from typing import Tuple

import h5py
from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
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

PLOT_MATERIALIZE_FOR_DETAILS = 10_000
PARAVIEW_URL = "https://www.paraview.org/download/"

class VBumpUI(QMainWindow):
    def __init__(self, logic: VBumpLogic, settings=None):
        super().__init__()
        self.logic = logic
        self.settings = settings if settings is not None else QSettings("VBump", "Generator")
        self._labels = []
        self.setWindowTitle("Virtual Bump CSV Generator (GUI)")
        self.setMinimumSize(1000, 700)

        self.substrate_p0: Tuple[float, float, float] | None = None
        self.substrate_p1: Tuple[float, float, float] | None = None
        self.is_dark_mode: bool = True

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(10, 10, 10, 10)
        self.setCentralWidget(central)
        
        top_bar = QHBoxLayout()
        self.workspace_status = QLabel()
        top_bar.addWidget(self.workspace_status)
        top_bar.addStretch()
        self.languages = QButtonGroup(self)
        self.lang_zh = QPushButton("繁中")
        self.lang_en = QPushButton("EN")
        for button, code in ((self.lang_zh, "zh_TW"), (self.lang_en, "en")):
            button.setCheckable(True)
            button.setFixedWidth(54)
            button.clicked.connect(lambda checked, lang=code: self._set_language(lang))
            self.languages.addButton(button)
            top_bar.addWidget(button)
        self.btn_toggle_theme = QPushButton()
        top_bar.addWidget(self.btn_toggle_theme)
        layout.addLayout(top_bar)

        file_box = self._label(QGroupBox, "📂 Workspace")
        flayout = QHBoxLayout(file_box)
        self.btn_load = self._label(QPushButton, "Import Data")
        self.btn_save = self._label(QPushButton, "Save Data")
        flayout.addWidget(self.btn_load)
        flayout.addWidget(self.btn_save)
        layout.addWidget(file_box)

        create_box = self._label(QGroupBox, "📐 Pattern Generation")
        form_create = QHBoxLayout(create_box)
        self.btn_create_pitch = self._label(QPushButton, "Grid by Pitch")
        self.btn_create_count = self._label(QPushButton, "Grid by Count")
        self.btn_array = self._label(QPushButton, "Rectangular Array…")
        for button in (self.btn_create_pitch, self.btn_create_count, self.btn_array):
            form_create.addWidget(button, 1)
        layout.addWidget(create_box)

        mod_box = self._label(QGroupBox, "🔧 Edit && Transform")
        mlayout = QFormLayout(mod_box)
        self.btn_modify_diam = self._label(QPushButton, "Edit Diameter")
        self.btn_modify_height = self._label(QPushButton, "Edit Height")
        self.btn_move = self._label(QPushButton, "Move/Duplicate")
        self.btn_delete_group = self._label(QPushButton, "Delete Group")
        btn_row = QHBoxLayout()
        btn_row.addWidget(self.btn_modify_diam)
        btn_row.addWidget(self.btn_modify_height)
        btn_row.addWidget(self.btn_move)
        btn_row.addWidget(self.btn_delete_group)
        mlayout.addRow(btn_row)
        layout.addWidget(mod_box)

        exp_box = self._label(QGroupBox, "📤 Export Meshes")
        exports = QVBoxLayout(exp_box)
        actions = QHBoxLayout()
        self.btn_vtp = self._label(QPushButton, "Export VTP")
        self.btn_weldline = self._label(QPushButton, "Weldline (WDL) · Unsupported")
        self.btn_airtrap = self._label(QPushButton, "Airtrap (WDL) · Unsupported")
        self.btn_weldline.setEnabled(False)
        self.btn_airtrap.setEnabled(False)
        for button in (self.btn_vtp, self.btn_weldline, self.btn_airtrap):
            actions.addWidget(button, 1)
        exports.addLayout(actions)
        viewer = QHBoxLayout()
        self.btn_paraview = self._label(QPushButton, "Download ParaView (free) ↗")
        self.vtp_hint = self._label(QLabel, "In ParaView, choose File → Open, select the .vtp file, then click Apply.")
        self.vtp_hint.setWordWrap(True)
        viewer.addWidget(self.btn_paraview)
        viewer.addWidget(self.vtp_hint, 1)
        exports.addLayout(viewer)
        layout.addWidget(exp_box)

        layout.addWidget(self._label(QLabel, "🧾 Log Output"))
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)

        self.plot_box = self._label(QGroupBox, "📊 Plot Preview")
        plot_layout = QVBoxLayout(self.plot_box)
        self.figure = Figure(figsize=(6, 4))
        self.canvas = FigureCanvas(self.figure)
        plot_layout.addWidget(self.canvas)

        view_btn_layout = QHBoxLayout()
        self.btn_plot = self._label(QPushButton, "Render 3D Plot")
        self.btn_view_top = self._label(QPushButton, "Top (XY)")
        self.btn_view_front = self._label(QPushButton, "Front (XZ)")
        self.btn_view_right = self._label(QPushButton, "Side (YZ)")
        self.btn_view_default = self._label(QPushButton, "Isometric")
        view_btn_layout.addWidget(self.btn_plot)
        view_btn_layout.addWidget(self.btn_view_top)
        view_btn_layout.addWidget(self.btn_view_front)
        view_btn_layout.addWidget(self.btn_view_right)
        view_btn_layout.addWidget(self.btn_view_default)
        plot_layout.addLayout(view_btn_layout)

        def set_view(elev, azim):
            if not self.figure.axes:
                QMessageBox.information(self, tr("Info"), tr("Please plot something first."))
                return
            ax = self.figure.axes[0]
            ax.view_init(elev=elev, azim=azim)
            self.canvas.draw()

        self.btn_view_top.clicked.connect(lambda: set_view(90, -90))
        self.btn_view_front.clicked.connect(lambda: set_view(0, -90))
        self.btn_view_right.clicked.connect(lambda: set_view(0, 0))
        self.btn_view_default.clicked.connect(lambda: set_view(30, -60))

        bottom_split = QHBoxLayout()
        bottom_split.addWidget(self.log_view, stretch=1)
        bottom_split.addWidget(self.plot_box, stretch=2)
        layout.addLayout(bottom_split, stretch=1)

        # Signal connections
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

        self._set_language(self.settings.value("language", "en"), remember=False)
        self.log("🐢 Virtual Bump Generator (GUI mode) started.")
        self.log("🔁 Proxy mode is enabled for all operations.")

    def _label(self, widget_type, source):
        widget = widget_type()
        setter = widget.setTitle if isinstance(widget, QGroupBox) else widget.setText
        self._labels.append((setter, source))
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
        icon = "☀️" if self.is_dark_mode else "🌙"
        self.btn_toggle_theme.setText(icon + " " + tr("Toggle Theme"))

    def toggle_theme(self):
        import qdarktheme
        
        self.is_dark_mode = not self.is_dark_mode
        theme = "dark" if self.is_dark_mode else "light"
        QApplication.instance().setStyleSheet(qdarktheme.load_stylesheet(theme))
        self._update_theme_button()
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
        self.btn_array.setEnabled(n > 0)
        text = tr("{:,} bumps", n) if n else tr("Import data or create a grid to start.")
        bounds = self.logic.current_vbumps.bounding_box
        if n and bounds:
            (x0, y0, _), (x1, y1, _) = bounds
            text += "     " + tr("Outer bounds (mm)") + f"     X  {x0:.9g} … {x1:.9g}     Y  {y0:.9g} … {y1:.9g}"
        self.workspace_status.setText(text)

    def _activate(self, layout, message, path=None):
        self.logic.activate(layout, path)
        self.log(message)
        self._update_status()
        if self.figure.axes:
            self.figure.clear()
            self.canvas.draw_idle()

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
            if self.substrate_p0 and self.substrate_p1:
                self.plot_aabb()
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
            if self.substrate_p0 and self.substrate_p1:
                self.plot_aabb()
        except CancelledError:
            self.log(tr("Array cancelled. Workspace unchanged."))
        except Exception as exc:
            QMessageBox.critical(self, tr("Rectangular Array"), tr(str(exc)))

    def _edit(self, edit, describe):
        try:
            layout = self.logic.require_layout()
            result = run_task(self, tr("Edit layout"), lambda report: layout.edit(edit, report))
            self._activate(result, describe(result.stats.total))
            if self.substrate_p0 and self.substrate_p1 and result.stats.total:
                self.plot_aabb()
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
        if not self._ensure_proxy_loaded(): return
        if not self.logic.current_source_count() or not self.set_substrate_box(): return

        self.figure.clear()
        ax = self.figure.add_subplot(111, projection="3d")
        source_count = self.logic.current_source_count()
        
        if source_count <= PLOT_MATERIALIZE_FOR_DETAILS:
            vbumps = self.logic.materialize_current()
            plot_vbumps(vbumps, self.substrate_p0, self.substrate_p1, ax=ax)
            self.log(tr("Plotted {:,} bumps.", len(vbumps)))
        else:
            plot_vbumps_aabb(self.logic.current_vbumps, self.substrate_p0, self.substrate_p1, ax=ax)
            self.log(tr("Showing group bounds for {:,} bumps.", source_count))
            
        self._translate_legend()
        self.canvas.draw()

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
