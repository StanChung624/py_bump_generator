"""Modal progress for file operations. All Qt widgets stay on the main thread."""

from __future__ import annotations

from concurrent.futures import CancelledError

from ui.i18n import tr
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QPushButton, QVBoxLayout


class _Worker(QThread):
    progress = Signal(str)

    def __init__(self, task):
        super().__init__()
        self.task = task
        self.result = None
        self.error = None

    def report(self, text):
        if self.isInterruptionRequested():
            raise CancelledError()
        operation, separator, counts = text.partition("  ")
        self.progress.emit(tr(operation) + separator + counts)

    def run(self):
        try:
            self.result = self.task(self.report)
        except Exception as exc:
            self.error = exc


class _Progress(QDialog):
    def __init__(self, parent, title, worker):
        super().__init__(parent)
        self.worker = worker
        self.setWindowTitle(title)
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)
        status = QLabel(title)
        bar = QProgressBar()
        bar.setRange(0, 0)
        self.cancel = QPushButton(tr("Cancel"))
        self.cancel.clicked.connect(self.reject)
        layout.addWidget(status)
        layout.addWidget(bar)
        layout.addWidget(self.cancel)
        worker.progress.connect(status.setText)
        worker.finished.connect(self.accept)

    def reject(self):
        # Keep the workspace locked until the writer has closed its files.
        self.worker.requestInterruption()
        self.cancel.setEnabled(False)
        self.cancel.setText(tr("Cancelling…"))


def run_task(parent, title, task):
    worker = _Worker(task)
    dialog = _Progress(parent, title, worker)
    worker.start()
    # Avoid flashing a dialog for small inputs that are ready in one frame.
    if not worker.wait(30):
        dialog.exec()
        worker.wait()
    dialog.deleteLater()
    if worker.error is not None:
        raise worker.error
    return worker.result
