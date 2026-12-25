"""Write the held-out scenarios as language-neutral JSON Lines.

Usage: uv run --locked python scripts/export_benchmark.py benchmark/heldout.jsonl

The exported scenarios contain hidden outcomes and scheduled changes. They are for
evaluators and re-implementations, never for an agent under test.
"""

import sys
from pathlib import Path

from erp_agent_testbench.common import canonical
from erp_agent_testbench.study.scenarios import generate


def render(split="heldout"):
    return "".join(canonical(case) + "\n" for case in generate(split))


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(render(), encoding="utf-8")
