from datetime import date

import pytest

from desk import db, game, scorecard
from desk import market_calendar as mc
from tests.helpers import make_proposal, seed_prices

AS_OF = date(2026, 11, 2)


def settle(conn, pid, horizon, stock, spy, measured_on="2026-11-10"):
    conn.execute("INSERT INTO outcomes (proposal_id, horizon, ticker_return, spy_return, measured_on) "
                 "VALUES (?, ?, ?, ?, ?)", (pid, horizon, stock, spy, measured_on))
    conn.commit()


def call(conn, status, stock, spy, action="buy", horizon="1w", measured_on="2026-11-10", confidence="medium"):
    pid = make_proposal(conn, action=action, as_of=AS_OF, confidence=confidence)
    conn.execute("UPDATE proposals SET status=? WHERE id=?", (status, pid))
    settle(conn, pid, horizon, stock, spy, measured_on)
    return pid


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


@pytest.mark.parametrize("status,action,stock,spy,correct", [
    ("filled", "buy", 0.05, 0.01, True),       # backed a buy that beat SPY
    ("filled", "buy", 0.00, 0.01, False),
    ("rejected", "buy", 0.00, 0.01, True),     # passed on a buy that trailed SPY
    ("rejected", "buy", 0.05, 0.01, False),
    ("filled", "sell", -0.02, 0.01, True),     # backed a sell and the stock trailed SPY
    ("rejected", "sell", -0.02, 0.01, False),
    ("unfillable", "buy", 0.05, 0.01, True),   # the pick counts even if the paper trade couldn't fill
    ("rejected", "buy", 0.01, 0.01, True),     # a tie means the claim "beats SPY" didn't hold
])
def test_a_pick_is_right_when_the_answer_matches_what_happened(conn, status, action, stock, spy, correct):
    call(conn, status, stock, spy, action)
    pick = game.settled_picks(conn).iloc[0]
    assert pick["correct"] == correct
    assert pick["points"] == (10 if correct else -10)


def test_expired_calls_are_not_picks_but_count_in_the_ai_record(conn):
    call(conn, "expired", 0.05, 0.01)
    assert game.settled_picks(conn).empty
    assert game.ai_record(scorecard.outcome_frame(conn), "medium") == game.Record(1, 1)


def test_later_checkpoints_are_worth_more_and_streaks_count_each_pick_once(conn):
    first = call(conn, "filled", 0.05, 0.01, measured_on="2026-11-10")
    settle(conn, first, "1m", 0.0, 0.01, "2026-12-03")
    call(conn, "filled", 0.05, 0.01, measured_on="2026-11-11")
    call(conn, "filled", 0.00, 0.01, measured_on="2026-11-12")
    call(conn, "rejected", 0.00, 0.01, measured_on="2026-11-13")
    picks = game.settled_picks(conn)
    assert picks["points"].tolist() == [10, 10, -10, 10, -20]
    assert game.streaks(picks) == (1, 2)


def test_leaderboard_judges_every_player_on_the_same_calls(conn):
    call(conn, "filled", 0.05, 0.01)
    call(conn, "rejected", 0.00, 0.01)
    call(conn, "rejected", 0.00, 0.01)
    board = {r["name"]: r for r in game.leaderboard(game.settled_picks(conn))}
    assert board["You"]["points"] == 30 and board["You"]["accuracy"] == 1
    assert board["Backs every AI call"]["points"] == -10
    assert board["Passes on every AI call"]["points"] == 10
    assert board["Coin flip, on average"]["points"] == 0
    assert game.leaderboard(game.settled_picks(conn))[0]["name"] == "You"


def test_nothing_settled_yet(conn):
    picks = game.settled_picks(conn)
    assert picks.empty and game.leaderboard(picks) == [] and game.streaks(picks) == (0, 0)
    assert picks["points"].sum() == 0


def test_rank_boundaries():
    assert game.rank_for(-40).name == "Rookie"
    assert game.rank_for(49).name == "Rookie" and game.rank_for(50).name == "Scout"
    top = game.rank_for(5000)
    assert top.name == "Portfolio manager" and top.next_at is None


def test_hit_rate_is_withheld_for_small_samples():
    assert game.Record(9, 9).rate is None
    assert game.Record(6, 10).rate == 0.6


def test_checkpoints_match_when_the_scorecard_measures(conn):
    entry = mc.next_trading_day(AS_OF)
    assert [c.settles_on for c in game.checkpoints(AS_OF)] == [mc.add_trading_days(entry, n) for n in (5, 21, 63)]


def test_open_picks_show_the_running_edge_from_the_answers_side(conn):
    entry = mc.next_trading_day(AS_OF)
    later = mc.next_trading_day(entry)
    seed_prices(conn, "SPY", {entry: (100, 100), later: (101, 101)})
    seed_prices(conn, "AAA", {entry: (50, 51), later: (54, 55)})
    pid = make_proposal(conn, as_of=AS_OF)
    conn.execute("UPDATE proposals SET status='rejected' WHERE id=?", (pid,))
    pick = game.open_picks(conn, later)[0]
    assert pick["edge"] == pytest.approx(0.10 - 0.01)
    assert pick["winning"] is False  # answered No, and the stock is ahead
    assert pick["next"].horizon == "1w"
    assert game.open_picks(conn, AS_OF)[0]["edge"] is None  # before the entry open


def test_open_picks_drop_out_once_every_checkpoint_is_settled(conn):
    pid = call(conn, "filled", 0.05, 0.01)
    assert game.open_picks(conn, AS_OF)[0]["next"].horizon == "1m"
    settle(conn, pid, "1m", 0, 0)
    settle(conn, pid, "3m", 0, 0)
    assert game.open_picks(conn, AS_OF) == []


def test_running_edge_holds_through_a_split(conn):
    entry = mc.next_trading_day(AS_OF)
    later = mc.next_trading_day(entry)
    seed_prices(conn, "SPY", {entry: (100, 100), later: (100, 100)})
    seed_prices(conn, "AAA", {entry: (100, 100), later: (11, 11)})
    db.save_split(conn, "AAA", later.isoformat(), 10.0, "test")
    assert scorecard.running_edge(conn, "AAA", "buy", AS_OF, later) == pytest.approx(0.10)
    assert scorecard.running_edge(conn, "AAA", "sell", AS_OF, later) == pytest.approx(-0.10)


def test_matchup_starts_both_lines_at_100_and_needs_shared_days(conn):
    a, b = date(2026, 11, 3), date(2026, 11, 4)
    seed_prices(conn, "SPY", {a: (400, 400), b: (404, 404)})
    seed_prices(conn, "AAA", {a: (10, 10), b: (11, 11)})
    rows = game.matchup(conn, "AAA", b)
    assert rows[0]["stock"] == rows[0]["spy"] == 100
    assert rows[1]["stock"] == pytest.approx(110) and rows[1]["spy"] == pytest.approx(101)
    assert game.matchup(conn, "ZZZ", b) == []


def test_points_over_time_ends_at_the_leaderboard_totals():
    import pandas as pd

    picks = pd.DataFrame({"horizon": ["1w", "1w", "1m"], "measured_on": ["2026-12-01", "2026-12-01", "2026-12-20"],
                          "excess": [0.1, -0.1, 0.2], "backed": [True, True, False], "correct": [True, False, False],
                          "points": [10, -10, -20]})
    runs = game.points_over_time(picks)
    assert runs["You"].tolist() == [0, -20] and runs["Backs every AI call"].tolist() == [0, 20]
    totals = {r["name"]: r["points"] for r in game.leaderboard(picks)}
    assert totals["You"] == -20 and totals["Backs every AI call"] == 20
