import csv
from pathlib import Path

from desk import db

CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "universe" / "sp500_constituents.csv"


def test_candidate_file_has_header_and_rows():
    with open(CSV_PATH, newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows, "candidate file is empty"
    assert set(rows[0].keys()) == {"ticker", "name"}


def test_candidate_file_tickers_are_unique_and_normalizable():
    with open(CSV_PATH, newline="") as f:
        rows = list(csv.DictReader(f))
    tickers = [db.normalize_ticker(r["ticker"]) for r in rows]
    assert len(tickers) == len(set(tickers)), "duplicate tickers in candidate file"
    assert 400 <= len(tickers) <= 600, f"expected roughly 500 S&P 500 constituents, got {len(tickers)}"


def test_candidate_file_rows_have_nonempty_names():
    with open(CSV_PATH, newline="") as f:
        rows = list(csv.DictReader(f))
    assert all(r["name"].strip() for r in rows)
