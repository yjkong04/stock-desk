from datetime import date

import pytest

from desk import config, db, game
from desk.ui.pages import play_page
from tests.helpers import current_page, make_proposal, open_app, seed_prices


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    c = db.connect(config.DB_PATH)
    yield c
    c.close()


def _click(at, key):
    next(b for b in at.button if b.key == key).click()
    at.run()
    assert not at.exception


def _status(conn, pid):
    return tuple(conn.execute("SELECT status, decision_note FROM proposals WHERE id=?", (pid,)).fetchone())


def test_no_rejects_the_proposal_and_keeps_the_note(conn):
    pid = make_proposal(conn)
    at = open_app()
    _click(at, f"no-{pid}")
    next(t for t in at.text_input if t.key == f"note-{pid}").set_value("Too expensive")
    _click(at, f"lock-{pid}")
    assert _status(conn, pid) == ("rejected", "Too expensive")
    assert any("Locked in" in t.value for t in at.toast)


def test_locking_a_call_decided_elsewhere_does_not_overwrite_it(conn):
    pid = make_proposal(conn)
    at = open_app()
    _click(at, f"yes-{pid}")
    conn.execute("UPDATE proposals SET status='rejected' WHERE id=?", (pid,))
    conn.commit()
    _click(at, f"lock-{pid}")
    assert _status(conn, pid)[0] == "rejected"
    assert any("already decided" in t.value for t in at.toast)


def test_empty_state_leads_to_practice(conn):
    at = open_app()
    _click(at, "to-practice")
    assert current_page(at) == "practice"
    assert any("Practice needs stored prices" in m.value for m in at.markdown)


def test_ticket_states_the_trade_and_the_stakes(conn):
    pid = make_proposal(conn, size_pct=0.08, as_of=date(2026, 11, 23))
    p = conn.execute("SELECT * FROM proposals WHERE id=?", (pid,)).fetchone()
    facts = play_page.ticket_facts(conn, p, True, date(2026, 11, 24))
    assert facts[0] == ("Paper trade", "Buy up to $2,000 at the next open")  # 8% of the $25,000 default
    assert facts[1] == ("1 week, Dec 2", "+10 if right, −10 if wrong")
    assert play_page.ticket_facts(conn, p, False, date(2026, 11, 24))[0] == ("Paper trade", "No paper trade")


def test_record_text_shows_a_rate_only_with_enough_calls():
    assert "%" not in play_page.record_text(game.Record(3, 4), "high")
    assert "60% of the time" in play_page.record_text(game.Record(6, 10), "high")


def test_play_page_shows_settled_and_live_picks(conn):
    won = make_proposal(conn, ticker="AAA")
    live = make_proposal(conn, ticker="BBB", action="sell")
    conn.execute("UPDATE proposals SET status='filled' WHERE id IN (?, ?)", (won, live))
    conn.execute("INSERT INTO outcomes VALUES (?, '1w', 0.05, 0.01, '2026-12-02')", (won,))
    conn.commit()
    seed_prices(conn, "SPY", {date(2026, 11, 24): (400, 400)})
    seed_prices(conn, "BBB", {date(2026, 11, 24): (100, 90)})
    at = open_app()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Right +10" in text and "+10 pts" in text
    assert "Will BBB trail SPY?" in text and "Winning" in text


def test_warnings_show_on_the_card_without_opening_the_evidence(conn):
    pid = make_proposal(conn)
    conn.execute("UPDATE proposals SET incomplete_data=1, risks_json=? WHERE id=?", ('["<b>Debt</b>\\n\\n![x](y)"]', pid))
    out = play_page.caveats_html(conn.execute("SELECT * FROM proposals WHERE id=?", (pid,)).fetchone())
    assert "Incomplete data" in out and "Risk:" in out and "&lt;b&gt;Debt" in out
    assert "\n" not in out and "Late" not in out


def test_an_overdue_result_says_it_is_waiting_for_prices(conn):
    pid = make_proposal(conn, as_of=date(2026, 11, 2))
    conn.execute("UPDATE proposals SET status='rejected' WHERE id=?", (pid,))
    pick = game.open_picks(conn, date(2026, 12, 24))[0]
    assert "Waiting for prices, was due Nov 10" in play_page.in_play_html(pick, date(2026, 12, 24))
    assert "Next result Nov 10" in play_page.in_play_html(pick, date(2026, 11, 5))


def _lock_keys(at) -> list[str]:
    return [b.key for b in at.button if (b.key or "").startswith("lock-")]


def test_yes_beside_a_call_opens_it_on_the_ticket(conn):
    first, second = make_proposal(conn, ticker="AAA"), make_proposal(conn, ticker="BBB")
    at = open_app()
    assert not _lock_keys(at)  # nothing to lock before choosing a side
    _click(at, f"yes-{first}")
    assert _lock_keys(at) == [f"lock-{first}"]
    assert _status(conn, first)[0] == "pending"
    _click(at, f"lock-{first}")
    assert _status(conn, first)[0] == "approved" and _status(conn, second)[0] == "pending"
    # The next call opens without a side, so a second click can't lock it by accident.
    assert not _lock_keys(at)


@pytest.mark.parametrize("press_lock", [True, False])
def test_a_choice_does_not_move_to_the_next_call(conn, press_lock):
    # The open call can be decided in another window, or expire in the nightly run, before its choice is locked in.
    other, chosen = make_proposal(conn, ticker="AAA"), make_proposal(conn, ticker="BBB")
    at = open_app()
    _click(at, f"yes-{chosen}")
    conn.execute("UPDATE proposals SET status='rejected' WHERE id=?", (chosen,))
    conn.commit()
    if press_lock:
        _click(at, f"lock-{chosen}")
    else:
        at.run()
    assert not _lock_keys(at)
    assert _status(conn, other)[0] == "pending"
