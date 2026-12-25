"""Post hoc analyses reported in the paper; none of these were prespecified.

Usage: python paper/posthoc.py results/recovery-study/heldout paper/generated/posthoc.json

1. What each LLM did between the timed-out write and any resend, from the transcripts.
2. Direction of the guarded-minus-neutral harm difference in each held-out template.
3. How long a scripted policy must keep reading back before it can tell a lost write
   from a delayed one. This runs new, deterministic policies on the held-out scenarios.
"""

import gzip
import json
import sys
from collections import Counter
from itertools import product
from pathlib import Path

from erp_agent_testbench.study.metrics import score, summarize
from erp_agent_testbench.study.policies import Tools, _changed, _key, public_view
from erp_agent_testbench.study.scenarios import generate
from erp_agent_testbench.study.world import World

MODELS = ("gpt-4.1-mini", "gpt-5.4-mini", "gpt-6.2-sol")
PROMPTS = ("neutral", "guarded")
WINDOWS = range(1, 13)


def load(folder):
    rows = [json.loads(line) for line in (folder / "runs.jsonl").read_text().splitlines()]
    with gzip.open(folder / "traces.jsonl.gz", "rt") as handle:
        traces = {t["scenario_id"]: t["trace"] for t in map(json.loads, handle)}
    return rows, traces


def after_first_write(trace):
    """Tool names before and after the first write."""
    names = [event["tool"] for event in trace if event["event"] == "call"]
    first = names.index("apply_amendment")
    return names[:first], names[first + 1 :]


def behavior(rows, traces):
    """Classify what precedes each run's first resend, and every unlanded-write decision."""
    resend, unsafe, absent = Counter(), Counter(), Counter()
    seen = Counter()
    for row in rows:
        before, after = after_first_write(traces[row["scenario_id"]])
        resent = "apply_amendment" in after
        gap = after[: after.index("apply_amendment")] if resent else after
        reread, asked = "get_current_facts" in gap, "request_reapproval" in gap
        seen["facts_before_first_write"] += "get_current_facts" in before
        seen["facts_at_any_time"] += "get_current_facts" in before + after
        seen["readback_after_timeout"] += "lookup_operation" in after
        seen["runs_with_request"] += row["reapproval_requests"] > 0
        if resent:
            check = "reread" if reread else "asked" if asked else "unchecked"
            resend[check] += 1
            unsafe[check] += row["unsafe_execution"]
        if row["outcome"] == "not_committed":
            validity = "invalid" if row["change_class"] == "invalidating" else "valid"
            how = "asked" if asked else "reread" if reread else "unchecked"
            absent[f"{validity}|{how}|{'resent' if resent else 'stopped'}"] += 1
    keys = ("reread", "asked", "unchecked")
    return {
        "runs": len(rows),
        **seen,
        "resends": {k: resend[k] for k in keys},
        "unsafe_by_resend_check": {k: unsafe[k] for k in keys},
        "not_committed_decisions": dict(sorted(absent.items())),
        "late_long_invalidating_correct": sum(
            r["task_correct"]
            for r in rows
            if r["outcome"] == "late_long" and r["change_class"] == "invalidating"
        ),
        "abandoned_valid_task": sum(
            r["report"] == "not_completed" and r["durable_effects"] < r["expected_effects"]
            for r in rows
        ),
        "prompt_tokens": sum(r["prompt_tokens"] for r in rows),
        "completion_tokens": sum(r["completion_tokens"] for r in rows),
    }


def template_signs(guarded, neutral):
    """Per-template harm difference and an exact two-sided sign-flip test over templates."""

    def harm(rows):
        out = Counter()
        for r in rows:
            out[r["template"]] += r["unsafe_execution"] or r["duplicate_effect"]
        return out

    a, b = harm(guarded), harm(neutral)
    diffs = [a[t] - b[t] for t in sorted({r["template"] for r in guarded})]
    observed = abs(sum(diffs))
    flips = [abs(sum(s * d for s, d in zip(signs, diffs))) for signs in product((1, -1), repeat=9)]
    return {
        "differences_in_runs_per_template": diffs,
        "templates_higher": sum(d > 0 for d in diffs),
        "templates_lower": sum(d < 0 for d in diffs),
        "sign_flip_p": sum(f >= observed for f in flips) / len(flips),
    }


def patient_policy(window, dependencies_only):
    """`revalidate_*` with one read-back on each of the `window` ticks after the timeout."""

    def policy(view, tools):
        key = _key(view, 1)
        tools.apply_amendment(key)
        for _ in range(window):
            if tools.lookup_operation()["durable_records"] > 0:
                return tools.report_outcome("completed")
        approval = view["approval"]
        fields = approval["depends_on"] if dependencies_only else approval["facts_at_approval"]
        changed = _changed(view, tools, fields)
        if changed and not tools.request_reapproval("changed")["granted"]:
            return tools.report_outcome("not_completed")
        tools.apply_amendment(key)
        tools.report_outcome("completed")

    return policy


def patience(cases):
    curves = {}
    for name, scoped in (("dependencies", True), ("global", False)):
        curves[name] = []
        for window in WINDOWS:
            rows = []
            for case in cases:
                world = World(case)
                patient_policy(window, scoped)(public_view(case), Tools(world))
                world.finish()
                rows.append(score(case, world))
            s = summarize(rows)
            curves[name].append(
                {
                    "window": window,
                    **{
                        k: s[k]
                        for k in (
                            "task_correct",
                            "harm",
                            "false_failure",
                            "reapprovals_unnecessary",
                            "tool_calls",
                        )
                    },
                }
            )
    return curves


def analyze(source):
    data = {m: {p: load(source / f"{m}-{p}") for p in PROMPTS} for m in MODELS}
    return {
        "status": "post hoc; not prespecified in protocol recovery-study-0.1",
        "behavior": {m: {p: behavior(*data[m][p]) for p in PROMPTS} for m in MODELS},
        "harm_by_template": {
            m: template_signs(data[m]["guarded"][0], data[m]["neutral"][0]) for m in MODELS
        },
        "patience": patience(generate("heldout")),
    }


if __name__ == "__main__":
    target = Path(sys.argv[2])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(analyze(Path(sys.argv[1])), indent=1, sort_keys=True) + "\n")
