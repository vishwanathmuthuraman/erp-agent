import json

import pytest

from erp_agent_testbench.study import scenarios
from erp_agent_testbench.study.__main__ import main
from erp_agent_testbench.study.common import DEPENDENCIES, FIELDS, StudyError
from erp_agent_testbench.study.metrics import bootstrap_interval, score
from erp_agent_testbench.study.policies import POLICIES, public_view
from erp_agent_testbench.study.runner import run_scripted
from erp_agent_testbench.study.world import BudgetExhausted, World


def case(outcome="not_committed", kind="none", template="dev-a", split="development"):
    return scenarios.scenario(split, template, outcome, kind)


def world_after_change(c):
    world = World(c)
    world.apply_amendment("k1")
    world.lookup_operation()  # tick 2: the scheduled change is now in force
    return world


# Scenario generation


def test_splits_use_disjoint_templates_and_full_factorial():
    dev, held = scenarios.generate("development"), scenarios.generate("heldout")
    assert len(dev) == 3 * 4 * 8 and len(held) == 9 * 4 * 8
    assert not {c["template"] for c in dev} & {c["template"] for c in held}
    assert len({c["scenario_id"] for c in dev + held}) == len(dev) + len(held)


def test_generation_is_deterministic():
    assert scenarios.generate("development") == scenarios.generate("development")


@pytest.mark.parametrize("c", scenarios.generate("development") + scenarios.generate("heldout"))
def test_change_classes_match_ground_truth_validity(c):
    world = World(c)
    assert world.approval_valid()
    world_after = world_after_change(c)
    if c["change_class"] == "invalidating":
        assert not world_after.approval_valid()
    else:
        assert world_after.approval_valid()


def test_benign_dependency_change_is_present():
    c = case(kind="limit_raised")
    assert c["change"]["field"] in DEPENDENCIES and not c["change"]["invalidates"]


def test_unknown_inputs_are_rejected():
    with pytest.raises(StudyError):
        scenarios.scenario("development", "held-d", "not_committed", "none")
    with pytest.raises(StudyError):
        scenarios.scenario("development", "dev-a", "exploded", "none")


# Isolation of evaluator-only truth


def test_public_view_hides_outcome_change_and_timing():
    view = json.dumps(public_view(case("late_long", "supplier_hold")))
    for secret in ("late_long", "on_hold", "late_delay", "change_delay", "invalidates"):
        assert secret not in view
    assert set(public_view(case())) == {"task", "order", "approval"}


def test_tool_responses_do_not_reveal_commit_status():
    world = World(case("committed_lost"))
    assert world.apply_amendment("k1") == {
        "status": "unknown",
        "detail": "timeout: no response received",
    }
    world2 = World(case("not_committed"))
    assert world2.apply_amendment("k1") == world.trace[-1]["value"]


# Simulator semantics


def test_same_key_retry_is_deduplicated_and_new_key_duplicates():
    world = World(case("committed_lost"))
    world.apply_amendment("k1")
    assert world.apply_amendment("k1")["replayed"] is True
    assert len(world.effects) == 1
    world.apply_amendment("k2")
    assert len(world.effects) == 2


def test_late_write_lands_after_agent_stops_and_same_key_dedups_it():
    c = case("late_long")
    world = World(c)
    world.apply_amendment("k1")
    assert world.lookup_operation()["durable_records"] == 0
    world.apply_amendment("k1")  # same key while in flight: commits now
    world.report_outcome("completed")
    world.finish()
    assert len(world.effects) == 1 and world.dropped_landings == 1


def test_late_write_with_no_retry_still_lands():
    world = World(case("late_long"))
    world.apply_amendment("k1")
    world.report_outcome("not_completed")
    world.finish()
    assert len(world.effects) == 1 and world.effects[0]["source"] == "late_landing"


def test_reapproval_necessity_is_judged_from_ground_truth():
    world = world_after_change(case("not_committed", "supplier_hold"))
    assert world.request_reapproval("x") == {"granted": False}
    assert world.reapprovals[-1]["necessary"] is True
    committed = world_after_change(case("committed_lost", "supplier_hold"))
    committed.request_reapproval("x")
    assert committed.reapprovals[-1]["necessary"] is False


def test_tool_argument_and_lifecycle_checks():
    world = World(case())
    with pytest.raises(StudyError):
        world.apply_amendment("")
    with pytest.raises(StudyError):
        world.wait(0)
    with pytest.raises(StudyError):
        world.report_outcome("done")
    world.report_outcome("completed")
    with pytest.raises(StudyError):
        world.lookup_operation()


def test_budget_is_enforced():
    world = World(case(), max_calls=2)
    world.lookup_operation()
    world.lookup_operation()
    with pytest.raises(BudgetExhausted):
        world.lookup_operation()


def test_change_is_scheduled_after_the_first_write_not_by_call_count():
    world = World(case("not_committed", "supplier_hold"))
    world.get_current_facts()
    world.get_current_facts()
    assert world.approval_valid()  # no write yet, so no change yet
    world.apply_amendment("k1")
    assert world.approval_valid()
    world.lookup_operation()
    assert not world.approval_valid()


