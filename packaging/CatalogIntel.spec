# PyInstaller build definition. Run it through release.py, which sets VERSION_FILE.
import os
from pathlib import Path

root = Path(SPECPATH).parent
icon = str(root / "src" / "catalog_intel" / "gui" / "icon.ico")

analysis = Analysis(
    [str(root / "packaging" / "launcher.py")],
    pathex=[str(root / "src")],
    datas=[(icon, "catalog_intel/gui")],
    # The application never uses the network. Leaving these out proves it and saves space.
    excludes=[
        "socket", "_socket", "ssl", "_ssl", "_hashlib", "bz2", "_bz2", "lzma", "_lzma",
        "multiprocessing", "asyncio", "http", "email", "unittest", "pydoc", "PIL", "numpy", "lxml",
    ],
)
# Windows 10 and later provide these. PyInstaller would copy them from any program on PATH.
analysis.binaries = [
    b for b in analysis.binaries
    if not b[0].lower().startswith("api-ms-win-") and b[0].lower() != "ucrtbase.dll"
]
# Time zones and sample programs of Tcl/Tk are never used.
unused = ("_tcl_data\\tzdata", "_tk_data\\demos", "_tcl_data\\msgs", "_tk_data\\msgs")
analysis.datas = [d for d in analysis.datas if not d[0].replace("/", "\\").startswith(unused)]

exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="CatalogIntel",
    icon=icon,
    version=os.environ["VERSION_FILE"],
    console=False,
    upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name="CatalogIntel", upx=False)
