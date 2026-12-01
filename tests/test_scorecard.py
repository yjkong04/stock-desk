from datetime import date

import pandas as pd
import pytest

from desk import db, scorecard
from tests.helpers import make_proposal, seed_prices


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    entry, exit_ = date(2026, 11, 24), date(2026, 12, 2)
    seed_prices(c, "AAA", {entry: (100.0, 101.0), exit_: (109.0, 110.0)})
    seed_prices(c, "BBB", {entry: (50.0, 50.0), exit_: (48.0, 47.5)})
    seed_prices(c, "SPY", {entry: (400.0, 401.0), exit_: (407.0, 408.0)})
    yield c
    c.close()


def test_outcomes_measured_once_due(conn):
    buy = make_proposal(conn, "AAA", "buy", confidence="high")
    sell = make_proposal(conn, "BBB", "sell", confidence="low")
    conn.execute("UPDATE proposals SET status='filled' WHERE id=?", (buy,))
    conn.execute("UPDATE proposals SET status='rejected' WHERE id=?", (sell,))
    assert scorecard.update_outcomes(conn, date(2026, 12, 1)) == 0
    assert scorecard.update_outcomes(conn, date(2026, 12, 2)) == 2
    assert scorecard.update_outcomes(conn, date(2026, 12, 2)) == 0

    df = scorecard.outcome_frame(conn).set_index("ticker")
    assert df.loc["AAA", "excess"] == pytest.approx(0.10 - 0.02)
    assert df.loc["BBB", "excess"] == pytest.approx(0.02 - (-0.05))

    s = scorecard.summarize(scorecard.outcome_frame(conn), "1w").set_index("group")
    assert s.loc["All AI calls", "calls"] == 2
    assert s.loc["All AI calls", "avg_vs_spy"] == pytest.approx(0.075)
    assert s.loc["Calls you approved", "avg_vs_spy"] == pytest.approx(0.08)
    assert s.loc["Calls you rejected", "avg_vs_spy"] == pytest.approx(0.07)
    assert s.loc["High confidence", "calls"] == 1
    assert s.loc["Medium confidence", "calls"] == 0
    assert s.loc["All AI calls", "beat_spy_rate"] == 1.0


def test_empty_frame_has_columns(conn):
    df = scorecard.outcome_frame(conn)
    assert df.empty and "excess" in df.columns
    assert scorecard.summarize(df, "1m")["calls"].sum() == 0
    assert scorecard.calibration_score(df, "1m") is None


def test_calibration_score_perfect_and_worst_case(conn):
    make_proposal(conn, "AAA", "buy", confidence="high")     # beats SPY, high confidence -> well calibrated
    make_proposal(conn, "BBB", "sell", confidence="high")    # also beats SPY (sell + price fell) -> same
    scorecard.update_outcomes(conn, date(2026, 12, 2))
    df = scorecard.outcome_frame(conn)
    good = scorecard.calibration_score(df, "1w")
    assert good == pytest.approx((1 - 0.9) ** 2)  # both calls realized the outcome their high confidence implied

    bad = scorecard.calibration_score(
        pd.DataFrame({"horizon": ["1w"], "confidence": ["high"], "excess": [-0.01]}), "1w")
    assert bad == pytest.approx(0.9 ** 2)  # high confidence, but it lost to SPY
