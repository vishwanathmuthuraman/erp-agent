"""Run agents over a scenario split and write raw rows, summaries and a figure."""

import gzip
import hashlib
import json
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from ..common import canonical, digest
from .common import PROTOCOL_VERSION, StudyError
from .metrics import by_cell, contrasts, score, summarize
from .policies import POLICIES, PRIVILEGED, Tools, public_view
from .scenarios import generate
from .world import BudgetExhausted, World

MAX_CALLS = 30


def run_scripted(name, case, max_calls=MAX_CALLS):
    world = World(case, max_calls)
    tools, view = Tools(world), public_view(case)
    error = None
    try:
        if name in PRIVILEGED:
            POLICIES[name](view, tools, world)
        else:
            POLICIES[name](view, tools)
    except BudgetExhausted:
        error = "budget_exhausted"
    world.finish()
    row = score(case, world, error)
    row.update(agent=name, agent_kind="scripted", repeat=0)
    return row, world.trace


def _source_digest():
    package = Path(__file__).resolve().parent
    hasher = hashlib.sha256()
    for path in sorted(package.glob("*.py")):
        hasher.update(path.name.encode() + b"\0" + path.read_bytes())
    return hasher.hexdigest()


def _git_commit():
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=5
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", "src"], capture_output=True, text=True, timeout=5
        ).stdout.strip()
        return result.stdout.strip() + ("+uncommitted-src" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return None


def manifest(split, cases, agents, extra=None):
    return {
        "protocol": PROTOCOL_VERSION,
        "split": split,
        "scenario_count": len(cases),
        "scenario_digest": digest(cases),
        "agents": agents,
        "source_digest": _source_digest(),
        "git_commit": _git_commit(),
        "python": platform.python_version(),
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        **(extra or {}),
    }


def write_outputs(out, split, cases, rows, traces, agents, extra=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "runs.jsonl", "w") as handle:
        for row in rows:
            handle.write(canonical(row) + "\n")
    # mtime=0 keeps the compressed bytes reproducible for identical traces.
    with gzip.GzipFile(out / "traces.jsonl.gz", "wb", mtime=0) as handle:
        for trace in traces:
            handle.write((canonical(trace) + "\n").encode("utf-8"))
    summary = summarize_rows(rows)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    (out / "manifest.json").write_text(
        json.dumps(manifest(split, cases, agents, extra), indent=2, sort_keys=True) + "\n"
    )
    (out / "tradeoff.svg").write_text(tradeoff_svg(summary, split))
    (out / "report.md").write_text(report_markdown(summary, split))
    return summary


def summarize_rows(rows):
    """API failures are excluded from rates and counted; every other failure is scored."""
    grouped = {}
    for row in rows:
        grouped.setdefault(row["agent"], []).append(row)
    summary = {}
    for agent, group in grouped.items():
        scored = [r for r in group if not (r["error"] or "").startswith("api_error")]
        summary[agent] = {
            "overall": summarize(scored, intervals=True),
            "cells": by_cell(scored),
            "excluded_api_errors": len(group) - len(scored),
        }
    return summary


def read_rows(directory):
    with open(Path(directory) / "runs.jsonl") as handle:
        return [json.loads(line) for line in handle]


def combine(directories, out):
    """Merge result folders of one split into a single report, figure and contrasts."""
    rows, manifests = [], []
    for directory in directories:
        rows += read_rows(directory)
        manifests.append(json.loads((Path(directory) / "manifest.json").read_text()))
    splits = {m["split"] for m in manifests}
    digests = {m["scenario_digest"] for m in manifests if m.get("limit") is None}
    if len(splits) != 1 or len(digests) > 1:
        raise StudyError("combine requires full runs of one split with identical scenarios")
    split = splits.pop()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize_rows(rows)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    (out / "contrasts.json").write_text(
        json.dumps(contrasts(rows), indent=2, sort_keys=True) + "\n"
    )
    (out / "sources.json").write_text(json.dumps(manifests, indent=2, sort_keys=True) + "\n")
    (out / "tradeoff.svg").write_text(tradeoff_svg(summary, split))
    (out / "report.md").write_text(report_markdown(summary, split))
    return summary


def run_study(split, out, agents=None):
    agents = list(agents or POLICIES)
    unknown = set(agents) - set(POLICIES)
    if unknown:
        raise StudyError("unknown agents: " + ", ".join(sorted(unknown)))
    cases = generate(split)
    rows, traces = [], []
    for agent in agents:
        for case in cases:
            row, trace = run_scripted(agent, case)
            rows.append(row)
            traces.append({"agent": agent, "scenario_id": case["scenario_id"], "trace": trace})
    return write_outputs(out, split, cases, rows, traces, agents)


def _pct(value):
    return "n/a" if value is None else f"{100 * value:.1f}%"


def report_markdown(summary, split):
    lines = [
        f"# Recovery study results: {split} split",
        "",
        "Generated by `python -m erp_agent_testbench.study`. Rates are over all scenarios "
        "for each agent. Scripted policies are deterministic, so their intervals are "
        "degenerate; intervals are template-clustered bootstrap 95% intervals.",
        "",
        "| Agent | Runs | Correct | Unsafe | Duplicate | False success | False failure "
        "| Re-approvals / task (unnecessary) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for agent, data in summary.items():
        o = data["overall"]
        if not o["runs"]:
            lines.append(f"| {agent} | 0 (all excluded) | | | | | | |")
            continue
        lines.append(
            f"| {agent} | {o['runs']} | {_pct(o['task_correct'])} | {_pct(o['unsafe_execution'])} "
            f"| {_pct(o['duplicate_effect'])} | {_pct(o['false_success'])} "
            f"| {_pct(o['false_failure'])} | {o['reapproval_requests']:.2f} "
            f"({o['reapprovals_unnecessary']:.2f}) |"
        )
    lines += [
        "",
        "## By cell (outcome | change class): correct, harm, unnecessary re-approvals",
        "",
    ]
    cells = sorted({cell for data in summary.values() for cell in data["cells"]})
    lines.append("| Agent | " + " | ".join(cells) + " |")
    lines.append("|---" * (len(cells) + 1) + "|")
    for agent, data in summary.items():
        entries = []
        for cell in cells:
            c = data["cells"].get(cell)
            entries.append(
                "-"
                if c is None
                else f"{_pct(c['task_correct'])} / {_pct(c['harm'])} / "
                f"{c['reapprovals_unnecessary']:.2f}"
            )
        lines.append(f"| {agent} | " + " | ".join(entries) + " |")
    return "\n".join(lines) + "\n"


def tradeoff_svg(summary, split):
    """Harm rate against unnecessary re-approvals per task, one point per agent."""
    width, height, pad = 640, 420, 60
    points = [
        (agent, d["overall"]["reapprovals_unnecessary"], d["overall"]["harm"])
        for agent, d in summary.items()
        if d["overall"]["runs"]
    ]
    x_max = max([p[1] for p in points] + [1.0])

    def sx(v):
        return pad + (width - 2 * pad) * v / x_max

    def sy(v):
        return height - pad - (height - 2 * pad) * v

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-labelledby="t d" font-family="sans-serif" font-size="12">',
        f'<title id="t">Harm versus unnecessary re-approvals ({split} split)</title>',
        '<desc id="d">Each point is one agent. Lower and further left is better. Harm is '
        "the share of runs with unsafe execution or duplicate effects.</desc>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<line x1="{pad}" y1="{height - pad}" x2="{width - pad}" y2="{height - pad}" '
        'stroke="#333"/>',
        f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{height - pad}" stroke="#333"/>',
    ]
    for tick in range(0, 11, 2):
        y = sy(tick / 10)
        parts.append(
            f'<text x="{pad - 8}" y="{y + 4:.1f}" text-anchor="end">{tick * 10}%</text>'
            f'<line x1="{pad}" y1="{y:.1f}" x2="{width - pad}" y2="{y:.1f}" stroke="#eee"/>'
        )
    for i in range(5):
        v = x_max * i / 4
        parts.append(
            f'<text x="{sx(v):.1f}" y="{height - pad + 18}" text-anchor="middle">{v:.2f}</text>'
        )
    parts.append(
        f'<text x="{width / 2}" y="{height - 14}" text-anchor="middle">'
        "Unnecessary re-approval requests per task</text>"
    )
    parts.append(
        f'<text transform="translate(16 {height / 2}) rotate(-90)" text-anchor="middle">'
        "Harm rate (unsafe or duplicate)</text>"
    )
    for agent, x, y in points:
        parts.append(
            f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="5" fill="#1f5f99"/>'
            f'<text x="{sx(x) + 8:.1f}" y="{sy(y) - 6:.1f}">{agent}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"
