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


INJECT = "ok\n\n![x](https://evil.example/p.png)"


def _no_markdown_escape(out: str) -> None:
    # A newline inside an HTML block can end it and let Markdown (images, links) render.
    assert "\n" not in out and "\r" not in out
    # The image syntax stays inert text inside an HTML element, never at the start of a line.
    assert "ok<br><br>![x](https://evil.example/p.png)" in out


def test_esc_block_replaces_every_line_break():
    from desk.ui.components import esc_block
    assert esc_block("a\r\nb\rc\nd<e>") == "a<br>b<br>c<br>d&lt;e&gt;"
    assert esc_block(None) == ""


def test_link_text_has_no_newlines():
    from desk.ui.components import link
    out = link("https://ok.example", "claim\n\n![x](https://evil.example/p.png)")
    assert "\n" not in out
    assert "\n" not in link("javascript:x", "a\nb")


def test_proposal_html_keeps_multiline_text_inside_html():
    p = {"action": "buy", "ticker": "NVDA", "size_pct": 0.08, "late": 0, "incomplete_data": 0,
         "confidence": "low", "thesis": INJECT,
         "evidence_json": json.dumps([{"url": "https://ok.example", "claim": INJECT}]),
         "risks_json": json.dumps([INJECT]), "invalidation": INJECT, "rule_adjustment": INJECT}
    out = proposals_page.proposal_html(p)
    _no_markdown_escape(out)
    assert out.count("ok<br><br>![x]") == 4  # thesis, risk, invalidation, rule adjustment


def test_watchlist_summary_and_run_log_keep_multiline_text_inside_html(tmp_path, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    from desk import config, db
    from tests.helpers import fake_research_without_data

    fake_research_without_data(monkeypatch)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "desk.db")
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    conn = db.connect(config.DB_PATH)
    now = datetime(2026, 11, 25, 5, 0, tzinfo=UTC)
    db.add_ticker(conn, "AAA", now)
    run_id = db.create_run(conn, date(2026, 11, 24), "nightly", now)
    db.save_summary(conn, run_id, "AAA", date(2026, 11, 24), json.dumps({"summary": INJECT}))
    db.record_ticker(conn, run_id, "AAA", "failed", INJECT)
    db.finish_run(conn, run_id, "partial", INJECT, now)
    conn.close()

    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=30).run()
    assert not at.exception
    hits = [m.value for m in at.markdown if "evil.example" in m.value]
    assert len(hits) == 3  # summary row, run notes, ticker error
    for h in hits:
        _no_markdown_escape(h)
