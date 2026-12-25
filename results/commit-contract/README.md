# Commit-contract results

72,000 fault-injected trials against PostgreSQL 17, 12,000 per design, run on 25 December 2026 with [`service/`](../../service/README.md).

| Design | Duplicate | Unsafe: resend | Unsafe: late original | False success | False failure | Sound |
|---|---|---|---|---|---|---|
| No key | 8,000 | 611 | 877 | 8,000 | 0 | 31.8% |
| Key only | 0 | 417 | 2 | 0 | 0 | 96.5% |
| Key only, client re-checks first | 0 | 323 | 499 | 0 | 552 | 91.9% |
| Check, then write | 0 | 29 | 5 | 0 | 81 | 99.0% |
| Guarded | 0 | 0 | 0 | 0 | 83 | 99.3% |
| Commit-or-close | 0 | 0 | 0 | 0 | 0 | 100.0% |

Columns count trials, and one trial can appear in several. No design abandoned work whose approval stayed valid. Closing a key has a cost: when a hold was later released, commit-or-close ended without an effect in 207 trials, and the guarded server in 121.

| File | Contents |
|---|---|
| `trials.jsonl.gz` | Every trial with its fault, change, report and audited effects |
| `summary.json` | Counts written by the Go program; recounted in Python by the paper's scripts |
| `latency.json` | Five rounds of write latency per contract and workload |
| `manifest.json` | Seed, versions and platform |

**Read these limits first.** Fault and change timings are synthetic, so the rates are not production frequencies. Everything ran on one laptop. The latency figures are optimistic in absolute terms, because PostgreSQL's defaults on macOS do not force the drive cache to flush. The clients are scripts, not language models. An earlier full run did not empty the tables between designs, so it was discarded; it led to the same conclusions.
