# Held-out scenarios as data

`heldout.jsonl` holds the 288 held-out scenarios of [protocol recovery-study-0.1](../docs/11-recovery-study.md), one canonical JSON object per line, so that the study can be re-implemented in any language.

- The file includes the hidden outcome and the scheduled change. **Never show it to an agent under test.** Agents receive only `task`, `order` and `approval`.
- The SHA-256 of the lines joined as a JSON array (`[line1,line2,...]`) equals `scenario_digest` in every result manifest.
- The scenarios are public, so newer models may have seen them. Treat them as regression data, not as a fresh test.

Regenerate with `uv run --locked python scripts/export_benchmark.py benchmark/heldout.jsonl`. A test checks that the file is current. All values are synthetic.
