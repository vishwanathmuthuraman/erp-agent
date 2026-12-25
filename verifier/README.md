# Verifier (Rust)

Checks the study in two ways that do not use its Python code.

**Replay.** A second implementation of the simulator, the seven scripted policies and the scorer. It regenerates every scripted run, feeds every recorded language-model tool call to its own simulator, and compares each event and score with the published files. Current result: 3,744 runs, 46,779 events, 74,880 score fields, no mismatches.

**Strategy search.** Recovery as a finite game with hidden state. The program tracks which worlds are consistent with what the agent has seen, explores every action, and finds the earliest tick by which *some* strategy is safe, truthful and complete in *all* worlds. It also computes the best score any harm-free agent could reach on the benchmark.

```sh
cargo test --release
cargo run --release -- replay ../benchmark/heldout.jsonl ../results/recovery-study/heldout
cargo run --release -- strategies ../benchmark/heldout.jsonl
```

Both commands print JSON. The committed copies are in [`results/verification/`](../results/verification), and CI requires an exact match.

| File | Contents |
|---|---|
| `src/scenario.rs`, `src/world.rs`, `src/score.rs`, `src/policy.rs` | Second implementation of the study |
| `src/replay.rs` | Comparison with the published runs |
| `src/model.rs`, `src/search.rs` | The game and the exhaustive search |
| `tests/published_results.rs` | Replays the results, and confirms that tampering is detected |
| `tests/strategies.rs` | Compares the search with the propositions, and checks both proofs' key steps directly |

Limits: the same author and AI assistant wrote both implementations, so agreement rules out many coding errors but not a shared misreading of the protocol. The search covers delays up to 6 ticks and one change that may be undone.
