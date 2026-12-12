from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from termy.core.files import home
from termy.transport import nets, pcan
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
    parser.add_argument(
        nets.OPTION,
        dest="nets",
        metavar="FOLDER",
        type=Path,
        help="folder with termy_nets.py; without it, only PCAN-Basic is used",
    )
    args, qt_args = parser.parse_known_args()
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("termy")
    problem = nets.enable(args.nets) if args.nets else ""
    window = MainWindow(project_path=args.project)
    window.show()
    app.processEvents()  # shown completely before anything that can take longer
    pcan.preload()
    window.connect_at_start()
    if problem:
        window.command_panel.show_error(problem)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
