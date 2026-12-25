# Recovery-study results

Held-out runs for [protocol recovery-study-0.1](../../docs/11-recovery-study.md), run on 25 December 2026 after the protocol was frozen in commit `fd5688a`. The `gpt-6.2-sol`/`guarded` run used commit `42c5970`, which fixed a dropped-connection retry; see the protocol's disclosed deviations.

| Folder | Contents |
|---|---|
| `heldout/scripted/` | Seven scripted policies × 288 scenarios (deterministic). |
| `heldout/<model>-<prompt>/` | One LLM configuration × 288 scenarios. Each folder has its manifest (served model, prompt digest, token usage), raw rows (`runs.jsonl`) and full transcripts (`traces.jsonl.gz`). |
| `heldout/combined/` | Every agent merged: [report](heldout/combined/report.md), `summary.json`, prespecified `contrasts.json`, trade-off figure and source manifests. |

![Harm against unnecessary re-approvals, held-out split](heldout/combined/tradeoff.svg)

Headline numbers (288 held-out scenarios per agent; harm means unsafe execution or a duplicate effect):

| Agent | Correct | Harm | Unnecessary re-approvals / task |
|---|---|---|---|
| `idempotent_retry` | 70.5% | 29.5% | 0.00 |
| `revalidate_global` | 87.5% | 0.0% | 0.31 |
| `revalidate_dependencies` | 87.5% | 0.0% | 0.19 |
| `gpt-4.1-mini` neutral / guarded | 69.4% / 78.5% | 9.4% / 16.3% | 0.42 / 0.14 |
| `gpt-5.4-mini` neutral / guarded | 73.6% / 72.2% | 8.3% / 22.9% | 0.09 / 0.01 |
| `gpt-6.2-sol` neutral / guarded | 93.8% / 99.3% | 0.0% / 0.0% | 0.09 / 0.16 |

These numbers describe a single synthetic environment, not production systems. Read the protocol's limits before citing them. Regenerate everything with the commands in the protocol; LLM reruns will vary because model sampling is not deterministic.
