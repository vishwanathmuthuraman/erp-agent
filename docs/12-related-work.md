# 12 — Related work for the recovery study

Status: non-systematic literature screen of arXiv preprints, most not peer reviewed, updated 25 December 2026. Some sections of two papers were read only in summary (marked). Titles and author lists in `paper/references.bib` were checked against arXiv on that date. For the papers added in that update, *Permission to Retry* was read in most sections; the others were read as abstracts and selected passages.

## Fault injection and recovery for tool-using agents

| Work | What it covers |
|---|---|
| [Idempotency Is Not Recovery (2611.23353)](https://arxiv.org/abs/2611.23353) | Ten fault classes, ledger/idempotency/reconciliation ablations; separates duplicate suppression from recovery. |
| [Where Does Exactly-Once Live? (2609.29095)](https://arxiv.org/abs/2609.29095) | Twelve faults across nine models; shows verification-only policies are not exactly-once under late commits without a bound on in-flight time. |
| [EnterpriseSim (2612.01881)](https://arxiv.org/abs/2612.01881) | PostgreSQL enterprise gym; post-commit timeouts, concurrent workers, holds and freezes. Its commit gate stopped the unsafe writes of single agents, with p99 latency under 10 ms. |
| [AgentFaultBench (2611.20711)](https://arxiv.org/abs/2611.20711) | Recovery advice against explicit controls on GitLab; includes permission revoked after commit. |
| [When Tools Fail, Agents Fabricate (2611.28341)](https://arxiv.org/abs/2611.28341) | Fabrication after tool faults; verification-first monitor. |
| [From Confident Closing to Silent Failure (2606.09863)](https://arxiv.org/abs/2606.09863) | False success as a share of agent failures on tau2-bench and AppWorld. |
| [Agent-Diff (2602.11224)](https://arxiv.org/abs/2602.11224) | State-diff evaluation of enterprise API tasks; outcome hallucination. |
| [Safe Continuation in LLM Agents (2612.02524)](https://arxiv.org/abs/2612.02524) | Formalizes operational ambiguity: histories that look identical to the agent but need incompatible continuations. |
| [Verified Tool Calls (2608.02645)](https://arxiv.org/abs/2608.02645) | Verify-before-retry wrapper with idempotency keys for non-atomic failures. |

## Approval staleness and revalidation

| Work | What it covers |
|---|---|
| [Approved Too Late (2608.26306)](https://arxiv.org/abs/2608.26306), ACSOS 2026 | Approvals correct at check time but stale at use; a freshness-bounded shield. LLM-judge approvers, no ambiguous writes or human re-approval. |
| [Matoi (2610.21394)](https://arxiv.org/abs/2610.21394) | Selective reuse of consequence evidence; unknown outcomes are never retried automatically. Scripted tools, cost measured in compute (several sections read in summary only). |
| [Consumer-Time Validity (2611.29004)](https://arxiv.org/abs/2611.29004) | A queued write runs only at the approved revision; deferred authority in AI runtimes. Limitations section not read. |
| [Loopjacking (2609.21081)](https://arxiv.org/abs/2609.21081) | Approve one operation, execute another: an attack framing. |
| [When Facts Change, Which Decisions Break? (2611.19859)](https://arxiv.org/abs/2611.19859) | Dependency-aware context graphs and review cost. |
| [SCOPE-DT (2611.38064)](https://arxiv.org/abs/2611.38064) | Dependency-scoped permit invalidation against a global epoch baseline. |
| [Temporary Authority, Permanent Effects (2607.10487)](https://arxiv.org/abs/2607.10487) | Commit-time authorization; five models mostly complete unauthorized effects when nothing signals that authority changed. |
| [Stale Does Not Mean Unsafe (2609.29522)](https://arxiv.org/abs/2609.29522) | Version guards block many benign changes; guards on the safety condition itself do not. |

## Ambiguous writes and changed authority together

| Work | What it covers |
|---|---|
| [Permission to Retry (2610.31916)](https://arxiv.org/abs/2610.31916) | **Closest study.** Crosses authority changes with uncertain outcomes on LangGraph and Temporal. Scripted policies only; recovery is deliberately isolated from language-model behavior. |
| [AID-Guard (2608.21159)](https://arxiv.org/abs/2608.21159) | Protocol that keeps one approval use reserved through ambiguity, retry and recovery. Requires a terminal "no effect" record that excludes later delivery, which is the idea behind closing a key. |
| [CapLease (2608.01710)](https://arxiv.org/abs/2608.01710) | Durable authorization state so that one approval is not consumed twice. |

## Position of this study

**Correction (25 December 2026).** An earlier version of this page, and of the paper draft, said that no study found had combined an ambiguous write with a change to the approving facts. That was wrong: *Permission to Retry* (October 2026) combines them for scripted policies.

The narrower position is that we found no earlier study that measures, for **language-model agents** facing both problems at once, all of the following:

1. unsafe execution, duplicate effects and misreports;
2. necessary and unnecessary human re-approval requests;
3. whether explicit recovery guidance in the prompt improves behavior.

The server-side part (paper Sections 6 and 7) adds a different question: which server guarantees are *necessary* for recovery to be safe, truthful and complete. Commit-time checks and terminal refusal records both exist in earlier work, listed above. We found no earlier study that maps when a guard also needs terminal refusals, or that measures late deliveries after a refusal on a real database. This was checked against the papers on this page only.

The study does not claim novelty for dependency tracking, idempotency keys, read-back verification, approval freshness, commit-time guards or terminal refusals; each is prior art used here as a baseline or building block. The indistinguishability argument is close to results in 2609.29095 and 2612.02524. This position must be rechecked against new work before submission.
