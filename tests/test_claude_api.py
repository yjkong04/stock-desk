"""Offline unit tests for the Anthropic Messages API runner. No live network calls."""
from __future__ import annotations

import json

import pytest
import requests

from desk import analyst, config, hosted_analyst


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


def text_body(text: str) -> dict:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
    }


def json_body(payload: dict) -> dict:
    body = text_body(json.dumps(payload))
    body["content"].insert(0, {"type": "thinking", "thinking": "", "signature": "sig"})
    return body


GOOD = {
    "summary": "Revenue grew.", "action": "buy", "size_pct": 0.08, "thesis": "Growth.",
    "evidence": [{"url": "https://news.example/1", "claim": "Revenue up 10%"}],
    "risks": ["Valuation"], "confidence": "medium", "invalidation": "Next quarter revenue falls.",
}


def test_run_claude_api_parses_structured_output():
    session = FakeApiSession(FakeApiResponse(200, json_body(GOOD)))
    schema = analyst.TickerAnalysis.model_json_schema()
    raw = analyst.run_claude_api("hello", schema, session=session, api_key=SECRET)
    parsed = analyst.parse_cli_output(raw, structured=True)
    assert isinstance(parsed, dict)
    assert analyst.TickerAnalysis.model_validate(parsed).size_pct == 0.08
    call = session.calls[0]
    assert call["url"] == config.ANTHROPIC_API_URL
    assert call["json"]["model"] == config.ANTHROPIC_MODEL
    assert "tools" not in call["json"] and "tool_choice" not in call["json"]
    assert call["json"]["output_config"]["format"]["type"] == "json_schema"
    assert call["headers"]["x-api-key"] == SECRET
    assert "anthropic-version" in call["headers"]


@pytest.mark.parametrize("model_cls", [analyst.TickerAnalysis, hosted_analyst.HostedCardAnalysis])
def test_sent_schema_fits_structured_output_rules(model_cls):
    schema = model_cls.model_json_schema()
    session = FakeApiSession(FakeApiResponse(200, json_body(GOOD)))
    analyst.run_claude_api("hello", schema, session=session, api_key=SECRET)
    sent = session.calls[0]["json"]["output_config"]["format"]["schema"]
    assert sent["additionalProperties"] is False
    assert sent["$defs"]["Evidence"]["additionalProperties"] is False
    assert sent["properties"]["evidence"]["items"] == {"$ref": "#/$defs/Evidence"}
    assert sent["required"] == schema["required"]
    assert sent["properties"]["confidence"]["enum"] == ["low", "medium", "high"]
    assert schema == model_cls.model_json_schema()  # the caller's schema is untouched


def test_numeric_bounds_become_a_hint_and_stay_enforced_by_pydantic():
    sent = analyst._api_schema(analyst.TickerAnalysis.model_json_schema())["properties"]["size_pct"]
    assert "minimum" not in sent and "maximum" not in sent
    assert sent["description"] == "{maximum: 0.2, minimum: 0}"
    with pytest.raises(analyst.ValidationError):
        analyst.TickerAnalysis.model_validate(dict(GOOD, size_pct=0.9))


def test_api_schema_keeps_supported_keywords_and_property_names():
    sent = analyst._api_schema({
        "type": "object",
        "properties": {
            "minimum": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3,
                        "description": "List."},
            "when": {"oneOf": [{"type": "string", "format": "date"}, {"type": "string", "format": "odd"}]},
        },
    })
    assert sent["properties"]["minimum"] == {"type": "array", "items": {"type": "string"}, "minItems": 1,
                                             "description": "List. {maxItems: 3}"}
    assert sent["properties"]["when"] == {"anyOf": [{"type": "string", "format": "date"},
                                                    {"type": "string", "description": '{format: "odd"}'}]}


@pytest.mark.parametrize("var, model_id", [
    ("STOCK_DESK_ANTHROPIC_MODEL", "claude-sonnet-5-6"),
    ("STOCK_DESK_ANTHROPIC_OPUS_MODEL", "claude-opus-5-6"),
])
def test_default_models_are_current(var, model_id):
    # Read the source so a developer's own override in `.env` doesn't fail this test.
    assert f'"{var}", "{model_id}"' in (config.ROOT / "desk" / "config.py").read_text()
    assert f"{var}={model_id}" in (config.ROOT / ".env.example").read_text()


def test_run_claude_api_maps_sonnet_alias_to_configured_model(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_MODEL", "claude-sonnet-test-id")
    session = FakeApiSession(FakeApiResponse(200, json_body(GOOD)))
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


@pytest.mark.parametrize("content, message", [
    ([], "no content"),
    ([{"type": "thinking", "thinking": ""}], "text block"),
    ([{"type": "text", "text": "{not json"}], "valid JSON"),
    ([{"type": "text", "text": "[1, 2]"}], "JSON object"),
])
def test_run_claude_api_unusable_structured_content_is_claude_error(content, message):
    session = FakeApiSession(FakeApiResponse(200, dict(text_body(""), content=content)))
    with pytest.raises(analyst.ClaudeError, match=message):
        analyst.run_claude_api("hello", {"type": "object"}, session=session, api_key=SECRET)


def test_run_claude_api_reads_json_from_the_last_text_block():
    body = json_body(GOOD)
    body["content"].insert(1, {"type": "text", "text": '{"summary": "unfin'})
    session = FakeApiSession(FakeApiResponse(200, body))
    raw = analyst.run_claude_api("hello", {"type": "object"}, session=session, api_key=SECRET)
    assert analyst.parse_cli_output(raw, structured=True) == GOOD


@pytest.mark.parametrize("schema", [{"type": "object"}, None])
@pytest.mark.parametrize("reason, message", [
    ("max_tokens", "token limit"), ("refusal", "refused"), ("pause_turn", "pause_turn"),
])
def test_run_claude_api_unfinished_answer_is_claude_error(schema, reason, message):
    session = FakeApiSession(FakeApiResponse(200, dict(json_body(GOOD), stop_reason=reason)))
    with pytest.raises(analyst.ClaudeError, match=message) as ei:
        analyst.run_claude_api("hello", schema, session=session, api_key=SECRET)
    assert not isinstance(ei.value, analyst.TransientClaudeError)


def test_run_claude_api_schema_enforcement_failure_is_transient():
    body = dict(text_body(""), content=[], stop_reason="schema_enforcement_failed")
    session = FakeApiSession(FakeApiResponse(200, body))
    with pytest.raises(analyst.TransientClaudeError):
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
    assert "output_config" not in session.calls[0]["json"]


def test_resolve_claude_runner_unset_defaults_to_cli():
    assert config.resolve_claude_runner(None) == "cli"


def test_resolve_claude_runner_accepts_cli_and_api():
    assert config.resolve_claude_runner("cli") == "cli"
    assert config.resolve_claude_runner("api") == "api"
    assert config.resolve_claude_runner(" API ") == "api"
    assert config.resolve_claude_runner("xai") == "xai"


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
