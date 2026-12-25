# Paper draft

Status: **working draft, not submitted or peer reviewed.** The tables are generated from committed results:

```sh
uv run --locked python paper/make_tables.py results/recovery-study/heldout/combined paper/tables.tex
cd paper && pdflatex main && bibtex main && pdflatex main && pdflatex main
```

Before submission:

- Recheck every citation against arXiv; `references.bib` marks incomplete author lists.
- Repeat the literature search for work published after December 2026.
- Complete the AI-use statement accurately, following the venue's policy.
- Have someone who did not build the environment review the reference labels and the proposition.
