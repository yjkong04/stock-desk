import pytest

from desk.ui.pages import watchlist_page as w
from tests.helpers import open_app


def test_fundamentals_rows_formats_known_metrics_in_order():
    rows = w.fundamentals_rows({
        "net_income": {"value": 20_000_000, "period_end": "2026-09-30", "form": "10-Q"},
        "revenue": {"value": 1_200_000_000, "period_end": "2026-09-30", "form": "10-Q"},
    })
    assert rows == [("revenue", "Revenue", "$1.2B", "10-Q, period ending 2026-09-30"),
                    ("net_income", "Net income", "$20M", "10-Q, period ending 2026-09-30")]


def test_thirty_day_change():
    assert w.thirty_day_change([{"close": 100.0}, {"close": 110.0}]) == pytest.approx(0.10)
    assert w.thirty_day_change([{"close": 100.0}]) is None


def test_fundamentals_rows_skips_malformed_entries():
    good = {"value": 5_000_000, "period_end": "2026-09-30", "form": "10-K"}
    rows = w.fundamentals_rows({
        "revenue": {"period_end": "2026-09-30", "form": "10-K"},
        "net_income": {"value": None, "period_end": "2026-09-30", "form": "10-K"},
        "cash": "garbage",
        "long_term_debt": {"value": 1, "form": "10-K"},
        "total_assets": good,
    })
    assert rows == [("total_assets", "Total assets", "$5M", "10-K, period ending 2026-09-30")]


def _paths(tmp_path, monkeypatch):
    from desk import config
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(config, "FIDELITY_DIR", tmp_path / "no-fidelity-here")
    monkeypatch.setattr(config, "EXPENSE_RATIOS_PATH", tmp_path / "er.csv")


def test_details_say_when_a_stock_has_nothing_to_show_yet(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from desk import config, db

    _paths(tmp_path, monkeypatch)
    conn = db.connect(config.DB_PATH)
    db.add_ticker(conn, "NEWX", datetime(2026, 11, 25, tzinfo=timezone.utc))
    conn.close()

    at = open_app("Watchlist")
    assert not at.exception
    assert any("No prices, filings or AI notes for NEWX yet" in m.value for m in at.markdown)


def test_seeded_watchlist_survives_corrupt_data_and_escapes(tmp_path, monkeypatch):
    from datetime import date, datetime, timedelta, timezone
    from desk import config, db
    from tests.helpers import fake_research_without_data

    _paths(tmp_path, monkeypatch)
    fake_research_without_data(monkeypatch)
    conn = db.connect(config.DB_PATH)
    now = datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc)
    tickers = [f"T{chr(65 + i)}" for i in range(25)]
    for i, t in enumerate(tickers):
        db.add_ticker(conn, t, now + timedelta(seconds=i))
    first = db.active_watchlist(conn)[0]
    folder = config.RAW_DIR / "2026-11-24"
    folder.mkdir(parents=True)
    (folder / f"ticker_{first}.json").write_text("{not valid json")
    run_id = db.create_run(conn, date(2026, 11, 24), "nightly", now)
    db.save_summary(conn, run_id, first, date(2026, 11, 23), '{"summary": "<script>alert(1)</script>"}')
    db.save_summary(conn, run_id, first, date(2026, 11, 24), "not json")
    conn.close()

    at = open_app("Watchlist")
    assert not at.exception
    texts = [m.value for m in at.markdown]
    assert not any("<script>" in t for t in texts)
    assert any("&lt;script&gt;" in t for t in texts)
    assert any("Couldn't read the latest filings data" in t for t in texts)
    assert not any("No prices, filings or AI notes" in t for t in texts)  # unreadable isn't the same as none

    # a 26th ticker is refused with the "full" message, no crash
    at.text_input[0].set_value("ZZZ")
    next(b for b in at.button if b.label == "Add").click()
    at.run()
    assert not at.exception
    assert any("watchlist is full" in m.value for m in at.markdown)


def _filing(*txns, **kwargs):
    from desk.fetch import form4
    from tests.test_form4 import doc
    return {"filed": "2026-11-21", "url": "https://sec.example/4", "amounts_parsed": True,
            **form4.parse(doc(*txns, **kwargs).encode(), 320193)}


def test_insider_sections_separate_market_trades_from_routine_ones():
    from tests.test_form4 import txn
    source = ("https://sec.example/4", "Form 4 filed 2026-11-21")
    sections = w.insider_sections([
        _filing(txn("F", "D", price=None), txn("S", "D")),
        {"filed": "2026-11-21", "url": "https://sec.example/4"},  # saved before amounts were parsed
        _filing(), "garbage", {"url": 1}])
    assert [rows for _, rows in sections] == [
        [("2026-11-19 · Example Jane (Chief Example Officer) · sold 1,000 of Common Stock at $50.25 "
          "($50,250 total) · 9,000 held directly after", *source)],
        [("2026-11-19 · Example Jane (Chief Example Officer) · shares withheld to pay tax or an exercise price: "
          "disposed 1,000 of Common Stock, price not given · 9,000 held directly after", *source)],
        [("", *source), ("No transactions reported", *source)]]


def test_insider_sections_survive_malformed_snapshots():
    assert w.insider_sections(None) == w.insider_sections("x") == []
    (_, rows), = w.insider_sections([{"url": "https://sec.example/4", "filed": "2026-11-21", "insiders": 3,
                                      "transactions": [{"shares": "x", "price": True}, 7]}])
    assert "an unstated number of shares, price not given" in rows[0][0]


def test_detail_shows_insider_trades_escaped(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timezone
    from desk import config, db
    from tests.helpers import fake_research_without_data
    from tests.test_form4 import owner, txn

    _paths(tmp_path, monkeypatch)
    fake_research_without_data(monkeypatch)
    conn = db.connect(config.DB_PATH)
    db.add_ticker(conn, "AAA", datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc))
    conn.close()
    folder = config.RAW_DIR / "2026-11-24"
    folder.mkdir(parents=True)
    filing = _filing(txn("P", "A"), owners=owner("&lt;b&gt;Example&lt;/b&gt;"))
    (folder / "ticker_AAA.json").write_text(json.dumps({"data": {"insider_filings": [filing]}}))

    at = open_app("Watchlist")
    assert not at.exception
    text = next(m.value for m in at.markdown if "Insider buys and sells" in m.value)
    assert "bought 1,000 of Common Stock at $50.25" in text
    assert "&lt;b&gt;Example" in text and "<b>" not in text
    assert 'href="https://sec.example/4"' in text
