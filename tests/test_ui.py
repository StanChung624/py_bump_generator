import os
import tempfile
import time
import unittest
from concurrent.futures import CancelledError
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import qdarktheme
from PySide6.QtCore import QEvent, QSettings, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox

from VBump.Basic import VBump, to_hdf5
from ui.dialogs import ModifyDialogResult, MoveDialogResult, request_move_parameters
from ui.i18n import set_language
from ui.logic import VBumpLogic
from ui.main_window import VBumpUI
from ui.patterns import ArrayDialog, GridDialog
from ui.streaming import run_task


class UITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.owns_app = QApplication.instance() is None
        cls.app = QApplication([]) if cls.owns_app else QApplication.instance()
        cls.app.setStyleSheet(qdarktheme.load_stylesheet("dark"))

    @classmethod
    def tearDownClass(cls):
        if cls.owns_app:
            cls.app.shutdown()
        cls.app = None

    def dispose_window(self, window):
        # These tests run nested dialogs, but no outer app.exec() to drain
        # deferred deletes. Release the detached Matplotlib canvas as well.
        canvas = window.canvas
        window.close()
        canvas.deleteLater()
        window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.settings = QSettings(str(self.root / "test.ini"), QSettings.IniFormat)
        self.logic = VBumpLogic(self.root, lambda _: None)
        self.window = VBumpUI(self.logic, self.settings)
        self.logic.log = self.window.log
        self.window.show()
        self.addCleanup(set_language, "en")
        self.addCleanup(self.dispose_window, self.window)
        self.errors = []

    def open_dialog(self, action, edit):
        def check():
            dialog = self.app.activeModalWidget()
            try:
                edit(dialog)
            except Exception as exc:
                self.errors.append(exc)
                if dialog:
                    dialog.reject()

        with patch.object(QMessageBox, "critical", side_effect=lambda *a: self.errors.append(a[-1])):
            QTimer.singleShot(10, check)
            action()
        self.assertEqual(self.errors, [])

    def test_grid_array_language_and_persistence(self):
        self.assertFalse(self.window.btn_array.isEnabled())
        self.window.lang_zh.click()
        self.assertEqual(self.window.btn_create_count.text(), "依數量建立格點")

        def grid(d):
            self.assertIsInstance(d, GridDialog)
            self.assertEqual(d.reference.currentText(), "凸塊中心")
            d.reference.setCurrentIndex(1)
            d.spacing[0].setText("4")
            d.spacing[1].setText("2")
            self.assertEqual(d.cells[1][1].text(), "5")
            self.assertEqual(d.cells[2][2].text(), "95")
            d.create.click()

        self.open_dialog(self.window.btn_create_count.click, grid)
        self.assertEqual(self.logic.current_source_count(), 8)
        self.assertTrue(self.window.btn_array.isEnabled())
        self.assertIn("版圖外框", self.window.workspace_status.text())

        def array(d):
            self.assertIsInstance(d, ArrayDialog)
            self.assertFalse(d.pitches[1].isEnabled())
            d.counts[0].setText("1")
            self.assertIn("欄數", d.notice.text())
            self.assertFalse(d.create.isEnabled())
            d.counts[1].setText("3")
            d.pitches[1].setText("-125")
            self.assertTrue(d.create.isEnabled())
            self.assertIn("24", d.summary.text())
            d.create.click()

        self.open_dialog(self.window.btn_array.click, array)
        self.assertEqual(self.logic.current_source_count(), 24)
        self.assertEqual(self.logic.current_vbumps.bounding_box[0], (0, -250, 0))
        path = self.logic.layout
        self.window.lang_en.click()
        self.assertEqual(self.window.btn_array.text(), "Rectangular Array…")
        self.assertIn("24 bumps", self.window.workspace_status.text())
        self.assertIs(self.logic.layout, path)
        self.assertEqual(self.window.windowTitle(), "Virtual Bump CSV Generator (GUI)")
        self.window.lang_zh.click()
        self.settings.sync()
        other = VBumpUI(self.logic, QSettings(str(self.root / "test.ini"), QSettings.IniFormat))
        self.addCleanup(self.dispose_window, other)
        self.assertEqual(other.btn_array.text(), "矩形陣列…")

    def test_localized_dialog_validation_and_cancel(self):
        self.window.lang_zh.click()

        def verify(d):
            self.assertIsInstance(d, GridDialog)
            d.reference.setCurrentIndex(1)
            d.diameter.setText("101")
            self.assertFalse(d.create.isEnabled())
            self.assertIn("外框", d.notice.text())
            d.diameter.setText("10")
            d.spacing[0].setText("20")
            self.assertEqual(d.cells[5][1].text(), "10")
            self.assertFalse(d.grab().isNull())
            d.reject()

        self.open_dialog(self.window.btn_create_pitch.click, verify)
        self.assertIsNone(self.logic.layout)

        def move(d):
            self.assertIsInstance(d, QDialog)
            self.assertIn("基準點 (X, Y, Z)", [l.text() for l in d.findChildren(QLabel)])
            d.reject()

        self.open_dialog(lambda: request_move_parameters(self.window), move)

    def test_worker_cancel_closes_safely(self):
        def task(report):
            for _ in range(100):
                time.sleep(.005)
                report("Reading layout  1 / 10")
        QTimer.singleShot(65, lambda: self.app.activeModalWidget().reject())
        with self.assertRaises(CancelledError):
            run_task(self.window, "Read Layout", task)

    def test_automatic_plan_view_and_plot_switch(self):
        from VBump.Array import ArraySpec
        from VBump.CreateRectangularArea import resolve_grid
        from VBump.Layout import Edit, Layout
        from ui.dialogs import SubstrateDialogResult
        from ui.workspace import GROUP_COLORS

        w = self.window
        self.assertFalse(w.btn_plot.isEnabled())
        self.assertFalse(w.btn_save.isEnabled())
        grid = resolve_grid((0, 0), (100, 60), 12, 10, 6, by_count=False, outer_edges=True)
        layout = Layout.grid(grid, 1, 0, 5).array(ArraySpec(3, 2, 110, -75, new_groups=True))
        w._activate(layout, "")
        self.assertIs(w.views.currentWidget(), w.plan)
        self.assertTrue(w.plan.detailed)
        self.assertEqual(w.plan.bounds, ((0, -75, 0), (310, 56, 5)))
        self.assertEqual([len(group) for group in w.plan.groups.values()], [48] * 6)
        self.assertTrue(w.btn_plot.isEnabled())
        self.assertTrue(w.btn_save.isEnabled())
        w.lang_zh.click()
        self.assertIn("6 個群組", w.workspace_status.text())
        w.log_toggle.click()
        self.assertTrue(w.log_view.isHidden())
        with (patch.object(self.logic, "materialize_current", side_effect=AssertionError),
              patch("ui.main_window.request_substrate_box",
                    return_value=SubstrateDialogResult((-5, -80, 0), (320, 65, -3))) as box):
            w.btn_plot.click()
            self.assertIs(w.views.currentWidget(), w.canvas)
            self.assertEqual(w.figure.axes[0].get_legend().get_lines()[1].get_color(), GROUP_COLORS[0])
            w.btn_view_front.click()
            w.btn_toggle_theme.click()
            w.lang_en.click()
            self.assertTrue(w.log_view.isHidden())
            self.assertFalse(w.grab().isNull())
            w.btn_toggle_theme.click()
            box.assert_called_once()
        w._activate(layout.edit(Edit(group=1, delete=True)), "")
        self.assertEqual(w.figure.axes[0].azim, -90)
        self.assertEqual(w.figure.axes[0].elev, 0)
        w.btn_plan.click()
        self.assertIs(w.views.currentWidget(), w.plan)
        self.assertNotIn(1, w.plan.groups)
        self.assertFalse(w.grab().isNull())
        w.log_toggle.click()
        self.assertTrue(w.log_view.isVisible())

    def test_plan_view_uses_only_bounds_for_large_workspaces(self):
        from VBump.CreateRectangularArea import resolve_grid
        from VBump.Layout import Edit, Layout

        grid = resolve_grid((0, 0), (9999, 9999), 10000, 10000, .5, by_count=True)
        large = Layout.grid(grid, 1, 0, 5)
        single = Layout.grid(resolve_grid((1, 1), (1, 1), 1, 1, 1, by_count=True), 2, 0, 5)
        combined = large.append(single)
        with patch.object(self.logic, "materialize_current", side_effect=AssertionError):
            w = self.window
            w._activate(combined, "")
            w.resize(920, 610)
            w.lang_zh.click()
            self.assertIn("群組外框", w.preview_title.text())
            self.assertFalse(w.plan.detailed)
            self.assertEqual(len(w.plan.groups), 2)
            self.assertFalse(w.grab().isNull())
            w._activate(combined.edit(Edit(group=1, delete=True)), "")
            self.assertFalse(w.plan.detailed)
            self.assertEqual(len(w.plan.groups), 1)
            w._activate(combined.edit(Edit(delete=True)), "")
            self.assertIsNone(w.plan.bounds)
            self.assertFalse(w.btn_plot.isEnabled())
            self.assertFalse(w.btn_vtp.isEnabled())
            self.assertFalse(w.grab().isNull())

    def test_existing_edits_and_duplicate_order(self):
        path = self.logic.next_proxy_path("source")
        a, b = VBump(0, 0, 0, 3, 4, 0, 1, 8), VBump(4, 1, 0, 4, 1, 0, 2, 5)
        to_hdf5(path, [a, b], log_callback=lambda _: None)
        self.window._replace_proxy(path, "")
        with patch("ui.main_window.request_modify_value", return_value=ModifyDialogResult(5, 3)):
            self.window.modify_diameter()
        with patch("ui.main_window.request_modify_value", return_value=ModifyDialogResult(None, 10)):
            self.window.modify_height()
        a.x1, a.y1, b.D = 6, 8, 3
        move = MoveDialogResult(None, (1, 1, 1), (2, 3, 4), True, None, None)
        with patch("ui.main_window.request_move_parameters", return_value=move):
            self.window.move_bumps()
        a2, b2 = a + (1, 2, 3), b + (1, 2, 3)
        a2.group, b2.group = 9, 10
        self.assertEqual(self.logic.materialize_current(), [a, a2, b, b2])
        with patch("PySide6.QtWidgets.QInputDialog.getInt", return_value=(9, True)):
            self.window.delete_group()
        self.assertEqual(self.logic.materialize_current(), [a, b, b2])

    def test_plot_both_detail_levels_and_switch_language_in_place(self):
        from ui.dialogs import SubstrateDialogResult
        from VBump.CreateRectangularArea import resolve_grid

        for nx in (10, 101):
            layout = resolve_grid((0, 0), (100, 100), nx, 100, .1, by_count=True)
            path = self.logic.grid_proxy(layout, nx, 0, 1, lambda _: None)
            self.window._replace_proxy(path, "")
            box = SubstrateDialogResult((-1, -1, 0), (101, 101, -1))
            with patch("ui.main_window.request_substrate_box", return_value=box):
                self.window.plot_aabb()
            axes = self.window.figure.axes[0]
            self.assertGreater(len(axes.collections), 1)
            axes.view_init(44, -55)
            self.window.lang_zh.click()
            self.window.lang_en.click()
            self.assertIs(self.window.figure.axes[0], axes)
            self.assertEqual((axes.elev, axes.azim), (44, -55))
            self.assertEqual(axes.get_legend().get_title().get_text(), "Legend")

    def test_export_actions_and_paraview_help(self):
        from VBump.CreateRectangularArea import resolve_grid
        from VBump.Layout import Layout

        grid = resolve_grid((0, 0), (5, 10), 2, 3, .1, by_count=True)
        self.window._activate(Layout.grid(grid, 5, 1, 2), "")
        self.assertEqual(list(self.root.glob("*.h5")), [])
        for lang, status, free in [(self.window.lang_zh, "不支援", "免費"),
                                   (self.window.lang_en, "Unsupported", "free")]:
            lang.click()
            for button in (self.window.btn_weldline, self.window.btn_airtrap):
                self.assertFalse(button.isEnabled())
                self.assertIn(status, button.text())
            self.assertIn(free, self.window.btn_paraview.text())
            self.assertIn("Apply", self.window.vtp_hint.text())
        with patch("ui.main_window.QDesktopServices.openUrl", return_value=True) as browser:
            self.window.btn_paraview.click()
            self.assertEqual(browser.call_args.args[0].toString(), "https://www.paraview.org/download/")
            out = self.root / "layout.vtp"
            with (patch("ui.main_window.QFileDialog.getSaveFileName", return_value=(str(out), "")),
                  patch.object(self.logic, "materialize_current", side_effect=AssertionError)):
                self.window.btn_vtp.click()
            self.assertIn(b'NumberOfLines="6"', out.read_bytes())
            browser.assert_called_once()
            self.assertIn("ParaView", self.window.log_view.toPlainText())
