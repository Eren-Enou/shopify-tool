"""The complete workflow on the example catalogs, through the command line."""

import hashlib
import json
from pathlib import Path

import pytest

from catalog_intel.cli import main

EXAMPLES = Path(__file__).parent.parent / "examples"
JANUARY = EXAMPLES / "northwind_2026-01.csv"
FEBRUARY = EXAMPLES / "northwind_2026-02.xlsx"


@pytest.fixture
def run(tmp_path, capsys):
    def run(*args, code=0):
        assert main(["--db", str(tmp_path / "demo.db"), *map(str, args)]) == code
        captured = capsys.readouterr()
        return captured.err if code else captured.out

    return run


@pytest.fixture
def imported(run):
    run("add-supplier", "northwind", "Northwind Home")
    for path in (JANUARY, FEBRUARY):
        run("import", path, "--supplier", "northwind", "--mapping", EXAMPLES / "mapping.json")
    return run


def test_example_comparison(imported, tmp_path):
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in (JANUARY, FEBRUARY)]
    report = tmp_path / "report.json"
    output = imported("compare", "--supplier", "northwind", "--json", report)
    data = json.loads(report.read_text(encoding="utf-8"))

    found = {}
    for change in data["changes"]:
        found.setdefault(change["change"], []).append(change["sku"])
    assert found == {
        "new": ["00105"],
        "missing": ["00104", "CN-311"],
        "cost_increase": ["00101", "TX-400"],
        "cost_decrease": ["00102"],
        "info_changed": ["GL-200"],
        "unchanged": ["00103", "CN-310"],
        "needs_review": ["GL-201", "GL-202"],
    }
    assert [(p["kind"], p["rows"]) for p in data["identifier_problems"]] == [
        ("duplicate", [6, 7]),
        ("invalid", [10]),
    ]
    assert "4.50 -> 4.95 (+0.45, +10.00%)" in output
    assert "1020.00 -> 1075.5 (+55.50, +5.44%)" in output
    assert "1 row(s) in the latest catalog have no usable SKU" in output
    # The snapshots were taken from these exact files, and the files are unchanged.
    assert [data["old_snapshot"]["source_sha256"], data["new_snapshot"]["source_sha256"]] == hashes
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in (JANUARY, FEBRUARY)] == hashes


def test_existing_files_are_not_overwritten(imported, tmp_path):
    report = tmp_path / "report.json"
    report.write_text("mine")
    error = imported("compare", "--supplier", "northwind", "--json", report, code=1)
    assert "not overwritten" in error and report.read_text() == "mine"


def test_check_saves_nothing(run):
    run("add-supplier", "northwind", "Northwind Home")
    args = ("--supplier", "northwind", "--mapping", EXAMPLES / "mapping.json", "--check")
    assert "Nothing was saved" in run("import", FEBRUARY, *args)
    assert "No snapshots yet" in run("snapshots", "--supplier", "northwind")


def test_issues_and_history_are_available_later(imported):
    assert "SKU GL-201 appears on rows 6, 7" in imported("issues", 2)
    assert "northwind_2026-01.csv" in imported("snapshots", "--supplier", "northwind")


def test_errors_are_messages_not_tracebacks(imported):
    imported("add-supplier", "other", "Other")
    assert "at least two" in imported("compare", "--supplier", "other", code=1)
    assert "both --old and --new" in imported(
        "compare", "--supplier", "northwind", "--old", 1, code=1
    )
    assert "does not belong" in imported(
        "compare", "--supplier", "other", "--old", 1, "--new", 2, code=1
    )
