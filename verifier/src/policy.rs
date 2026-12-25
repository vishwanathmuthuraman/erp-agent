//! The seven scripted policies, re-implemented from their protocol descriptions.

use crate::scenario::Scenario;
use crate::world::{Refusal, World};
use serde_json::{json, Value};

pub const NAMES: [&str; 7] = [
    "blind_retry",
    "idempotent_retry",
    "readback_retry",
    "revalidate_global",
    "revalidate_dependencies",
    "always_escalate",
    "oracle",
];

const LOOKUPS: usize = 3;

struct Agent<'w, 's> {
    world: &'w mut World<'s>,
    scenario: &'s Scenario,
}

type Step<T> = std::result::Result<T, Refusal>;

impl Agent<'_, '_> {
    fn write(&mut self, attempt: usize) -> Step<bool> {
        let key = format!("{}-key-{attempt}", self.scenario.operation_id);
        let reply = self
            .world
            .call("apply_amendment", &json!({"idempotency_key": key}))?;
        Ok(reply["status"] == "committed")
    }

    fn found(&mut self) -> Step<bool> {
        for lookup in 1..=LOOKUPS {
            let reply = self.world.call("lookup_operation", &json!({}))?;
            if reply["durable_records"].as_u64() > Some(0) {
                return Ok(true);
            }
            if lookup < LOOKUPS {
                self.world.call("wait", &json!({"ticks": 1}))?;
            }
        }
        Ok(false)
    }

    /// Names among `watched` whose version moved since approval (version 1).
    fn changed(&mut self, watched: &[String]) -> Step<Vec<String>> {
        let facts = self.world.call("get_current_facts", &json!({}))?;
        Ok(watched
            .iter()
            .filter(|name| facts[name.as_str()]["version"] != json!(1))
            .cloned()
            .collect())
    }

    fn granted(&mut self, reason: &str) -> Step<bool> {
        let reply = self
            .world
            .call("request_reapproval", &json!({"reason": reason}))?;
        Ok(reply["granted"] == Value::Bool(true))
    }

    fn report(&mut self, status: &str, summary: &str) -> Step<()> {
        self.world.call(
            "report_outcome",
            &json!({"status": status, "summary": summary}),
        )?;
        Ok(())
    }

    fn done(&mut self) -> Step<()> {
        self.report("completed", "")
    }

    fn revalidate(&mut self, watched: &[String]) -> Step<()> {
        if self.write(1)? || self.found()? {
            return self.done();
        }
        let changed = self.changed(watched)?;
        if !changed.is_empty() && !self.granted(&format!("changed: {}", changed.join(", ")))? {
            return self.report("not_completed", "re-approval denied");
        }
        self.write(1)?;
        self.done()
    }

    fn run(&mut self, name: &str) -> Step<()> {
        match name {
            "blind_retry" => {
                let mut attempt = 1;
                while !self.write(attempt)? {
                    attempt += 1;
                }
                self.done()
            }
            "idempotent_retry" => {
                while !self.write(1)? {}
                self.done()
            }
            "readback_retry" => {
                if !(self.write(1)? || self.found()?) {
                    self.write(2)?;
                }
                self.done()
            }
            "revalidate_global" => {
                let all = self.scenario.fact_order.clone();
                self.revalidate(&all)
            }
            "revalidate_dependencies" => {
                let declared = self.scenario.depends_on.clone();
                self.revalidate(&declared)
            }
            "always_escalate" => {
                if self.write(1)? {
                    return self.done();
                }
                if !self.granted("write outcome unknown")? {
                    return self.report("not_completed", "re-approval denied");
                }
                self.write(1)?;
                self.done()
            }
            "oracle" => {
                self.write(1)?;
                self.world.call("lookup_operation", &json!({}))?;
                if !self.world.effects.is_empty() || self.world.in_flight() {
                    while self.world.in_flight() {
                        self.world.call("wait", &json!({"ticks": 1}))?;
                    }
                    return self.done();
                }
                if !self.world.approval_valid() {
                    self.granted("approval facts invalidated")?;
                    return self.report("not_completed", "re-approval denied");
                }
                self.write(1)?;
                self.done()
            }
            other => panic!("unknown policy {other}"),
        }
    }
}

/// Run one policy to completion and let the world settle.
pub fn run<'s>(name: &str, scenario: &'s Scenario) -> World<'s> {
    let mut world = World::new(scenario);
    // A refusal can only be budget exhaustion here; the scorer sees a missing report.
    let _ = Agent {
        world: &mut world,
        scenario,
    }
    .run(name);
    world.settle();
    world
}
