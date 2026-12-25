# Idempotent but No Longer Approved

**How AI Agents Recover Ambiguous Enterprise Writes When the Facts Change**

[Read the PDF](retryharbor-paper.pdf). Status: **working draft, not submitted or peer reviewed.**

An AI agent's approved write times out, and the facts behind the approval change before it recovers. The paper measures how scripted policies and language models behave in that situation, proves what a client can and cannot achieve alone, and tests six server designs on PostgreSQL.

| File | Contents |
|---|---|
| `main.tex`, `references.bib` | Manuscript and bibliography. |
| `posthoc.py` | Post hoc analyses of the committed transcripts, plus the read-back window sweep. |
| `make_tables.py` | Tables and data figures of the simulated study, from committed results. |
| `make_contract_tables.py` | Tables of the strategy search and the PostgreSQL experiment. |
| `generated/` | Output of the three scripts. Do not edit by hand; `tests/test_paper.py` checks that it is current. |

Rebuild from the repository root ([Tectonic](https://tectonic-typesetting.github.io/) downloads the LaTeX packages it needs):

```sh
uv run --locked python paper/posthoc.py results/recovery-study/heldout paper/generated/posthoc.json
uv run --locked python paper/make_tables.py results/recovery-study/heldout/combined paper/generated
uv run --locked python paper/make_contract_tables.py results paper/generated
cd paper && tectonic main.tex && mv main.pdf retryharbor-paper.pdf
```

Before submission:

- [x] Check titles and author lists against arXiv (25 December 2026).
- [ ] Author: read the paper in full and confirm that the AI-use statement is accurate and meets the venue's policy.
- [ ] Repeat the literature search for work published after 25 December 2026.
- [ ] Have someone who did not build the environment review the reference labels and the three propositions.
- [ ] Run the [follow-up protocol](../docs/13-extension-protocol.md) with models from more providers, or keep the single-provider limit prominent.
