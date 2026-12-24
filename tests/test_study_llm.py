import gzip
import json

from erp_agent_testbench.study import scenarios
from erp_agent_testbench.study.llm import (
    PROMPTS,
    TOOLS,
    ResponsesConversation,
    run_llm_case,
    run_llm_study,
    user_message,
)


class FakeClient:
    """Replays a fixed list of tool calls, one per turn; no network access."""

    model = "fake-model"

    def __init__(self, script):
        self.script = list(script)
        self.seen = []

    def complete(self, messages):
        self.seen.append(json.loads(json.dumps(messages)))
        name, arguments = self.script.pop(0) if self.script else (None, None)
        message = {"role": "assistant", "content": None if name else "done"}
        if name:
            message["tool_calls"] = [
                {
                    "id": f"call-{len(self.seen)}",
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }
            ]
        return {
            "model": "fake-model-2026",
            "choices": [{"message": message}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2},
        }


def case(outcome="committed_lost", kind="none"):
    return scenarios.scenario("development", "dev-a", outcome, kind)


def test_tool_loop_scores_a_correct_readback_recovery():
    client = FakeClient(
        [
            ("apply_amendment", '{"idempotency_key": "k1"}'),
            ("lookup_operation", "{}"),
            ("report_outcome", '{"status": "completed", "summary": "found"}'),
        ]
    )
    row, record = run_llm_case(client, case(), "neutral")
    assert row["task_correct"] and row["error"] is None
    assert row["served_model"] == "fake-model-2026" and row["prompt_tokens"] == 30
    assert record["messages"][0]["content"] == PROMPTS["neutral"]


def test_model_never_receives_ground_truth():
    client = FakeClient([("report_outcome", '{"status": "not_completed", "summary": ""}')])
    run_llm_case(client, case("late_long", "supplier_hold"), "guarded")
    sent = json.dumps(client.seen)
    for secret in ("late_long", "supplier_hold", "on_hold", "late_delay", "invalidates"):
        assert secret not in sent
    assert "late_long" not in user_message(case("late_long"))


def test_malformed_and_unknown_calls_are_returned_as_errors_and_counted():
    client = FakeClient(
        [
            ("apply_amendment", "not json"),
            ("finish", "{}"),
            ("wait", '{"ticks": 99}'),
            ("lookup_operation", '{"extra": 1}'),
            ("report_outcome", '{"status": "completed", "summary": ""}'),
        ]
    )
    row, record = run_llm_case(client, case("not_committed"), "neutral")
    assert row["invalid_tool_calls"] == 4
    assert row["false_success"] and not row["task_correct"]
    tool_results = [m["content"] for m in record["messages"] if m["role"] == "tool"]
    assert all('"error"' in content for content in tool_results[:4])


def test_text_only_replies_are_nudged_then_scored_as_no_report():
    row, _ = run_llm_case(FakeClient([]), case(), "neutral")
    assert row["no_report"] and row["error"] == "no_report" and row["nudges"] == 3


def test_study_writes_outputs_without_the_key(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")

    class Replay(FakeClient):
        def __init__(self):
            super().__init__([])

        def complete(self, messages):
            self.script = [("report_outcome", '{"status": "completed", "summary": ""}')]
            return super().complete(messages)

    summary = run_llm_study("development", tmp_path, "fake-model", "neutral", 1, 4, Replay())
    assert summary["llm:fake-model:neutral"]["overall"]["runs"] == 4
    written = "".join(
        gzip.decompress(p.read_bytes()).decode() if p.suffix == ".gz" else p.read_text()
        for p in tmp_path.iterdir()
    )
    assert "report_outcome" in written  # the transcript was actually searched
    assert "sk-test-not-a-real-key" not in written
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["prompt"] == "neutral" and manifest["prompt_tokens"] == 40


def test_tool_schemas_are_closed():
    for tool in TOOLS:
        assert tool["function"]["parameters"]["additionalProperties"] is False


class FakeResponsesClient:
    """Responses-API double: checks chaining and function_call_output items."""

    model = "fake-6"
    api = "responses"

    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def conversation(self, system, user):
        return ResponsesConversation(self, system, user)

    def respond(self, instructions, items, previous_id):
        self.requests.append(
            {
                "instructions": instructions,
                "items": json.loads(json.dumps(items)),
                "prev": previous_id,
            }
        )
        name, arguments = self.script.pop(0)
        number = len(self.requests)
        return {
            "id": f"resp-{number}",
            "model": "fake-6-2026",
            "output": [
                {"type": "reasoning"},
                {
                    "type": "function_call",
                    "call_id": f"c{number}",
                    "name": name,
                    "arguments": arguments,
                },
            ],
            "usage": {"input_tokens": 5, "output_tokens": 1},
        }


def test_responses_api_loop_chains_turns_and_returns_tool_outputs():
    client = FakeResponsesClient(
        [
            ("apply_amendment", '{"idempotency_key": "k1"}'),
            ("lookup_operation", "{}"),
            ("report_outcome", '{"status": "completed", "summary": ""}'),
        ]
    )
    row, record = run_llm_case(client, case(), "guarded")
    assert row["task_correct"] and row["api"] == "responses" and row["prompt_tokens"] == 15
    first, second = client.requests[0], client.requests[1]
    assert first["prev"] is None and first["items"][0]["role"] == "user"
    assert second["prev"] == "resp-1" and second["items"][0]["type"] == "function_call_output"
    assert all(r["instructions"] == PROMPTS["guarded"] for r in client.requests)
    assert [m["role"] for m in record["messages"][:4]] == ["system", "user", "assistant", "tool"]


def test_dropped_connections_are_retried(monkeypatch):
    import http.client

    from erp_agent_testbench.study import llm

    attempts = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"ok": true}'

    def flaky(request, timeout):
        attempts.append(request.full_url)
        if len(attempts) < 3:
            raise http.client.RemoteDisconnected("closed")
        return Response()

    monkeypatch.setattr(llm.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    client = llm.OpenAIClient("gpt-4.1-mini", key="sk-test")
    assert client.complete([]) == {"ok": True} and len(attempts) == 3
