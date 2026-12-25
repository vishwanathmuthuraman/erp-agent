"""Command line: python -m erp_agent_testbench.study run --split development --out DIR"""

import argparse
import sys

from .llm import PROMPTS, SERVERS
from .policies import POLICIES
from .scenarios import SPLITS


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m erp_agent_testbench.study")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run scripted policies over a split")
    run.add_argument("--split", choices=sorted(SPLITS), required=True)
    run.add_argument("--out", required=True)
    run.add_argument("--agents", nargs="*", choices=sorted(POLICIES))
    llm = sub.add_parser("llm", help="run an OpenAI-compatible model over a split")
    llm.add_argument("--split", choices=sorted(SPLITS), required=True)
    llm.add_argument("--out", required=True)
    llm.add_argument("--model", required=True)
    llm.add_argument("--prompt", choices=sorted(PROMPTS), default="neutral")
    llm.add_argument("--server", choices=sorted(SERVERS), default="key_only")
    llm.add_argument("--repeats", type=int, default=1)
    llm.add_argument("--limit", type=int, help="first N scenarios only (smoke runs)")
    llm.add_argument("--api", choices=["auto", "chat", "responses"], default="auto")
    merge = sub.add_parser("combine", help="merge result folders of one split")
    merge.add_argument("--out", required=True)
    merge.add_argument("directories", nargs="+")
    args = parser.parse_args(argv)
    if args.command == "combine":
        from .runner import combine

        summary = combine(args.directories, args.out)
    elif args.command == "run":
        from .runner import run_study

        summary = run_study(args.split, args.out, args.agents)
    else:
        from .llm import run_llm_study

        summary = run_llm_study(
            args.split,
            args.out,
            args.model,
            args.prompt,
            args.repeats,
            args.limit,
            api=args.api,
            server=args.server,
        )
    for agent, data in summary.items():
        o = data["overall"]
        if not o["runs"]:
            print(f"{agent:28s} no scored runs ({data['excluded_api_errors']} API errors)")
            continue
        print(
            f"{agent:28s} correct={o['task_correct']:.3f} harm={o['harm']:.3f} "
            f"unnecessary_reapprovals={o['reapprovals_unnecessary']:.2f}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
