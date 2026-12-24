# ADR 0002 — recovery-under-change study as a separate module

Status: accepted for protocol `recovery-study-0.1`.

## Problem

A December 2026 literature screen ([related work](../12-related-work.md)) found the original evaluation question (smoke, state and hybrid check suites over seeded ERP faults) already well covered by recent fault-injection benchmarks. A narrower, still open question uses the same domain: recovery after an ambiguous write when the facts behind the approval change before recovery.

## Decision

Add `erp_agent_testbench.study`, an independent package for that study ([protocol](../11-recovery-study.md)). It reuses this repository's domain and canonical helpers. It does not change the existing case contracts, the simulator, the check suites or their tests. The original evaluation protocol (docs/04) stays as written and is not executed by this study.

- **No new runtime dependencies.** Figures are hand-written SVG, and the LLM client uses the Python standard library over HTTP. The lockfile is unchanged.
- **Deterministic scoring.** Every metric comes from simulator ground truth; there is no LLM judge. Model output is untrusted input, and malformed tool calls are returned as errors and counted.
- **Isolation.** LLM agents receive only JSON tool results. Scripted policies receive a tool facade, isolated by convention, and tests check that the public view carries no outcome, change or timing information.
- **Splits.** Development and held-out scenarios use disjoint templates. The protocol is frozen in git before held-out runs.
- **Keys.** The API key is read from `OPENAI_API_KEY` at run time and never written to outputs; a test asserts this.

## Alternatives

Extending the existing case schema would have changed frozen contracts and their tests for a different research question. A plotting or HTTP dependency would add lockfile and supply-chain review for little gain at this scale.

## Consequences and rollback

The study can be removed by deleting the package, its tests, `results/recovery-study/` and docs 11–12. The original components are untouched. Results apply only to the specified synthetic environment.
