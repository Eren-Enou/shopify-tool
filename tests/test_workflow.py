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
    assert "no imported catalogs" in imported("compare", "--supplier", "other", code=1)
    assert "both --old and --new" in imported(
        "compare", "--supplier", "northwind", "--old", 1, code=1
    )
    assert "does not belong" in imported(
        "compare", "--supplier", "other", "--old", 1, "--new", 2, code=1
    )


@pytest.fixture
def profiled(run):
    """Both example catalogs imported with the saved mapping only."""
    run("add-supplier", "northwind", "Northwind Home")
    run("save-mapping", "--supplier", "northwind", "--mapping", EXAMPLES / "mapping.json")
    for path in (JANUARY, FEBRUARY):
        run("import", path, "--supplier", "northwind")
    return run


ANALYZE = (
    *("analyze", "--supplier", "northwind", "--retail", EXAMPLES / "retail_prices.csv"),
    *("--retail-mapping", EXAMPLES / "retail_mapping.json"),
)


def test_example_profitability(profiled, tmp_path):
    report = tmp_path / "report.json"
    output = profiled(*ANALYZE, "--target-margin", 40, "--json", report)
    data = json.loads(report.read_text(encoding="utf-8"))["profitability"]
    assert data["groups"] == {
        "newly_below_target": ["00101"],
        "below_target": ["00101", "00103", "CN-310"],
        "negative_profit": ["CN-310"],
        "deteriorated": ["00101", "TX-400"],
        "improved": ["00102"],
        "cannot_evaluate": ["00105", "GL-201", "GL-202"],
        "not_in_latest": ["00104", "CN-311"],
    }
    products = {p["sku"]: p for p in data["products"]}
    assert products["TX-400"]["current_gross_margin_percent"] == "40.00"  # exactly on target
    assert products["TX-400"]["margin_status"] == "on_target"
    assert products["00105"]["minimum_retail_price_for_target"] == "11.34"
    assert data["unmatched_retail_skus"] == ["OLD-900"]
    assert "00101 | margin 43.75% -> 38.13% | profit 3.05 at 8.00" in output


def test_saved_mapping_can_be_edited_and_reused(profiled, tmp_path):
    edited = tmp_path / "edited.json"
    profiled("show-mapping", "--supplier", "northwind", "--output", edited)
    data = json.loads(edited.read_text(encoding="utf-8"))
    assert data["fields"]["sku"] == "Item No."
    data["fields"]["cost"] = "Net Price"
    edited.write_text(json.dumps(data), encoding="utf-8")
    profiled("save-mapping", "--supplier", "northwind", "--mapping", edited)

    # The mapping now expects a column these files lack: --check says so before importing.
    error = profiled("import", JANUARY, "--supplier", "northwind", "--check", code=1)
    assert "'Net Price' (for cost) was not found" in error
    # History still compares as before.
    assert "4.50 -> 4.95" in profiled("compare", "--supplier", "northwind")


def test_invalid_mapping_does_not_replace_the_saved_one(profiled, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"currency": "USD", "fields": {"sku": "A"}}')
    error = profiled("save-mapping", "--supplier", "northwind", "--mapping", bad, code=1)
    assert "must include: cost" in error
    assert "Item No." in profiled("show-mapping", "--supplier", "northwind")


def test_import_without_any_mapping_is_explained(run):
    run("add-supplier", "northwind", "Northwind Home")
    assert "no saved column mapping" in run("import", JANUARY, "--supplier", "northwind", code=1)


def test_analysis_errors(profiled, tmp_path):
    cad = tmp_path / "cad.json"
    assert "use 40 for 40%" in profiled(*ANALYZE, "--target-margin", "0.4", code=1)
    cad.write_text('{"currency": "CAD", "fields": {"sku": "SKU", "retail_price": "Price"}}')
    args = (*ANALYZE[:-1], cad, "--target-margin", 40)
    assert "retail prices are in CAD" in profiled(*args, code=1)
