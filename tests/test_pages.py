import json
from datetime import date, datetime, timezone

from desk.ui.pages import brief, proposals_page

UTC = timezone.utc


def run(as_of="2026-11-24", status="ok", finished="2026-11-25T05:14:00+00:00"):
    return {"id": 1, "as_of_date": as_of, "status": status, "finished_at": finished}


def test_status_line_cases():
    exp = date(2026, 11, 24)
    assert brief.status_line(None, 0, exp, datetime(2026, 11, 25, 12, tzinfo=UTC))[0] == "muted"
    level, text = brief.status_line(run(), 0, exp, datetime(2026, 11, 25, 12, tzinfo=UTC))
    assert level == "gain" and "12:14am" in text
    level, text = brief.status_line(run(status="partial"), 2, exp, datetime(2026, 11, 25, 12, tzinfo=UTC))
    assert level == "warn" and "2 tickers failed" in text and "10am" in text
    level, _ = brief.status_line(run(as_of="2026-11-23"), 0, exp, datetime(2026, 11, 25, 16, tzinfo=UTC))
    assert level == "loss"
    level, _ = brief.status_line(run(as_of="2026-11-23"), 0, exp, datetime(2026, 11, 25, 6, tzinfo=UTC))
    assert level == "gain"


def test_proposal_html_escapes_and_drops_bad_links():
    p = {"action": "buy", "ticker": "NVDA", "size_pct": 0.08, "late": 1, "incomplete_data": 0,
         "confidence": "high", "thesis": "<img src=x onerror=alert(1)>",
         "evidence_json": json.dumps([{"url": "javascript:alert(1)", "claim": "bad"},
                                      {"url": "https://ok.example", "claim": "good"}]),
         "risks_json": json.dumps(["<b>risk</b>"]), "invalidation": "Revenue falls", "rule_adjustment": None}
    out = proposals_page.proposal_html(p)
    assert "Buy NVDA · 8% of portfolio" in out
    assert "<img" not in out and "&lt;img" in out
    assert "javascript:" not in out
    assert 'href="https://ok.example"' in out
    assert "Late" in out and "High confidence" in out
