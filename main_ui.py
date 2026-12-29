from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import qdarktheme
from PySide6.QtWidgets import QApplication

from ui.main_window import VBumpUI
from ui.logic import VBumpLogic


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(qdarktheme.load_stylesheet("dark"))
    # Never write proxies into a signed app bundle or the install directory.
    with tempfile.TemporaryDirectory(prefix="vbump-") as workspace:
        logic = VBumpLogic(Path(workspace), lambda _: None)
        ui = VBumpUI(logic)
        logic.log = ui.log
        ui.show()
        sys.exit(app.exec())


if __name__ == "__main__":
    main()
