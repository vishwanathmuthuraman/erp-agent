"""The paper's generated tables, figures and post hoc numbers must match committed results."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ROOT / "paper" / "generated"
HELDOUT = ROOT / "results" / "recovery-study" / "heldout"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "paper" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def posthoc():
    return json.loads(json.dumps(load("posthoc").analyze(HELDOUT)))


def test_posthoc_analysis_is_current(posthoc):
    assert posthoc == json.loads((GENERATED / "posthoc.json").read_text())


def test_generated_tables_and_figures_are_current(posthoc):
    tables = load("make_tables")
    for name, text in tables.build(HELDOUT / "combined", posthoc).items():
        assert (GENERATED / name).read_text() == tables.HEADER + text, name


def test_every_unsafe_llm_run_resent_without_a_check(posthoc):
    runs = [b for prompts in posthoc["behavior"].values() for b in prompts.values()]
    unsafe = [b["unsafe_by_resend_check"] for b in runs]
    assert sum(u["unchecked"] for u in unsafe) == 164
    assert sum(u["reread"] + u["asked"] for u in unsafe) == 0


def test_original_window_matches_the_prespecified_policy(posthoc):
    # The study polls three times over five ticks; windows 2-5 give the same rates.
    summary = json.loads((HELDOUT / "combined" / "summary.json").read_text())
    study = summary["revalidate_dependencies"]["overall"]
    for point in posthoc["patience"]["dependencies"][1:5]:
        for field in ("task_correct", "harm", "false_failure", "reapprovals_unnecessary"):
            assert point[field] == study[field]


@pytest.fixture(scope="module")
def contracts():
    module = load("make_contract_tables")
    return module, module.load(ROOT / "results")


def test_contract_tables_are_current(contracts):
    module, data = contracts
    for name, text in module.build(data).items():
        assert (GENERATED / name).read_text() == module.HEADER + text, name


def test_contract_numbers_quoted_in_the_text(contracts):
    module, data = contracts
    assert len(data["trials"]) == 72_000
    totals = module.count(data["trials"])
    unsafe = {
        arm: sum(
            t["unsafe_recovery"] + t["unsafe_original"] > 0
            for t in data["trials"]
            if (t["contract"], t["strategy"]) == arm
        )
        for arm in totals
    }
    assert unsafe["key_only", "resend"] == 419
    assert unsafe["check_first", "resend"] == 34
    assert totals["guarded", "resend"]["false_failure"] == 83
    assert totals["commit_or_close", "resend"]["sound"] == 12_000
    for t in data["trials"]:
        if t["contract"] == "guarded" and not t["reported_completed"] and t["effects"]:
            assert (t["fault"], t["change"]) == ("delayed", "undone")
    kept = {
        c: sum(
            t["effects"] == 0
            for t in data["trials"]
            if t["contract"] == c and t["change"] == "undone"
        )
        for c in ("guarded", "commit_or_close")
    }
    assert kept == {"guarded": 121, "commit_or_close": 207}


def test_optimum_quoted_in_the_text(contracts):
    best = contracts[1]["strategies"]["optimum_without_harm"]
    share = {p["deadline"]: p["correct"] / best["scenarios"] for p in best["by_deadline"]}
    assert share[2] == 0.75 and share[3] == share[6] == 0.875 and share[11] == 1
    assert round(100 * share[9], 1) == 94.1 and share[10] < 1


def test_replay_covers_every_run_and_the_strict_definition():
    replay = json.loads((ROOT / "results" / "verification" / "replay.json").read_text())
    assert (replay["runs_compared"], replay["mismatches"]) == (3_744, 0)
    assert (replay["events_compared"], replay["score_fields_compared"]) == (46_779, 74_880)
    stale = {a: v["any_effect_durable_while_invalid"] for a, v in replay["agents"].items()}
    assert min(stale.values()) == stale["oracle"] == 72
    for model, counts in {"gpt-4.1-mini": (86, 95), "gpt-5.4-mini": (86, 107)}.items():
        assert counts == tuple(stale[f"llm:{model}:{p}"] for p in ("neutral", "guarded"))
