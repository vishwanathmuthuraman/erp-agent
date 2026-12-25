# Changelog

Notable changes to RetryHarbor, taken from the repository's commit history. No version has been released yet; `pyproject.toml` carries the development version 0.1.0.

## Unreleased

### 2026-12-25

- Add a Rust verifier: a second implementation that replays all 3,744 published runs, and an exhaustive search over recovery strategies
- Add a Go service on PostgreSQL that compares six write designs under faults and concurrent fact changes, with 72,000 trials
- Extend the paper with two propositions, the strategy search, the PostgreSQL measurements and a comparison with the best possible agent
- Publish the held-out scenarios as JSON Lines
- Add the draft follow-up protocol 0.2, its prompts, scenarios and closing server; no agent has been run on it
- Revise the paper: new title, corrected novelty claim and explanation of the guarded-prompt result, complete citations, figures, post hoc analyses and a PDF
- Add citation metadata, changelog, security policy and code of conduct; enforce branch coverage in CI; correct outdated status text.
- Add held-out recovery-study results and paper draft
- Retry dropped API connections in the study LLM client
- Add recovery-under-change study harness and freeze its protocol

### 2026-10-16

- Require a delivered receipt before accepting a completion claim

### 2026-10-13

- Align README with verified component scope
- Add original project artwork and clear repository navigation
- Clarify public research identity as RetryHarbor
- License original research materials under Apache-2.0

### 2026-10-12

- Fix adapter budget accounting before serialization and tick validation

### 2026-10-11

- Implement retry simulator and evidence-based check suites
- Show documentation workflow status in the research overview
- Refine public research presentation and engineering standards
- Add implementation blueprint and synthetic scenarios
- Initial commit
