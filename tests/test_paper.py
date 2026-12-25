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
