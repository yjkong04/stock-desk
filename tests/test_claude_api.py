"""Offline unit tests for the Anthropic Messages API runner. No live network calls."""
from __future__ import annotations

import json

import pytest
import requests

from desk import analyst, config


SECRET = "sk-ant-test-secret-do-not-leak"


class FakeApiResponse:
    def __init__(self, status: int = 200, body=None, *, bad_json: bool = False):
        self.status_code = status
        self._body = body if body is not None else {}
        self._bad_json = bad_json

    def json(self):
        if self._bad_json:
            raise ValueError("No JSON")
        return self._body


class FakeApiSession:
    def __init__(self, *responses: FakeApiResponse, raise_on_post: Exception | None = None):
        self.responses = list(responses)
        self.raise_on_post = raise_on_post
        self.calls: list[dict] = []

    def post(self, url, *, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        if self.raise_on_post is not None:
            raise self.raise_on_post
        if not self.responses:
            raise AssertionError("FakeApiSession has no more responses")
        return self.responses.pop(0)


def tool_body(payload: dict) -> dict:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "content": [{
            "type": "tool_use",
            "id": "toolu_1",
            "name": "submit_analysis",
            "input": payload,
        }],
        "stop_reason": "tool_use",
    }


def text_body(text: str) -> dict:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
    }


GOOD = {
    "summary": "Revenue grew.", "action": "buy", "size_pct": 0.08, "thesis": "Growth.",
    "evidence": [{"url": "https://news.example/1", "claim": "Revenue up 10%"}],
    "risks": ["Valuation"], "confidence": "medium", "invalidation": "Next quarter revenue falls.",
}


def test_run_claude_api_parses_structured_tool_use():
    session = FakeApiSession(FakeApiResponse(200, tool_body(GOOD)))
    raw = analyst.run_claude_api("hello", {"type": "object"}, session=session, api_key=SECRET)
    parsed = analyst.parse_cli_output(raw, structured=True)
    assert isinstance(parsed, dict)
    assert parsed["action"] == "buy" and parsed["size_pct"] == 0.08
    call = session.calls[0]
    assert call["url"] == config.ANTHROPIC_API_URL
    assert call["json"]["model"] == config.ANTHROPIC_MODEL
    assert call["json"]["tool_choice"] == {"type": "tool", "name": "submit_analysis"}
    assert call["json"]["tools"][0]["input_schema"] == {"type": "object"}
    assert call["headers"]["x-api-key"] == SECRET
    assert "anthropic-version" in call["headers"]


