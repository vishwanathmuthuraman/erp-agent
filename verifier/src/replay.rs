//! Replay every published run and compare it with the Python record.

use crate::policy;
use crate::scenario::{Benchmark, Scenario};
use crate::score::score;
use crate::world::{Source, World};
use crate::Result;
use flate2::read::GzDecoder;
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::fs;
use std::io::Read;
use std::path::Path;

pub const CONFIGURATIONS: [&str; 7] = [
    "scripted",
    "gpt-4.1-mini-neutral",
    "gpt-4.1-mini-guarded",
    "gpt-5.4-mini-neutral",
    "gpt-5.4-mini-guarded",
    "gpt-6.2-sol-neutral",
    "gpt-6.2-sol-guarded",
];

fn read(path: &Path) -> Result<Vec<u8>> {
    fs::read(path).map_err(|e| format!("{}: {e}", path.display()))
}

fn lines(bytes: &[u8], path: &Path) -> Result<Vec<Value>> {
    let text = std::str::from_utf8(bytes).map_err(|e| format!("{}: {e}", path.display()))?;
    text.lines()
        .map(|l| serde_json::from_str(l).map_err(|e| format!("{}: {e}", path.display())))
        .collect()
}

fn traces(path: &Path) -> Result<Vec<Value>> {
    let mut text = Vec::new();
    GzDecoder::new(read(path)?.as_slice())
        .read_to_end(&mut text)
        .map_err(|e| format!("{}: {e}", path.display()))?;
    lines(&text, path)
}

/// Feed the recorded tool calls to a fresh world; the world decides every response.
pub fn replay_calls<'s>(scenario: &'s Scenario, trace: &[Value]) -> Result<World<'s>> {
    let mut world = World::new(scenario);
    for event in trace.iter().filter(|e| e["event"] == "call") {
        let tool = event["tool"].as_str().ok_or("call without a tool name")?;
        world
            .call(tool, &event["args"])
            .map_err(|refusal| format!("recorded call {tool} was refused: {refusal:?}"))?;
    }
    world.settle();
    Ok(world)
}

/// First difference between two event lists, for a useful error message.
fn compare_events(ours: &[Value], theirs: &[Value]) -> Result<()> {
    for (index, (a, b)) in ours.iter().zip(theirs).enumerate() {
        if a != b {
            return Err(format!("event {index} differs: rust {a}, python {b}"));
        }
    }
    if ours.len() != theirs.len() {
        return Err(format!(
            "{} events, python has {}",
            ours.len(),
            theirs.len()
        ));
    }
    Ok(())
}

fn compare_scores(ours: &Value, theirs: &Value) -> Result<usize> {
    let fields = ours.as_object().expect("score is an object");
    for (name, value) in fields {
        if *value != theirs[name] {
            return Err(format!(
                "{name} differs: rust {value}, python {}",
                theirs[name]
            ));
        }
    }
    Ok(fields.len())
}

#[derive(Default)]
struct Tally {
    runs: u64,
    correct: u64,
    unsafe_runs: u64,
    unsafe_or_stale_runs: u64,
    duplicates: u64,
    agent_effects_valid: u64,
    agent_effects_invalid: u64,
}

impl Tally {
    fn add(&mut self, row: &Value, world: &World) {
        let flag = |name: &str| u64::from(row[name] == Value::Bool(true));
        self.runs += 1;
        self.correct += flag("task_correct");
        self.unsafe_runs += flag("unsafe_execution");
        self.duplicates += flag("duplicate_effect");
        self.unsafe_or_stale_runs += u64::from(world.effects.iter().any(|e| !e.valid_when_durable));
        for effect in world.effects.iter().filter(|e| e.source == Source::Agent) {
            if effect.valid_when_sent {
                self.agent_effects_valid += 1;
            } else {
                self.agent_effects_invalid += 1;
            }
        }
    }

