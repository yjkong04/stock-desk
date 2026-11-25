from datetime import date

from desk import snapshot


def test_save_and_latest(tmp_path):
    snapshot.save(tmp_path, date(2026, 11, 23), "ticker_AAA", {"v": 1})
    path = snapshot.save(tmp_path, date(2026, 11, 24), "ticker_AAA", {"v": 2})
    assert path == tmp_path / "2026-11-24" / "ticker_AAA.json"
    assert snapshot.latest(tmp_path, "ticker_AAA") == (date(2026, 11, 24), {"v": 2})
    assert snapshot.latest(tmp_path, "ticker_ZZZ") is None
    assert snapshot.latest(tmp_path / "missing", "ticker_AAA") is None
