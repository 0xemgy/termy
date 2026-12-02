from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from termy.core.files import home
from termy.ui.main_window import MainWindow


def _start_logging() -> None:
    """To the console, or without one (termy.exe) to a file in termy home."""
    layout = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    if sys.stderr is not None:
        logging.basicConfig(level=logging.INFO, format=layout)
        return
    home().mkdir(parents=True, exist_ok=True)
    path = home() / "termy.log"
    logging.basicConfig(level=logging.INFO, format=layout, filename=path, filemode="w", encoding="utf-8")
    sys.excepthook = lambda *error: logging.critical("unhandled error", exc_info=error)


def main() -> int:
    _start_logging()
    parser = argparse.ArgumentParser(prog="termy")
    parser.add_argument("project", nargs="?", type=Path, help="project file (.termy)")
    args, qt_args = parser.parse_known_args()
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("termy")
    window = MainWindow(project_path=args.project)
    window.show()
    window.connect_at_start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