def test_run_claude_api_maps_sonnet_alias_to_configured_model(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_MODEL", "claude-sonnet-test-id")
    session = FakeApiSession(FakeApiResponse(200, tool_body(GOOD)))
    analyst.run_claude_api("hello", {"type": "object"}, model="sonnet",
                           session=session, api_key=SECRET)
    assert session.calls[0]["json"]["model"] == "claude-sonnet-test-id"
    assert analyst.api_model_id("sonnet") == "claude-sonnet-test-id"
    assert analyst.api_model_id("claude-already-explicit") == "claude-already-explicit"


def test_run_claude_api_maps_opus_alias(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_OPUS_MODEL", "claude-opus-test-id")
    assert analyst.api_model_id("opus") == "claude-opus-test-id"


@pytest.mark.parametrize("status", [401, 403, 400])
def test_run_claude_api_auth_and_bad_request_are_claude_error(status):
    session = FakeApiSession(FakeApiResponse(status, {"error": {"message": f"nope {status}"}}))
    with pytest.raises(analyst.ClaudeError) as ei:
        analyst.run_claude_api("hello", {"type": "object"}, session=session, api_key=SECRET)
    assert not isinstance(ei.value, analyst.TransientClaudeError)
    assert SECRET not in str(ei.value)


def test_run_claude_api_missing_key_is_claude_error(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    with pytest.raises(analyst.ClaudeError, match="ANTHROPIC_API_KEY"):
        analyst.run_claude_api("hello", {"type": "object"}, session=FakeApiSession(), api_key="")


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504, 529])
def test_run_claude_api_retryable_http_is_transient(status):
    session = FakeApiSession(FakeApiResponse(status, {"error": {"message": "busy"}}))
    with pytest.raises(analyst.TransientClaudeError):
        analyst.run_claude_api("hello", {"type": "object"}, session=session, api_key=SECRET)


@pytest.mark.parametrize("exc", [
    requests.Timeout("timed out"),
    requests.ConnectionError("connection reset"),
])
def test_run_claude_api_network_errors_are_transient(exc):
    session = FakeApiSession(raise_on_post=exc)
    with pytest.raises(analyst.TransientClaudeError):
        analyst.run_claude_api("hello", {"type": "object"}, session=session, api_key=SECRET)


def test_run_claude_api_missing_tool_block_is_claude_error():
    session = FakeApiSession(FakeApiResponse(200, text_body('{"action":"hold"}')))
    with pytest.raises(analyst.ClaudeError, match="tool_use"):
        analyst.run_claude_api("hello", {"type": "object"}, session=session, api_key=SECRET)


def test_run_claude_api_malformed_json_body_is_claude_error():
    session = FakeApiSession(FakeApiResponse(200, bad_json=True))
    with pytest.raises(analyst.ClaudeError):
        analyst.run_claude_api("hello", {"type": "object"}, session=session, api_key=SECRET)


def test_run_claude_api_never_leaks_key_in_error_text():
    # Put the key in the upstream error body; the raised message must scrub it.
    session = FakeApiSession(FakeApiResponse(
        401, {"error": {"message": f"invalid key {SECRET} presented"}}))
    with pytest.raises(analyst.ClaudeError) as ei:
        analyst.run_claude_api("hello", {"type": "object"}, session=session, api_key=SECRET)
    assert SECRET not in str(ei.value)
    assert SECRET not in repr(ei.value)


def test_run_claude_api_plain_text_when_schema_is_none():
    session = FakeApiSession(FakeApiResponse(200, text_body("  Quiet night.  ")))
    raw = analyst.run_claude_api("digest please", None, session=session, api_key=SECRET)
    assert analyst.parse_cli_output(raw, structured=False) == "Quiet night."
    assert "tools" not in session.calls[0]["json"]


def test_resolve_claude_runner_unset_defaults_to_cli():
    assert config.resolve_claude_runner(None) == "cli"


def test_resolve_claude_runner_accepts_cli_and_api():
    assert config.resolve_claude_runner("cli") == "cli"
    assert config.resolve_claude_runner("api") == "api"
    assert config.resolve_claude_runner(" API ") == "api"


@pytest.mark.parametrize("raw", ["anthropic", "foo", ""])
def test_resolve_claude_runner_rejects_invalid(raw):
    with pytest.raises(ValueError, match="STOCK_DESK_CLAUDE_RUNNER"):
        config.resolve_claude_runner(raw)


def test_default_runner_cli_vs_api(monkeypatch):
    monkeypatch.setattr(config, "CLAUDE_RUNNER", "cli")
    assert analyst.default_runner().__name__ == "run_cli"

    seen = {}

    def fake_api(prompt, schema, model=None, **kw):
        seen["called"] = True
        return analyst._cli_success_envelope(structured=GOOD)

    monkeypatch.setattr(config, "CLAUDE_RUNNER", "api")
    monkeypatch.setattr(analyst, "run_claude_api", fake_api)
    runner = analyst.default_runner()
    assert runner.__name__ == "run_api"
    out = runner("p", {"type": "object"})
    assert seen["called"] and json.loads(out)["structured_output"]["action"] == "buy"


@pytest.mark.parametrize("raw", ["anthropic", "foo", ""])
def test_default_runner_rejects_invalid_claude_runner(monkeypatch, raw):
    monkeypatch.setattr(config, "CLAUDE_RUNNER", raw)
    with pytest.raises(ValueError, match="STOCK_DESK_CLAUDE_RUNNER"):
        analyst.default_runner()


def test_analyze_ticker_uses_default_runner_when_api_selected(monkeypatch):
    monkeypatch.setattr(config, "CLAUDE_RUNNER", "api")

    def fake_api(prompt, schema, model=None, **kw):
        return analyst._cli_success_envelope(structured=GOOD)

    monkeypatch.setattr(analyst, "run_claude_api", fake_api)
    a = analyst.analyze_ticker("AAA", {"news": []}, {"cash_pct": 1.0}, [], [])
    assert a.action == "buy"
