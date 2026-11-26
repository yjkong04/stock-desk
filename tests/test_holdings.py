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


def test_expense_ratio_bad_cells_skipped(tmp_path):
    er = tmp_path / "er.csv"
    er.write_text("ticker,expense_ratio_pct\nBBBBX,1.10\nCCCCX,n/a\nDDDDX,1.2%\nEEEEX,nan\n")
    assert holdings.load_expense_ratios(er) == {"BBBBX": 1.10, "DDDDX": 1.2}


def test_load_unreadable_file_is_friendly(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(holdings.HoldingsError) as e:
        holdings.load(bad)
    assert "bad" not in str(e.value).replace("Couldn't", "")


def test_merge_by_symbol_and_skip_pending(tmp_path):
    f = tmp_path / "multi.csv"
    f.write_text(
        "Account number,Symbol,Description,Current value\n"
        "X00000000,AAAA,ALPHA CORP COM,$3000.00\n"
        "X11111111,AAAA,ALPHA CORP COM,$1000.00\n"
        "X00000000,Pending activity,,$250.00\n"
        "X00000000,SOME THING,odd,$10.00\n"
        "X00000000,NEGG,NEG CORP,-$50.00\n"
        "X00000000,ZEROO,ZERO CORP,$0.00\n"
    )
    h = holdings.load(f)
    assert [(p.symbol, p.value) for p in h.positions] == [("AAAA", 4000.0)]
    assert "X1111" not in repr(h)


def test_latest_csv_skips_vanished_file(tmp_path, monkeypatch):
    good = tmp_path / "a.csv"
    good.write_text("x")
    (tmp_path / "b.csv").write_text("x")
    real_stat = Path.stat

    def flaky(self, *a, **k):
        if self.name == "b.csv":
            raise FileNotFoundError
        return real_stat(self, *a, **k)

    monkeypatch.setattr(Path, "stat", flaky)
    assert holdings.latest_csv(tmp_path) == good


def test_header_matching_ignores_whitespace_and_case(tmp_path):
    p = tmp_path / "export.csv"
    p.write_text("Account Number, Symbol ,Description,Current Value \n"
                 "X11111111,AAAA,AAAA INC,$1000.00\n"
                 "X11111111,CASHX**,MONEY MARKET,$250.00\n")
    h = holdings.load(p)
    assert [(x.symbol, x.value) for x in h.positions] == [("AAAA", 1000.0), ("CASHX", 250.0)]
    assert "X11111111" not in repr(h)


def test_lowercase_symbol_header_works(tmp_path):
    p = tmp_path / "export.csv"
    p.write_text("symbol,description,current value\nAAAA,AAAA INC,$5.00\n")
    assert holdings.load(p).total == 5.0
