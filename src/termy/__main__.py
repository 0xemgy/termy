from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from termy.ui.main_window import MainWindow


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="termy")
    parser.add_argument("project", nargs="?", type=Path, help="project file (.termy)")
    args, qt_args = parser.parse_known_args()
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("termy")
    window = MainWindow(project_path=args.project)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
