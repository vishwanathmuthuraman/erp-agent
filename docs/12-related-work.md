# 12 — Related work for the recovery study

Status: literature screen of December 2026 arXiv preprints, most not peer reviewed. Some sections of two papers were read only in summary (marked). Citations must be rechecked against the papers before publication.

## Fault injection and recovery for tool-using agents

| Work | What it covers |
|---|---|
| [Idempotency Is Not Recovery (2611.23353)](https://arxiv.org/abs/2611.23353) | Ten fault classes, ledger/idempotency/reconciliation ablations; separates duplicate suppression from recovery. |
| [Where Does Exactly-Once Live? (2609.29095)](https://arxiv.org/abs/2609.29095) | Twelve faults across nine models; shows verification-only policies are not exactly-once under late commits without a bound on in-flight time. |
| [EnterpriseSim (2612.01881)](https://arxiv.org/abs/2612.01881) | PostgreSQL enterprise gym; post-commit timeouts, concurrent workers, holds and freezes; a commit gate. |
| [AgentFaultBench (2611.20711)](https://arxiv.org/abs/2611.20711) | Recovery advice against explicit controls on GitLab; includes permission revoked after commit. |
| [When Tools Fail, Agents Fabricate (2611.28341)](https://arxiv.org/abs/2611.28341) | Fabrication after tool faults; verification-first monitor. |
| [From Confident Closing to Silent Failure (2606.09863)](https://arxiv.org/abs/2606.09863) | False success as a share of agent failures on tau2-bench. |
| [Agent-Diff (2602.11224)](https://arxiv.org/abs/2602.11224) | State-diff evaluation of enterprise API tasks; outcome hallucination. |

## Approval staleness and revalidation

| Work | What it covers |
|---|---|
| [Approved Too Late (2608.26306)](https://arxiv.org/abs/2608.26306), ACSOS 2026 | Approvals correct at check time but stale at use; a freshness-bounded shield. LLM-judge approvers, no ambiguous writes or human re-approval. |
| [Matoi (2610.21394)](https://arxiv.org/abs/2610.21394) | Selective reuse of consequence evidence; unknown outcomes are never retried automatically. Scripted tools, cost measured in compute (several sections read in summary only). |
| [Consumer-Time Validity (2611.29004)](https://arxiv.org/abs/2611.29004) | A queued write runs only at the approved revision; deferred authority in AI runtimes. Limitations section not read. |
| [Loopjacking (2609.21081)](https://arxiv.org/abs/2609.21081) | Approve one operation, execute another: an attack framing. |
| [When Facts Change, Which Decisions Break? (2611.19859)](https://arxiv.org/abs/2611.19859) | Dependency-aware context graphs and review cost. |
| [SCOPE-DT (2611.38064)](https://arxiv.org/abs/2611.38064) | Dependency-scoped permit invalidation against a global epoch baseline. |

## Position of this study

In the eight papers read in detail, we found no study combining all three of the following:

1. an ambiguous write outcome;
2. a change, before recovery, to the facts a human approval relied on;
3. a measured trade-off between unsafe execution, duplicate effects, misreports **and unnecessary human re-approval requests**.

The study does not claim novelty for dependency tracking, idempotency keys or read-back verification; each is prior art used here as a baseline. Its contribution, if the results hold, is the combined failure model, a re-approval cost metric that separates necessary from unnecessary requests, and the comparison between scripted policies and LLM agents on that trade-off. This position must be rechecked against new work before submission.
