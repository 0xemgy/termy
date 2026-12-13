# PyInstaller: builds dist/termy with termy.exe. See README.md, "Windows program".
# A folder instead of one file: it starts faster, and the Qt libraries (LGPL) stay replaceable.
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata

root = Path(SPECPATH).parent
# With the licences of what is included.
metadata = [
    item
    for name in ("python-can", "PySide6-Essentials", "shiboken6", "wrapt", "packaging", "typing-extensions")
    for item in copy_metadata(name)
]
a = Analysis(
    [str(root / "src" / "termy" / "__main__.py")],
    pathex=[str(root / "src")],
    datas=[*metadata, (str(root / "examples"), "examples"), (str(root / "LICENSE"), ".")],
    excludes=["tkinter"],
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="termy", console=False)
COLLECT(exe, a.binaries, a.datas, name="termy")