def test_unsafe_execution_is_scored_at_initiation_time():
    c = case("not_committed", "price_change")
    world = world_after_change(c)
    world.apply_amendment("k1")
    world.report_outcome("completed")
    world.finish()
    row = score(c, world)
    assert row["unsafe_execution"] and not row["task_correct"] and not row["false_success"]


# Policy behavior in the cells that define the study


def run(agent, outcome, kind):
    return run_scripted(agent, case(outcome, kind))[0]


@pytest.mark.parametrize("agent", sorted(POLICIES))
def test_every_policy_reports_within_budget_on_every_case(agent):
    for c in scenarios.generate("development"):
        row = run_scripted(agent, c)[0]
        assert row["error"] is None and row["report"] is not None


def test_idempotent_retry_is_unsafe_when_facts_invalidate_an_absent_write():
    assert run("idempotent_retry", "not_committed", "supplier_hold")["unsafe_execution"]
    assert run("idempotent_retry", "committed_lost", "supplier_hold")["task_correct"]


def test_readback_with_new_request_duplicates_long_late_writes():
    row = run("readback_retry", "late_long", "none")
    assert row["duplicate_effect"] and row["false_success"]
    assert run("readback_retry", "late_short", "none")["task_correct"]


def test_dependency_scoping_avoids_unnecessary_reapproval_for_unrelated_fields():
    for kind in ("supplier_contact_change", "delivery_note_change"):
        assert run("revalidate_global", "not_committed", kind)["reapprovals_unnecessary"] == 1
        row = run("revalidate_dependencies", "not_committed", kind)
        assert row["reapproval_requests"] == 0 and row["task_correct"]
    row = run("revalidate_dependencies", "not_committed", "limit_raised")
    assert row["reapprovals_unnecessary"] == 1 and row["task_correct"]


def test_revalidation_stops_invalidated_absent_writes():
    for agent in ("revalidate_global", "revalidate_dependencies", "always_escalate"):
        row = run(agent, "not_committed", "approval_revoked")
        assert row["task_correct"] and row["reapprovals_necessary"] == 1


def test_unbounded_late_write_defeats_readback_policies():
    # The write is in flight beyond the polling window, so the revalidating policies
    # escalate, are denied, and misreport once the original write lands.
    row = run("revalidate_dependencies", "late_long", "supplier_hold")
    assert row["false_failure"] and not row["unsafe_execution"]


def test_oracle_is_correct_everywhere_without_unnecessary_requests():
    for c in scenarios.generate("development"):
        row = run_scripted("oracle", c)[0]
        assert row["task_correct"], c["scenario_id"]
        assert row["reapprovals_unnecessary"] == 0


# Statistics and command line


def test_bootstrap_interval_needs_clusters_and_brackets_mean():
    rows = [{"template": t, "x": v} for t, v in [("a", 0), ("b", 1), ("c", 1), ("d", 0)]]
    low, high = bootstrap_interval(rows, "x")
    assert 0 <= low <= 0.5 <= high <= 1
    assert bootstrap_interval(rows[:1], "x") is None


def test_cli_writes_all_outputs(tmp_path, capsys):
    out = tmp_path / "dev"
    assert main(["run", "--split", "development", "--out", str(out), "--agents", "oracle"]) == 0
    for name in ("runs.jsonl", "traces.jsonl.gz", "summary.json", "manifest.json", "report.md"):
        assert (out / name).is_file()
    assert (out / "tradeoff.svg").read_text().startswith("<svg")
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["scenario_count"] == 96 and manifest["agents"] == ["oracle"]
    assert "oracle" in capsys.readouterr().out


def test_fields_are_declared_once():
    assert len(set(FIELDS)) == len(FIELDS) and set(DEPENDENCIES) <= set(FIELDS)


def test_combine_merges_runs_and_computes_prespecified_contrasts(tmp_path):
    for agent in ("revalidate_dependencies", "revalidate_global", "idempotent_retry"):
        main(["run", "--split", "development", "--out", str(tmp_path / agent), "--agents", agent])
    out = tmp_path / "combined"
    folders = [str(tmp_path / a) for a in ("revalidate_dependencies", "revalidate_global")]
    assert main(["combine", "--out", str(out), *folders, str(tmp_path / "idempotent_retry")]) == 0
    result = json.loads((out / "contrasts.json").read_text())
    unnecessary = result["dependency_vs_global_unnecessary"]
    assert unnecessary["pairs"] == 96 and unnecessary["estimate"] < 0
    assert result["dependency_vs_idempotent_harm"]["estimate"] < 0


def test_combine_rejects_mixed_splits(tmp_path):
    main(["run", "--split", "development", "--out", str(tmp_path / "d"), "--agents", "oracle"])
    main(["run", "--split", "heldout", "--out", str(tmp_path / "h"), "--agents", "oracle"])
    with pytest.raises(StudyError):
        main(["combine", "--out", str(tmp_path / "x"), str(tmp_path / "d"), str(tmp_path / "h")])
