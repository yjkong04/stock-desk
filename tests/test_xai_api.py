"""Offline unit tests for the xAI / Grok chat-completions runner. No live network calls."""
from __future__ import annotations

import json

import pytest
import requests

from desk import analyst, config, hosted_analyst


SECRET = "xai-test-secret-do-not-leak"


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


def xai_body(content: str, *, finish_reason: str = "stop") -> dict:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": content},
            "finish_reason": finish_reason,
        }],
    }


def xai_json(payload: dict, **kw) -> dict:
    return xai_body(json.dumps(payload), **kw)


GOOD = {
    "summary": "Revenue grew.", "action": "buy", "size_pct": 0.08, "thesis": "Growth.",
    "evidence": [{"url": "https://news.example/1", "claim": "Revenue up 10%"}],
    "risks": ["Valuation"], "confidence": "medium", "invalidation": "Next quarter revenue falls.",
}

HOSTED_GOOD = {
    "call": "beat", "confidence": "medium", "thesis": "Orders improved.",
    "evidence": [{"url": "https://news.example/1", "claim": "Orders up"}],
    "invalidation": "Orders fall before the next open.", "risks": ["Demand slows."],
}


def test_run_xai_api_parses_structured_output():
    session = FakeApiSession(FakeApiResponse(200, xai_json(GOOD)))
    schema = analyst.TickerAnalysis.model_json_schema()
    raw = analyst.run_xai_api("hello", schema, session=session, api_key=SECRET)
    parsed = analyst.parse_cli_output(raw, structured=True)
    assert isinstance(parsed, dict)
    assert analyst.TickerAnalysis.model_validate(parsed).size_pct == 0.08
    call = session.calls[0]
    assert call["url"] == config.XAI_API_URL
    assert call["json"]["model"] == config.XAI_MODEL
    assert "tools" not in call["json"] and "tool_choice" not in call["json"]
    rf = call["json"]["response_format"]
    assert rf["type"] == "json_schema"
    assert rf["json_schema"]["name"] == "analysis"
    assert rf["json_schema"]["strict"] is True
    assert rf["json_schema"]["schema"]["additionalProperties"] is False
    assert call["headers"]["Authorization"] == f"Bearer {SECRET}"


@pytest.mark.parametrize("model_cls", [analyst.TickerAnalysis, hosted_analyst.HostedCardAnalysis])
def test_xai_sent_schema_has_additional_properties_false(model_cls):
    schema = model_cls.model_json_schema()
    session = FakeApiSession(FakeApiResponse(200, xai_json(GOOD if model_cls is analyst.TickerAnalysis else HOSTED_GOOD)))
    analyst.run_xai_api("hello", schema, session=session, api_key=SECRET)
    sent = session.calls[0]["json"]["response_format"]["json_schema"]["schema"]
    assert sent["additionalProperties"] is False
    assert sent["$defs"]["Evidence"]["additionalProperties"] is False
    assert schema == model_cls.model_json_schema()


@pytest.mark.parametrize("var, model_id", [
    ("STOCK_DESK_XAI_MODEL", "grok-4-fast-reasoning"),
    ("STOCK_DESK_XAI_OPUS_MODEL", "grok-4"),
])
def test_default_xai_models_are_current(var, model_id):
    assert f'"{var}", "{model_id}"' in (config.ROOT / "desk" / "config.py").read_text()
    assert f"{var}={model_id}" in (config.ROOT / ".env.example").read_text()


def test_run_xai_api_maps_sonnet_alias_to_configured_model(monkeypatch):
    monkeypatch.setattr(config, "XAI_MODEL", "grok-fast-test-id")
    session = FakeApiSession(FakeApiResponse(200, xai_json(GOOD)))
    analyst.run_xai_api("hello", {"type": "object"}, model="sonnet",
                        session=session, api_key=SECRET)
    assert session.calls[0]["json"]["model"] == "grok-fast-test-id"
    assert analyst.xai_model_id("sonnet") == "grok-fast-test-id"
    assert analyst.xai_model_id("grok-already-explicit") == "grok-already-explicit"


def test_run_xai_api_maps_opus_alias(monkeypatch):
    monkeypatch.setattr(config, "XAI_OPUS_MODEL", "grok-opus-test-id")
    assert analyst.xai_model_id("opus") == "grok-opus-test-id"


@pytest.mark.parametrize("status", [401, 403, 400])
def test_run_xai_api_auth_and_bad_request_are_claude_error(status):
    session = FakeApiSession(FakeApiResponse(status, {"error": {"message": f"nope {status}"}}))
    with pytest.raises(analyst.ClaudeError) as ei:
        analyst.run_xai_api("hello", {"type": "object"}, session=session, api_key=SECRET)
    assert not isinstance(ei.value, analyst.TransientClaudeError)
    assert SECRET not in str(ei.value)


def test_run_xai_api_missing_key_is_claude_error(monkeypatch):
    monkeypatch.setattr(config, "XAI_API_KEY", "")
    with pytest.raises(analyst.ClaudeError, match="XAI_API_KEY"):
        analyst.run_xai_api("hello", {"type": "object"}, session=FakeApiSession(), api_key="")


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504, 529])
def test_run_xai_api_retryable_http_is_transient(status):
    session = FakeApiSession(FakeApiResponse(status, {"error": {"message": "busy"}}))
    with pytest.raises(analyst.TransientClaudeError):
        analyst.run_xai_api("hello", {"type": "object"}, session=session, api_key=SECRET)


