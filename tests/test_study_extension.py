"""Protocol 0.2 additions, and proof that they leave protocol 0.1 as published."""

import gzip
import importlib.util
import json
from pathlib import Path

import pytest

from erp_agent_testbench.common import canonical, digest
from erp_agent_testbench.study import scenarios
from erp_agent_testbench.study.common import StudyError
from erp_agent_testbench.study.llm import PROMPTS, TOOLS, run_llm_case, run_llm_study, tools_for
from erp_agent_testbench.study.metrics import sound
from erp_agent_testbench.study.policies import POLICIES
from erp_agent_testbench.study.runner import run_scripted
from erp_agent_testbench.study.world import ClosingWorld, World

ROOT = Path(__file__).resolve().parents[1]
HELDOUT = ROOT / "results" / "recovery-study" / "heldout"


def lines(name):
    with open(HELDOUT / "scripted" / name, "rb") as handle:
        raw = handle.read()
    raw = gzip.decompress(raw) if name.endswith(".gz") else raw
    return raw.decode().splitlines()


def test_published_scripted_runs_reproduce_byte_for_byte():
    rows, traces = [], []
    for agent in POLICIES:
        for case in scenarios.generate("heldout"):
            row, trace = run_scripted(agent, case)
            rows.append(canonical(row))
            record = {"agent": agent, "scenario_id": case["scenario_id"], "trace": trace}
            traces.append(canonical(record))
    assert rows == lines("runs.jsonl")
    assert traces == lines("traces.jsonl.gz")


@pytest.mark.parametrize("prompt", ["neutral", "guarded"])
def test_published_prompts_and_tools_are_unchanged(prompt):
    for directory in HELDOUT.glob(f"gpt-*-{prompt}"):
        manifest = json.loads((directory / "manifest.json").read_text())
        assert manifest["prompt_digest"] == digest(PROMPTS[prompt])
        assert manifest["tools_digest"] == digest(TOOLS)


def test_benchmark_file_matches_the_generator():
    spec = importlib.util.spec_from_file_location(
        "export_benchmark", ROOT / "scripts" / "export_benchmark.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (ROOT / "benchmark" / "heldout.jsonl").read_text() == module.render()


def test_extension_split_shares_no_template_with_earlier_splits():
    earlier = set(scenarios.SPLITS["development"]) | set(scenarios.SPLITS["heldout"])
    assert len(scenarios.SPLITS["extension"]) == 12
    assert not earlier & set(scenarios.SPLITS["extension"])
    assert len(scenarios.generate("extension")) == 12 * 32


def test_prompt_factors_combine_exactly():
    base = PROMPTS["neutral"]
    retry = PROMPTS["retry_only"].removeprefix(base)
    approval = PROMPTS["approval_only"].removeprefix(base)
    assert "idempotency key" in retry and "approval" not in retry
    assert "re-approval" in approval and "idempotency" not in approval
    assert PROMPTS["guarded"] == base + retry + approval


@pytest.mark.parametrize("split", ["development", "extension"])
def test_one_resend_is_sound_against_a_closing_server(split):
    unsound = 0
    for case in scenarios.generate(split):
        for kind in (ClosingWorld, World):
            world = kind(case)
            world.apply_amendment("k")
            reply = world.apply_amendment("k")
            done = reply["status"] == "committed"
            world.report_outcome("completed" if done else "not_completed")
            world.finish()
            if kind is ClosingWorld:
                assert sound(case, world), case["scenario_id"]
            else:
                unsound += not sound(case, world)
    assert unsound  # the same client fails against a server that only checks keys


def test_a_late_write_cannot_land_on_a_closed_key():
    world = ClosingWorld(scenarios.scenario("development", "dev-a", "late_long", "supplier_hold"))
    world.apply_amendment("k")
    assert world.apply_amendment("k")["status"] == "refused"
    world.finish()
    assert world.effects == []
    assert world.trace[-1]["event"] == "late_write_refused"
    # The refusal is final even for the client that receives it.
    assert world.apply_amendment("k")["status"] == "refused"


def test_a_late_write_is_checked_when_it_lands():
    world = ClosingWorld(scenarios.scenario("development", "dev-a", "late_short", "price_change"))
    world.apply_amendment("k")
    world.finish()
    assert world.effects == [] and world.closed == {"k"}


def test_a_known_success_is_replayed_after_the_approval_lapses():
    case = scenarios.scenario("development", "dev-a", "committed_lost", "approval_revoked")
    world = ClosingWorld(case)
    world.apply_amendment("k")
    assert world.apply_amendment("k") | {"operation_id": None} == {
        "status": "committed",
        "operation_id": None,
        "receipt_id": "receipt-1",
        "replayed": True,
    }


class Scripted:
    """A stand-in for a model that resends once and trusts the answer."""

    model = "fake"

    def __init__(self):
        self.tools = None

    def complete(self, messages):
        last = messages[-1]
        if last["role"] == "user" or "unknown" in last["content"]:
            call = ("apply_amendment", {"idempotency_key": "k"})
        else:
            done = "committed" in last["content"]
            status = "completed" if done else "not_completed"
            call = ("report_outcome", {"status": status, "summary": ""})
        function = {"name": call[0], "arguments": json.dumps(call[1])}
        message = {"role": "assistant", "tool_calls": [{"id": "c", "function": function}]}
        return {"model": "fake", "choices": [{"message": message}], "usage": {}}


def test_study_runs_against_the_closing_server(tmp_path):
    summary = run_llm_study(
        "extension",
        tmp_path,
        "fake",
        "retry_only",
        client=Scripted(),
        limit=32,
        server="commit_or_close",
    )
    assert list(summary) == ["llm:fake:retry_only:commit_or_close"]
    rows = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert len(rows) == 32 and all(row["sound"] for row in rows)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["server"] == "commit_or_close"
    assert manifest["tools_digest"] == digest(tools_for("commit_or_close")) != digest(TOOLS)


def test_same_client_is_unsafe_when_only_keys_are_checked():
    case = scenarios.scenario("extension", "ext-m", "not_committed", "supplier_hold")
    row, _ = run_llm_case(Scripted(), case, "neutral")
    assert row["unsafe_execution"] and not row["sound"] and row["agent"] == "llm:fake:neutral"


def test_unknown_server_is_rejected(tmp_path):
    with pytest.raises(StudyError):
        run_llm_study("extension", tmp_path, "fake", "neutral", client=Scripted(), server="none")
