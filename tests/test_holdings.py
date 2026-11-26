from pathlib import Path

import pytest

from desk import holdings

FIXTURE = Path(__file__).parent / "fixtures" / "fidelity_synthetic.csv"


def test_parse_money():
    assert holdings.parse_money("$1,234.50") == 1234.5
    assert holdings.parse_money("+$10.00") == 10.0
    assert holdings.parse_money("--") is None
    assert holdings.parse_money(None) is None


def test_load_fixture():
    h = holdings.load(FIXTURE)
    assert h.total == 10_000
    assert [(p.symbol, p.kind) for p in h.positions] == [("CASHX", "cash"), ("AAAA", "stock"), ("BBBBX", "fund")]
    assert h.value_of("cash") == 5_000
    assert h.share_of_top(1) == pytest.approx(0.30)
    assert "X00000000" not in repr(h)


def test_fee_flags_and_unknown_funds(tmp_path):
    h = holdings.load(FIXTURE)
    er = tmp_path / "er.csv"
    er.write_text("ticker,expense_ratio_pct\nBBBBX,1.10\n")
    ratios = holdings.load_expense_ratios(er)
    flags = holdings.fee_flags(h, ratios)
    assert len(flags) == 1 and flags[0].symbol == "BBBBX"
    assert flags[0].annual_cost == pytest.approx(22.0)
    assert holdings.unknown_funds(h, {}) == ["BBBBX"]
    assert holdings.load_expense_ratios(tmp_path / "missing.csv") == {}


def test_latest_csv_and_bad_file(tmp_path):
    assert holdings.latest_csv(tmp_path / "nope") is None
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b\n1,2\n")
    assert holdings.latest_csv(tmp_path) == bad
    with pytest.raises(holdings.HoldingsError):
        holdings.load(bad)