@pytest.mark.parametrize("exc", [
    requests.Timeout("timed out"),
    requests.ConnectionError("connection reset"),
])
def test_run_xai_api_network_errors_are_transient(exc):
    session = FakeApiSession(raise_on_post=exc)
    with pytest.raises(analyst.TransientClaudeError):
        analyst.run_xai_api("hello", {"type": "object"}, session=session, api_key=SECRET)


@pytest.mark.parametrize("content, message", [
    ("", "valid JSON"),
    ("{not json}", "valid JSON"),
    ("[1, 2]", "JSON object"),
])
def test_run_xai_api_unusable_structured_content_is_claude_error(content, message):
    session = FakeApiSession(FakeApiResponse(200, xai_body(content)))
    with pytest.raises(analyst.ClaudeError, match=message):
        analyst.run_xai_api("hello", {"type": "object"}, session=session, api_key=SECRET)


def test_run_xai_api_missing_choices_is_claude_error():
    session = FakeApiSession(FakeApiResponse(200, {"choices": []}))
    with pytest.raises(analyst.ClaudeError, match="no choices"):
        analyst.run_xai_api("hello", {"type": "object"}, session=session, api_key=SECRET)


@pytest.mark.parametrize("schema", [{"type": "object"}, None])
@pytest.mark.parametrize("reason, message", [
    ("length", "token limit"),
    ("content_filter", "content filter"),
    ("other", "other"),
])
def test_run_xai_api_unfinished_answer_is_claude_error(schema, reason, message):
    content = json.dumps(GOOD) if schema is not None else "Quiet night."
    session = FakeApiSession(FakeApiResponse(200, xai_body(content, finish_reason=reason)))
    with pytest.raises(analyst.ClaudeError, match=message) as ei:
        analyst.run_xai_api("hello", schema, session=session, api_key=SECRET)
    assert not isinstance(ei.value, analyst.TransientClaudeError)


def test_run_xai_api_malformed_json_body_is_claude_error():
    session = FakeApiSession(FakeApiResponse(200, bad_json=True))
    with pytest.raises(analyst.ClaudeError):
        analyst.run_xai_api("hello", {"type": "object"}, session=session, api_key=SECRET)


def test_run_xai_api_never_leaks_key_in_error_text():
    session = FakeApiSession(FakeApiResponse(
        401, {"error": {"message": f"invalid key {SECRET} presented"}}))
    with pytest.raises(analyst.ClaudeError) as ei:
        analyst.run_xai_api("hello", {"type": "object"}, session=session, api_key=SECRET)
    assert SECRET not in str(ei.value)
    assert SECRET not in repr(ei.value)


def test_run_xai_api_plain_text_when_schema_is_none():
    session = FakeApiSession(FakeApiResponse(200, xai_body("  Quiet night.  ")))
    raw = analyst.run_xai_api("digest please", None, session=session, api_key=SECRET)
    assert analyst.parse_cli_output(raw, structured=False) == "Quiet night."
    assert "tools" not in session.calls[0]["json"]
    assert "response_format" not in session.calls[0]["json"]


def test_resolve_claude_runner_accepts_xai():
    assert config.resolve_claude_runner("xai") == "xai"
    assert config.resolve_claude_runner(" XAI ") == "xai"


def test_default_runner_xai(monkeypatch):
    seen = {}

    def fake_xai(prompt, schema, model=None, **kw):
        seen["called"] = True
        return analyst._cli_success_envelope(structured=GOOD)

    monkeypatch.setattr(config, "CLAUDE_RUNNER", "xai")
    monkeypatch.setattr(analyst, "run_xai_api", fake_xai)
    runner = analyst.default_runner()
    assert runner.__name__ == "run_xai"
    out = runner("p", {"type": "object"})
    assert seen["called"] and json.loads(out)["structured_output"]["action"] == "buy"


def test_analyze_ticker_uses_default_runner_when_xai_selected(monkeypatch):
    monkeypatch.setattr(config, "CLAUDE_RUNNER", "xai")

    def fake_xai(prompt, schema, model=None, **kw):
        return analyst._cli_success_envelope(structured=GOOD)

    monkeypatch.setattr(analyst, "run_xai_api", fake_xai)
    a = analyst.analyze_ticker("AAA", {"news": []}, {"cash_pct": 1.0}, [], [])
    assert a.action == "buy"


def test_analyze_hosted_card_through_run_xai_api():
    session = FakeApiSession(FakeApiResponse(200, xai_json(HOSTED_GOOD)))
    data = {"news": [{"url": "https://news.example/1", "headline": "Orders up", "summary": "Orders improved."}]}
    runner = lambda prompt, schema: analyst.run_xai_api(
        prompt, schema, session=session, api_key=SECRET
    )
    a = hosted_analyst.analyze_hosted_card(
        "AAA", data, allowed_urls={"https://news.example/1"}, runner=runner
    )
    assert a.call == "beat"
    assert session.calls
    rf = session.calls[0]["json"]["response_format"]
    assert rf["json_schema"]["strict"] is True
    assert rf["json_schema"]["schema"]["additionalProperties"] is False
