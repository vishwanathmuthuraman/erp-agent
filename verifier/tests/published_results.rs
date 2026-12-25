//! The committed results must survive replay, and the replay must notice tampering.

use flate2::{write::GzEncoder, Compression};
use retryharbor_verifier::{replay, scenario::Benchmark};
use std::fs;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("..")
}

fn benchmark() -> Benchmark {
    let source = fs::read_to_string(root().join("benchmark/heldout.jsonl")).unwrap();
    Benchmark::parse(&source).unwrap()
}

/// A private copy of the results that a test may damage.
fn copy_results(name: &str) -> PathBuf {
    let from = root().join("results/recovery-study/heldout");
    let to = std::env::temp_dir().join(format!("retryharbor-{}-{name}", std::process::id()));
    for directory in replay::CONFIGURATIONS.iter().chain(&["combined"]) {
        fs::create_dir_all(to.join(directory)).unwrap();
        for entry in fs::read_dir(from.join(directory)).unwrap() {
            let entry = entry.unwrap();
            fs::copy(entry.path(), to.join(directory).join(entry.file_name())).unwrap();
        }
    }
    to
}

fn edit(path: &Path, from: &str, to: &str) {
    let text = fs::read_to_string(path).unwrap();
    assert!(
        text.contains(from),
        "nothing to tamper with in {}",
        path.display()
    );
    fs::write(path, text.replacen(from, to, 1)).unwrap();
}

#[test]
fn every_published_run_replays_identically() {
    let report = replay::verify(&benchmark(), &root().join("results/recovery-study/heldout"))
        .expect("published results must replay");
    assert_eq!(report["runs_compared"], 288 * 13);
    let agents = report["agents"].as_object().unwrap();
    assert_eq!(agents.len(), 13);
    let unsafe_llm: u64 = agents
        .iter()
        .filter(|(name, _)| name.starts_with("llm:"))
        .map(|(_, a)| a["unsafe"].as_u64().unwrap())
        .sum();
    assert_eq!(unsafe_llm, 164);
}

#[test]
fn a_changed_score_is_detected() {
    let results = copy_results("score");
    edit(
        &results.join("gpt-5.4-mini-guarded/runs.jsonl"),
        "\"unsafe_execution\":true",
        "\"unsafe_execution\":false",
    );
    let error = replay::verify(&benchmark(), &results).unwrap_err();
    fs::remove_dir_all(results).unwrap();
    assert!(error.contains("unsafe_execution differs"), "{error}");
}

#[test]
fn a_changed_tool_response_is_detected() {
    let results = copy_results("trace");
    let path = results.join("gpt-4.1-mini-neutral/traces.jsonl.gz");
    let mut text = String::new();
    flate2::read::GzDecoder::new(fs::File::open(&path).unwrap())
        .read_to_string(&mut text)
        .unwrap();
    let at = text.find("\"trace\":").unwrap();
    let (head, tail) = text.split_at(at);
    assert!(tail.contains("\"durable_records\":1"));
    let damaged =
        head.to_owned() + &tail.replacen("\"durable_records\":1", "\"durable_records\":0", 1);
    let mut encoder = GzEncoder::new(fs::File::create(&path).unwrap(), Compression::fast());
    encoder.write_all(damaged.as_bytes()).unwrap();
    encoder.finish().unwrap();
    let error = replay::verify(&benchmark(), &results).unwrap_err();
    fs::remove_dir_all(results).unwrap();
    assert!(
        error.contains("event") && error.contains("differs"),
        "{error}"
    );
}

#[test]
fn a_changed_summary_is_detected() {
    let results = copy_results("summary");
    let path = results.join("combined/summary.json");
    let mut summary: serde_json::Value =
        serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
    summary["llm:gpt-5.4-mini:guarded"]["overall"]["unsafe_execution"] = 0.1.into();
    fs::write(&path, summary.to_string()).unwrap();
    let error = replay::verify(&benchmark(), &results).unwrap_err();
    fs::remove_dir_all(results).unwrap();
    assert!(error.contains("published unsafe_execution"), "{error}");
}

#[test]
fn a_changed_scenario_breaks_the_digest() {
    let source = fs::read_to_string(root().join("benchmark/heldout.jsonl")).unwrap();
    let damaged = source.replacen("\"late_delay\":null", "\"late_delay\":1", 1);
    let damaged = Benchmark::parse(&damaged).unwrap();
    let error =
        replay::verify(&damaged, &root().join("results/recovery-study/heldout")).unwrap_err();
    assert!(error.contains("digest"), "{error}");
}
