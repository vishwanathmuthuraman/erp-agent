# Contributing and reviewing

Initial offline components are implemented; [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md) lists what works and what is pending. Useful contributions challenge a requirement, identify a missing failure case, improve a synthetic example, or explain a reproducibility gap.

1. Read the README status, architecture, evaluation protocol and ENGINEERING.md.
2. Describe one bounded issue and the expected behavior. Link its requirement or protocol section.
3. Use original synthetic data. Do not include customer records, private correspondence, credentials, operational logs or copied reports.
4. Preserve deterministic controls and the separation between expected answers and observed runs.
5. Run `python scripts/check_public_docs.py` for documentation changes. Application changes require relevant behavioral tests; run `uv run --locked pytest --cov`, which fails below 85% branch coverage.
6. Preserve attribution and explain sources and ownership. Original contributions intentionally submitted for inclusion are under Apache-2.0 unless explicitly stated otherwise. You must have the rights to submit them; identify any third-party material and retain its required notices.

Do not present a design proposal as a working feature or add outcome claims without matching reproducible evidence. Report security-sensitive findings privately, as described in [SECURITY.md](SECURITY.md).
