# ADR 0003 — Rust verifier and Go/PostgreSQL service

Status: accepted for the December 2026 revision of the recovery study.

## Problem

The first version of the study had two gaps that more Python would not close well:

1. Every published score came from one program. A bug in the simulator or the scorer would have affected all results without a visible symptom.
2. The paper recommended checking the approval where the write commits, but had never tested a server that does so, and nothing had run against a real database.

## Decision

| Component | Language | Reason |
|---|---|---|
| [`verifier/`](../../verifier/README.md) | Rust | Replays all published runs in a second implementation, and searches all client strategies. The compiler checks that every case of the finite model is handled, and the search is compute-bound. |
| [`service/`](../../service/README.md) | Go + SQL (PostgreSQL) | Needs many concurrent HTTP clients, delayed deliveries and real transactions, with a race detector. |

[ENGINEERING.md](../../ENGINEERING.md) asks for profiling before Rust is added to a hot path. That rule does not fit here: the verifier's main purpose is a separate implementation, not speed, and no comparison with a Python search was measured. A different language was chosen partly because it prevents code from being shared or copied between the two.

## Alternatives

- **A second Python implementation.** Cheaper, but it could import or copy the first by accident.
- **TLA+ or Lean.** Stronger for unbounded proofs. The propositions have short hand proofs, and the search also computes optimal scores for the benchmark, which a model checker does not do directly. A machine-checked proof remains worthwhile future work.
- **Ruby on Rails for the service.** Rails suits conventional business applications with a user interface. This experiment has neither, and its framework layers would sit between the measurement and the transactions being measured.
- **SQLite for the service.** It allows one writer at a time, which would hide the races under study.

## Consequences

- Contributors to these parts need Rust 1.94 or Go 1.25 with PostgreSQL 16 or later. The Python study needs neither.
- CI runs both on every change. Replay and search output must equal the committed files exactly. For the service, tests assert the properties claimed for each design, because timings vary.
- The service is a research instrument. It has no authentication and must not be exposed to a network.

Rollback: delete `verifier/`, `service/`, `benchmark/`, their results and CI jobs. The original study does not depend on them.
