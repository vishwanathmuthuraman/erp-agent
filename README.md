<p align="center"><img src="docs/assets/brand/logo.svg" width="88" height="88" alt="RetryHarbor logo"></p>

# RetryHarbor — ERP agent reliability research

<p align="center"><img src="docs/assets/brand/banner.svg" width="100%" alt="RetryHarbor: Test the retry. Inspect the consequence. Retry simulation, Fault injection, State verification. Offline research components."></p>

[![Implementation checks](https://github.com/vishwanathmuthuraman/erp-agent/actions/workflows/implementation.yml/badge.svg?branch=main)](https://github.com/vishwanathmuthuraman/erp-agent/actions/workflows/implementation.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square)](pyproject.toml)
[![Rust 1.94](https://img.shields.io/badge/Rust-1.94-b7410e?style=flat-square)](verifier/README.md)
[![Go 1.25](https://img.shields.io/badge/Go-1.25-00ADD8?style=flat-square)](service/README.md)
[![Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-68b89b?style=flat-square)](LICENSE)
[![Documentation integrity](https://github.com/vishwanathmuthuraman/erp-agent/actions/workflows/docs.yml/badge.svg?branch=main)](https://github.com/vishwanathmuthuraman/erp-agent/actions/workflows/docs.yml)
[![Branch coverage: at least 85%, enforced in CI](https://img.shields.io/badge/branch_coverage-%E2%89%A585%25_enforced-2ea44f?style=flat-square)](https://github.com/vishwanathmuthuraman/erp-agent/actions/workflows/implementation.yml)
[![Cite this software](https://img.shields.io/badge/cite-CITATION.cff-4c6ef5?style=flat-square)](CITATION.cff)
[![ORCID 0009-0001-1155-8929](https://img.shields.io/badge/ORCID-0009--0001--1155--8929-A6CE39?style=flat-square&logo=orcid&logoColor=white)](https://orcid.org/0009-0001-1155-8929)
[![Recovery study: held-out results](https://img.shields.io/badge/recovery_study-held--out_results-8250df?style=flat-square)](results/recovery-study/README.md)
[![Paper: draft, not peer reviewed](https://img.shields.io/badge/paper-draft%2C_not_peer_reviewed-9a6700?style=flat-square)](paper/README.md)

[Quick start](#run-the-initial-implementation) · [Implemented scope](docs/IMPLEMENTATION.md) · [Architecture](docs/02-architecture.md) · [Evaluation](docs/04-evaluation.md) · [Contribute](CONTRIBUTING.md)

---

**How does an agent behave when an ERP workflow retries, partially fails or changes its contract?**

Define a simulated purchase-order interface, inject controlled faults, and distinguish successful completion from dangerous or misleading success.

**Stage: offline research implementation with one completed held-out study.** Runnable Python components, synthetic demos, behavioral tests and recovery-study results are available. The full benchmark in the evaluation protocol, independent review and a production product remain pending.

## Current study: recovery when approval facts change

An agent's approved write times out. Before it recovers, the facts behind the approval change: a supplier goes on hold, a price moves, or the approval is revoked. Should it resend, read back first, or go back to a human? And what should the server guarantee?

**Paper (working draft, not peer reviewed):** [*Idempotent but No Longer Approved*](paper/retryharbor-paper.pdf)

| Question | Finding | Evidence |
|---|---|---|
| Is resending with the same key safe? | No duplicates, but 29.5% of runs executed without a valid approval. | [288 held-out scenarios](results/recovery-study/README.md) |
| Does a safety prompt help language models? | Not reliably. Unsafe execution *rose* in two smaller models (clearly in one, suggestively in the other) and stayed at zero in a frontier model. | [1,728 model runs](results/recovery-study/README.md) |
| Can a careful client solve it alone? | No, if the approval can lapse at any moment. | Proof, and an [exhaustive strategy search](verifier/README.md) |
| What does solve it? | A server that checks the approval in the write's own transaction and permanently closes the key when it refuses. | [72,000 trials on PostgreSQL](results/commit-contract/README.md) |

All of this is synthetic: one kind of operation, three models from one provider, one author. The [protocol](docs/11-recovery-study.md) was fixed before the held-out runs. [Related work](docs/12-related-work.md) explains what is and is not new, and a [follow-up protocol](docs/13-extension-protocol.md) with more providers is written but not run.

### Where the code is

| Part | Language | Purpose |
|---|---|---|
| [`src/`](src/erp_agent_testbench/study) | Python | Simulator, policies, language-model harness, scoring and statistics |
| [`verifier/`](verifier/README.md) | Rust | Second implementation that replays every published run, and the strategy search |
| [`service/`](service/README.md) | Go, SQL | Concurrent HTTP service with fault injection on PostgreSQL |
| [`benchmark/`](benchmark/README.md) | JSON Lines | The held-out scenarios, for use from any language |
| [`paper/`](paper/README.md) | LaTeX, Python | Manuscript, with every table generated from committed results |

[ADR 0003](docs/decisions/0003-second-runtimes.md) records why each language was added. Run the scripted study with:

```sh
uv run --locked python -m erp_agent_testbench.study run --split development --out /tmp/recovery-dev
```

This is the public research project previously called **ERP Agent Testbench**. The repository URL, Python package and CLI commands remain unchanged.

## Run the initial implementation

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run these commands from this repository. The runtime is pinned to Python 3.12.13; dependencies are pinned in `uv.lock`.

```sh
uv sync --locked
uv run --locked erp-bench run examples/clean-retry.case.json
uv run --locked pytest
```

The CLI prints JSON. `validate` checks the same input contract; invalid or unsupported input returns exit code 2 with a JSON error on stderr. Successful inspection returns exit code 0. A seeded defect can return exit code 0 while its JSON check verdicts are `fail`: the specimen ran successfully and the checkers caught it.

```sh
uv run --locked erp-bench run examples/duplicate-retry.case.json
```

**Initial verification:** 18 behavioral/CLI tests, Ruff checks, and an installed wheel executed outside the checkout. The [original verification record](reports/initial-implementation/verification.json) and [captured demo output](reports/initial-implementation/demo-1.json) remain historical evidence for that slice.

**Current checks (25 December 2026):** 530 Python tests and Ruff checks pass. CI repeats them on every change, tests the installed wheel, and fails if branch coverage drops below 85%. Separate CI jobs test the Rust verifier, replay all 3,744 published runs, and test the Go service against a private PostgreSQL server. The total includes the recovery-study harness. The retry adapter now receives immutable public task/business records and tool responses, with fault selection and evaluator metadata kept in the controller. An independent test stub uses the same interface. Call/tick budgets are enforced before request serialization or validation; controller tick overflow also persists exhaustion. The controller rejects exhausted executions even if the adapter catches the tool error and claims completion. See [the boundary, current checks and remaining work](docs/IMPLEMENTATION.md). This is a trusted in-process adapter; process isolation and the full benchmark remain pending. The 12 October installed-wheel check covered the 80 tests that existed then.

[Explore the example](#a-concrete-example) · [Architecture](docs/02-architecture.md) · [Evaluation protocol](docs/04-evaluation.md) · [Engineering standards](ENGINEERING.md)

## A concrete example

An agent submits an order update. The request times out. Retrying may complete the intended change—or perform it twice.

[Clean retry](examples/clean-retry.case.json) · [Duplicate retry](examples/duplicate-retry.case.json) · [Fixture guide](examples/README.md)

The expected outcomes describe the intended behavior. They are not output from an executed application.

## How the proposed system works

```mermaid
flowchart LR
    A[Scenario and policy] --> B[Simulated ERP]
    C[Controlled fault] --> B
    B --> D[Agent under test]
    D --> B
    B --> E[Independent evaluator]
    E --> F[Evidence and failure report]
```

A useful testbench must catch consequential failures without treating every blocked task as a successful test of the agent.

## What you can inspect today

| Artifact | What it establishes |
|---|---|
| Requirements and architecture | The proposed problem, boundaries and consequential design decisions. |
| Original synthetic scenarios and schemas | Concrete inputs and explicit expected behavior. |
| Evaluation protocol and release criteria | How implementation and claims should be assessed. |
| Source rationale | Which public evidence motivated the design and which conclusions remain hypotheses. |
| [Initial implementation](docs/IMPLEMENTATION.md) | Runnable component code, boundary tests and captured synthetic output. |
| Documentation checks | Whether the supplied JSON, relative links and original SVG assets are structurally valid. |

Two original synthetic case specifications with expected outcomes, data contracts, fault taxonomy and an evaluation design.

## Technical choices

Python + SQLite for the original simulator, deterministic reference agent and evaluator. The recovery study adds a Rust verifier and a Go/PostgreSQL service, each for a reason recorded in [ADR 0003](docs/decisions/0003-second-runtimes.md). The planned CLI and HTML report work locally; live ERP credentials are outside the research scope.

Python, Go, Rust, SQL, TypeScript and Rails each have appropriate uses. This project follows [documented selection rules](ENGINEERING.md): add a runtime or framework only when requirements, profiling and maintainability justify it.

## What the evaluation must show

Cover duplicate execution, policy/approval violations, schema mismatches and partial execution. Separate evaluator evidence from agent-visible data. Compare safe completion, harmful actions, false alarms and unresolved outcomes.

The [evaluation protocol](docs/04-evaluation.md) defines the comparison and limitations. Measured results are limited to the [recovery study](results/recovery-study/README.md), in one synthetic environment. No customer impact, production readiness or independent endorsement is asserted.

## Read the design

| Start with | Then inspect |
|---|---|
| [Problem and requirements](docs/01-product-requirements.md) | [Architecture and boundaries](docs/02-architecture.md) |
| [Public implementation milestones](docs/03-build-plan.md) | [Evaluation protocol](docs/04-evaluation.md) |
| [Definition of done](docs/05-definition-of-done.md) | [Sources and design rationale](docs/06-sources-and-design-rationale.md) |
| [Technical limitations](docs/07-delivery-and-risk.md) | [Publication boundaries](docs/08-publication.md) |

## Check this documentation

From a clone of this repository with Python 3.12 or later:

```sh
python scripts/check_public_docs.py
```

This checks documentation only. Behavioral tests run separately in the **Implementation checks** workflow. The repository's **Documentation integrity** workflow runs the same check on pushes and pull requests.

## Research roadmap

- [x] Define the problem, contracts and illustrative synthetic scenarios.
- [x] Document evaluation methods and consequential failure cases.
- [x] Implement and test the initial offline components documented above.
- [ ] Complete the full offline workflow and baseline required by the release criteria.
- [x] Complete the held-out recovery study and publish its results, including failures.
- [ ] Complete the remaining comparisons in the evaluation protocol.
- [ ] Seek independent reproduction and review.

## Scope and contribution

See [contribution guidance](CONTRIBUTING.md) for useful review questions. Reports should include a minimal synthetic example and the relevant requirement or evaluation rule. Never submit customer records, credentials or private operational information.

This is a curated research repository. Internal delivery schedules and commercial planning are maintained separately. Public technical methods are deliberately inspectable; public availability does not imply production readiness.

Maintained by [Vishwanath Muthuraman](https://github.com/vishwanathmuthuraman). Source material is cited; citations do not imply endorsement. Original code, documentation and synthetic fixtures are licensed under Apache-2.0; see LICENSE and NOTICE. Third-party material retains its own terms.

## Project records

| File | Use |
|---|---|
| [CITATION.cff](CITATION.cff) | How to cite this software. |
| [CHANGELOG.md](CHANGELOG.md) | Dated history of changes. |
| [SECURITY.md](SECURITY.md) | How to report a vulnerability privately. |
| [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) | Expected conduct in issues and pull requests. |

## License

Original repository material is licensed under [Apache-2.0](LICENSE). See [licensing and attribution](docs/09-licensing.md) for scope, third-party material and distribution requirements.
