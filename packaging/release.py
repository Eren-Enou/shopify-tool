"""Build the portable Windows release: python packaging/release.py [--allow-uncommitted]

Creates dist/<name>-windows-x64.zip with its SHA-256 checksum, and dist/<name>-evaluation.zip, which
holds both and the documents for external testers. The same commit and locked dependencies give the
same files: timestamps come from the commit, and nothing is taken from other programs on this PC.
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tkinter
import zipfile
from datetime import UTC, datetime
from importlib.metadata import distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST, BUILD, PACKAGING = ROOT / "dist", ROOT / "build", ROOT / "packaging"
APP = DIST / "CatalogIntel"
VERSION = re.search(
    r'__version__ = "(.+)"', (ROOT / "src/catalog_intel/__init__.py").read_text(encoding="utf-8")
)[1]
VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3F, flags={flags}, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable("040904B0", [
      StringStruct("FileDescription", "Supplier Catalog Intelligence"),
      StringStruct("FileVersion", "{version}"),
      StringStruct("InternalName", "CatalogIntel"),
      StringStruct("OriginalFilename", "CatalogIntel.exe"),
      StringStruct("ProductName", "Supplier Catalog Intelligence"),
      StringStruct("ProductVersion", "{version}"),
    ])]),
    VarFileInfo([VarStruct("Translation", [1033, 1200])]),
  ],
)
"""


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def build_app(timestamp: int) -> None:
    BUILD.mkdir(exist_ok=True)
    version_file = BUILD / "version.txt"
    numbers = [int(n) for n in re.match(r"(\d+)\.(\d+)\.(\d+)", VERSION).groups()]
    candidate = re.search(r"rc(\d+)$", VERSION)
    numbers.append(int(candidate[1]) if candidate else 0)
    version_file.write_text(
        VERSION_INFO.format(
            numbers=tuple(numbers), version=VERSION, flags="0x2" if candidate else "0x0"
        ),
        encoding="utf-8",
    )
    windows = os.environ["SYSTEMROOT"]
    environment = os.environ | {
        "PATH": f"{windows}\\System32;{windows}",
        "PYTHONHASHSEED": "1",
        "SOURCE_DATE_EPOCH": str(timestamp),
        "VERSION_FILE": str(version_file),
    }
    environment.pop("PYTHONPATH", None)
    subprocess.run(
        [
            *(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN"),
            *("--distpath", str(DIST), "--workpath", str(BUILD)),
            str(PACKAGING / "CatalogIntel.spec"),
        ],
        env=environment,
        cwd=ROOT,
        check=True,
    )


def add_documents(zip_name: str) -> None:
    readme = (PACKAGING / "README.txt").read_text(encoding="utf-8")
    readme = readme.replace("@VERSION@", VERSION).replace("@ZIP@", zip_name)
    (APP / "README.txt").write_text(readme, encoding="utf-8", newline="\r\n")
    shutil.copytree(ROOT / "docs" / "user-guide", APP / "User guide")
    shutil.copytree(
        ROOT / "examples" / "demo",
        APP / "Demo files",
        ignore=shutil.ignore_patterns("*.py", "__pycache__"),
    )
    licenses = APP / "Licenses"
    shutil.copytree(PACKAGING / "licenses", licenses)
    shutil.copy(Path(sys.base_prefix) / "LICENSE.txt", licenses / "python.txt")
    tk_folder = Path(tkinter.Tcl().eval("info library")).parent / f"tk{tkinter.TkVersion}"
    shutil.copy(tk_folder / "license.terms", licenses / "tcl-tk.txt")
    for package in ("openpyxl", "et_xmlfile", "pyinstaller"):
        files = [f for f in distribution(package).files if ".dist-info" in str(f)]
        texts = [f for f in files if re.match(r"(?i)licen[cs]e|copying", f.name)]
        if not texts:
            raise SystemExit(f"No license was found for {package}.")
        text = "\n\n".join(f.locate().read_text(encoding="utf-8") for f in texts)
        (licenses / f"{package}.txt").write_text(text, encoding="utf-8")


def write_zip(path: Path, folder: Path, timestamp: int) -> str:
    when = datetime.fromtimestamp(timestamp, UTC).timetuple()[:6]
    path.unlink(missing_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for file in sorted(p for p in folder.rglob("*") if p.is_file()):
            name = f"{path.stem}/{file.relative_to(folder).as_posix()}"
            archive.writestr(
                zipfile.ZipInfo(name, when), file.read_bytes(), zipfile.ZIP_DEFLATED, 9
            )
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_name(path.name + ".sha256").write_text(f"{checksum}  {path.name}\n", newline="\n")
    return checksum


def collect_evaluation(app_zip: Path) -> Path:
    """What an external tester gets: the application, its checksum and the documents."""
    folder = BUILD / "evaluation"
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(ROOT / "docs" / "evaluation", folder)
    for page in folder.glob("*.html"):
        text = page.read_text(encoding="utf-8")
        text = text.replace("@VERSION@", VERSION).replace("@ZIP@", app_zip.name)
        page.write_text(text, encoding="utf-8", newline="\n")
    for file in (app_zip, app_zip.with_name(app_zip.name + ".sha256")):
        shutil.copy(file, folder)
    return folder


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-uncommitted", action="store_true", help="for trying a build out")
    args = parser.parse_args()
    if git("status", "--porcelain") and not args.allow_uncommitted:
        raise SystemExit("There are uncommitted changes. Commit them, so the release has a source.")
    timestamp = int(git("show", "-s", "--format=%ct", "HEAD"))
    app_zip = DIST / f"SupplierCatalogIntelligence-{VERSION}-windows-x64.zip"
    evaluation = DIST / f"SupplierCatalogIntelligence-{VERSION}-evaluation.zip"
    build_app(timestamp)
    add_documents(app_zip.name)
    checksums = [(app_zip, write_zip(app_zip, APP, timestamp))]
    checksums.append((evaluation, write_zip(evaluation, collect_evaluation(app_zip), timestamp)))
    print(f"From commit {git('rev-parse', '--short', 'HEAD')}")
    for path, checksum in checksums:
        print(f"{path}\n{path.stat().st_size / 1e6:.1f} MB, SHA-256 {checksum}")


if __name__ == "__main__":
    main()
