import random
from datetime import date

from desk import config, db, practice
from desk import market_calendar as mc
from desk.ui.pages import practice_page
from tests.helpers import open_app, seed_prices

DAYS = mc.sessions(date(2026, 1, 2), date(2026, 12, 23))
NEEDED = practice.SHOWN + practice.NEXT


def seed(conn, days, stock_step=1.0):
    seed_prices(conn, "SPY", {d: (400, 400) for d in days})
    seed_prices(conn, "AAA", {d: (100 + i * stock_step, 100 + i * stock_step) for i, d in enumerate(days)})


def test_round_is_real_history_anchored_on_the_last_visible_day():
    conn = db.connect(":memory:")
    seed(conn, DAYS[:NEEDED])
    r = practice.new_round(conn, DAYS[-1], random.Random(1))
    assert r is not None and r.ticker == "AAA"
    assert len(r.visible) == practice.SHOWN and len(r.rows) == NEEDED
    assert r.visible[-1]["stock"] == 100 == r.visible[-1]["spy"]
    base = 100 + practice.SHOWN - 1
    assert abs(r.stock_return - ((100 + NEEDED - 1) / base - 1)) < 1e-9
    assert r.spy_return == 0 and r.beat_spy


def test_no_round_without_enough_history_or_with_a_gap():
    conn = db.connect(":memory:")
    assert practice.new_round(conn, DAYS[-1], random.Random(1)) is None
    seed(conn, DAYS[:NEEDED - 1])
    assert practice.new_round(conn, DAYS[-1], random.Random(1)) is None
    gappy = db.connect(":memory:")
    seed(gappy, DAYS[:30] + DAYS[31:NEEDED + 1])  # enough rows, but one session is missing in every window
    assert practice.new_round(gappy, DAYS[-1], random.Random(1)) is None


def test_a_split_inside_the_window_does_not_look_like_a_crash():
    conn = db.connect(":memory:")
    days = DAYS[:NEEDED]
    seed_prices(conn, "SPY", {d: (400, 400) for d in days})
    seed_prices(conn, "AAA", {d: ((100, 100) if i < 50 else (10, 10)) for i, d in enumerate(days)})
    db.save_split(conn, "AAA", days[50].isoformat(), 10.0, "test")
    r = practice.new_round(conn, DAYS[-1], random.Random(1))
    assert r is not None and abs(r.stock_return) < 1e-9


def test_score_guess():
    t = practice_page.score_guess(practice_page._NEW_TALLY, True)
    t = practice_page.score_guess(t, True)
    t = practice_page.score_guess(t, False)
    assert t == {"played": 3, "right": 2, "streak": 0, "best": 2}


def _shown_text(at) -> str:
    return " ".join(m.value for m in at.markdown)


def test_practice_page_hides_the_answer_until_you_guess(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    conn = db.connect(config.DB_PATH)
    seed(conn, DAYS[:NEEDED])
    at = open_app("Practice")
    assert not at.exception
    assert "AAA" not in _shown_text(at) and "Mystery stock" in _shown_text(at)

    next(b for b in at.button if b.key == "yes-practice").click()
    at.run()
    assert not at.exception
    assert "Right. AAA beat SPY." in _shown_text(at) and "1 of 1" in _shown_text(at)

    next(b for b in at.button if b.key == "practice-next").click()
    at.run()
    assert "Mystery stock" in _shown_text(at)
    assert conn.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == 0
    conn.close()
