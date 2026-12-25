//! Command line. Every subcommand prints one JSON document and exits non-zero on any
//! mismatch, so CI can compare the output with the committed copy.

use retryharbor_verifier::model::{Change, Changes, Server, World};
use retryharbor_verifier::scenario::{Benchmark, FirstWrite, Scenario};
use retryharbor_verifier::search::{threshold, Optimiser};
use retryharbor_verifier::{replay, Result};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::Path;
use std::process::ExitCode;

const USAGE: &str = "usage:
  retryharbor-verifier replay BENCHMARK RESULTS_DIR   replay and re-score published runs
  retryharbor-verifier strategies BENCHMARK           search all recovery strategies";

/// Largest delivery delay searched, in ticks.
const MAX_DELAY: u8 = 6;
/// Deadlines searched beyond the maximum delay before giving up.
const SLACK: u8 = 3;

fn load(path: &str) -> Result<Benchmark> {
    let source = std::fs::read_to_string(path).map_err(|e| format!("{path}: {e}"))?;
    Benchmark::parse(&source)
}

fn abstract_world(scenario: &Scenario) -> World {
    World {
        lands: match scenario.first_write {
            FirstWrite::Applied => Some(0),
            FirstWrite::Lost => None,
            FirstWrite::Late(delay) => Some(delay as u8),
        },
        change: scenario.change.as_ref().map(|c| Change {
            at: scenario.change_delay as u8,
            invalidates: c.invalidates,
            undone_at: None,
        }),
    }
}

fn strategies(benchmark: &Benchmark) -> Value {
    let mut grid = Vec::new();
    for changes in [
        Changes::BeforeRecovery,
        Changes::AnyTick,
        Changes::Reversible,
    ] {
        for server in [Server::KeyOnly, Server::Guarded, Server::CommitOrClose] {
            for ask in [true, false] {
                let mut thresholds = Vec::new();
                let mut beliefs = 0;
                for delay in 0..=MAX_DELAY {
                    let t = threshold(server, changes, delay, delay + SLACK, ask);
                    beliefs += t.beliefs;
                    thresholds.push(json!({
                        "max_delay": delay,
                        "deadline": t.deadline,
                        "searched_to": t.searched,
                    }));
                }
                grid.push(json!({
                    "changes": format!("{changes:?}"),
                    "server": format!("{server:?}"),
                    "approver_available": ask,
                    "beliefs_explored": beliefs,
                    "thresholds": thresholds,
                }));
            }
        }
    }
    let mut weights: HashMap<World, u64> = HashMap::new();
    for scenario in &benchmark.scenarios {
        *weights.entry(abstract_world(scenario)).or_default() += 1;
    }
    let optimum: Vec<Value> = (1..=13)
        .map(|deadline| {
            let correct = Optimiser::new(weights.clone(), deadline).solve();
            json!({"deadline": deadline, "correct": correct})
        })
        .collect();
    json!({
        "existence": grid,
        "optimum_without_harm": {"scenarios": benchmark.scenarios.len(), "by_deadline": optimum},
    })
}

fn run(args: &[String]) -> Result<Value> {
    match args {
        [command, benchmark, results] if command == "replay" => {
            replay::verify(&load(benchmark)?, Path::new(results))
        }
        [command, benchmark] if command == "strategies" => Ok(strategies(&load(benchmark)?)),
        _ => Err(USAGE.into()),
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match run(&args) {
        Ok(value) => {
            println!(
                "{}",
                serde_json::to_string_pretty(&value).expect("JSON values serialise")
            );
            ExitCode::SUCCESS
        }
        Err(message) => {
            eprintln!("{message}");
            ExitCode::FAILURE
        }
    }
}