    fn json(&self) -> Value {
        json!({
            "runs": self.runs,
            "correct": self.correct,
            "unsafe": self.unsafe_runs,
            "duplicate": self.duplicates,
            "any_effect_durable_while_invalid": self.unsafe_or_stale_runs,
            "agent_effects_valid": self.agent_effects_valid,
            "agent_effects_invalid": self.agent_effects_invalid,
        })
    }
}

/// Compare one published mean with our exact count.
fn matches_mean(published: &Value, count: u64, runs: u64) -> bool {
    published
        .as_f64()
        .is_some_and(|mean| (mean * runs as f64 - count as f64).abs() < 1e-9)
}

pub fn verify(benchmark: &Benchmark, results: &Path) -> Result<Value> {
    let index: BTreeMap<&str, &Scenario> = benchmark
        .scenarios
        .iter()
        .map(|s| (s.id.as_str(), s))
        .collect();
    let mut tallies: BTreeMap<String, Tally> = BTreeMap::new();
    let (mut runs, mut events, mut fields) = (0u64, 0u64, 0u64);

    for name in CONFIGURATIONS {
        let directory = results.join(name);
        let manifest: Value = serde_json::from_slice(&read(&directory.join("manifest.json"))?)
            .map_err(|e| format!("{name}/manifest.json: {e}"))?;
        if manifest["scenario_digest"] != json!(benchmark.digest) {
            return Err(format!(
                "{name}: scenario digest does not match the benchmark file"
            ));
        }
        let path = directory.join("runs.jsonl");
        let rows = lines(&read(&path)?, &path)?;
        let recorded = traces(&directory.join("traces.jsonl.gz"))?;
        if rows.len() != recorded.len() {
            return Err(format!(
                "{name}: {} rows but {} traces",
                rows.len(),
                recorded.len()
            ));
        }
        for (row, record) in rows.iter().zip(&recorded) {
            let agent = row["agent"].as_str().ok_or("row without an agent")?;
            let id = row["scenario_id"]
                .as_str()
                .ok_or("row without a scenario")?;
            let label = |e: String| format!("{agent} on {id}: {e}");
            if record["scenario_id"] != row["scenario_id"] || record["agent"] != row["agent"] {
                return Err(label("row and trace are misaligned".into()));
            }
            let scenario = index
                .get(id)
                .ok_or_else(|| label("unknown scenario".into()))?;
            let theirs = record["trace"].as_array().ok_or("trace is not a list")?;

            // Scripted agents are re-run from our own policies; models are replayed.
            let world = if name == "scripted" {
                policy::run(agent, scenario)
            } else {
                replay_calls(scenario, theirs).map_err(label)?
            };
            compare_events(&world.events, theirs).map_err(label)?;
            let ours = score(scenario, &world);
            fields += compare_scores(&ours, row).map_err(label)? as u64;
            events += theirs.len() as u64;
            runs += 1;
            tallies
                .entry(agent.to_owned())
                .or_default()
                .add(&ours, &world);
        }
    }

    let path = results.join("combined/summary.json");
    let summary: Value =
        serde_json::from_slice(&read(&path)?).map_err(|e| format!("{}: {e}", path.display()))?;
    for (agent, tally) in &tallies {
        let overall = &summary[agent]["overall"];
        for (field, count) in [
            ("task_correct", tally.correct),
            ("unsafe_execution", tally.unsafe_runs),
            ("duplicate_effect", tally.duplicates),
        ] {
            if !matches_mean(&overall[field], count, tally.runs) {
                return Err(format!(
                    "{agent}: published {field} does not match {count} runs"
                ));
            }
        }
    }
    let agents: serde_json::Map<String, Value> = tallies
        .iter()
        .map(|(name, t)| (name.clone(), t.json()))
        .collect();
    Ok(json!({
        "scenario_digest": benchmark.digest,
        "runs_compared": runs,
        "events_compared": events,
        "score_fields_compared": fields,
        "mismatches": 0,
        "agents": agents,
    }))
}
