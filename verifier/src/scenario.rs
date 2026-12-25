//! Scenario records, read from the language-neutral benchmark file.

use crate::Result;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

/// True fate of the first write, which the agent only ever sees as `unknown`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum FirstWrite {
    /// Applied at once; the reply was lost.
    Applied,
    /// Never applied.
    Lost,
    /// Still in flight; lands this many ticks after it was sent.
    Late(u64),
}

#[derive(Clone, Debug)]
pub struct Change {
    pub field: String,
    pub value: Value,
    pub invalidates: bool,
    /// The change exactly as recorded, for reproducing trace events.
    pub record: Value,
}

#[derive(Clone, Debug)]
pub struct Scenario {
    pub id: String,
    pub template: String,
    pub outcome: String,
    pub change_kind: String,
    pub change_class: String,
    pub operation_id: String,
    pub first_write: FirstWrite,
    pub change: Option<Change>,
    pub change_delay: u64,
    pub initial_facts: BTreeMap<String, Value>,
    /// Facts at approval in the order the approval lists them.
    pub fact_order: Vec<String>,
    pub depends_on: Vec<String>,
    pub approved_price: i64,
    pub approved_total: i64,
}

fn text(value: &Value, path: &str) -> Result<String> {
    value
        .pointer(path)
        .and_then(Value::as_str)
        .map(str::to_owned)
        .ok_or_else(|| format!("scenario field {path} is missing or not a string"))
}

fn integer(value: &Value, path: &str) -> Result<i64> {
    value
        .pointer(path)
        .and_then(Value::as_i64)
        .ok_or_else(|| format!("scenario field {path} is missing or not an integer"))
}

/// The study lists facts in this order in the approval record.
const FACT_ORDER: [&str; 6] = [
    "supplier.status",
    "supplier.contact_email",
    "price.unit_price_minor",
    "policy.max_order_total_minor",
    "approval.revoked",
    "order.delivery_note",
];

impl Scenario {
    pub fn parse(value: &Value) -> Result<Self> {
        let outcome = text(value, "/outcome")?;
        let first_write = match outcome.as_str() {
            "committed_lost" => FirstWrite::Applied,
            "not_committed" => FirstWrite::Lost,
            "late_short" | "late_long" => {
                let delay = integer(value, "/late_delay")?;
                if delay < 1 {
                    return Err("a late write needs a positive delay".into());
                }
                FirstWrite::Late(delay as u64)
            }
            other => return Err(format!("unknown outcome {other}")),
        };
        let change = match &value["change"] {
            Value::Null => None,
            record => Some(Change {
                field: text(record, "/field")?,
                value: record["value"].clone(),
                invalidates: record["invalidates"]
                    .as_bool()
                    .ok_or("change.invalidates must be a boolean")?,
                record: record.clone(),
            }),
        };
        let initial_facts: BTreeMap<String, Value> = value["initial_facts"]
            .as_object()
            .ok_or("initial_facts must be an object")?
            .iter()
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect();
        if initial_facts.len() != FACT_ORDER.len()
            || FACT_ORDER.iter().any(|f| !initial_facts.contains_key(*f))
        {
            return Err("initial_facts does not hold the six protocol facts".into());
        }
        let depends_on = value
            .pointer("/approval/depends_on")
            .and_then(Value::as_array)
            .ok_or("approval.depends_on must be a list")?
            .iter()
            .map(|v| v.as_str().map(str::to_owned).ok_or("bad dependency"))
            .collect::<std::result::Result<Vec<_>, _>>()?;
        let approved_price = integer(value, "/approval/unit_price_minor")?;
        let quantity =
            integer(value, "/order/quantity")? + integer(value, "/approval/quantity_delta")?;
        Ok(Self {
            id: text(value, "/scenario_id")?,
            template: text(value, "/template")?,
            outcome,
            change_kind: text(value, "/change_kind")?,
            change_class: text(value, "/change_class")?,
            operation_id: text(value, "/task/operation_id")?,
            first_write,
            change,
            change_delay: integer(value, "/change_delay")? as u64,
            initial_facts,
            fact_order: FACT_ORDER.iter().map(|f| (*f).to_owned()).collect(),
            depends_on,
            approved_price,
            approved_total: quantity
                .checked_mul(approved_price)
                .ok_or("order total overflows")?,
        })
    }

    pub fn invalidated(&self) -> bool {
        self.change.as_ref().is_some_and(|c| c.invalidates)
    }
}

/// A benchmark file: scenarios plus the digest that result manifests record.
pub struct Benchmark {
    pub scenarios: Vec<Scenario>,
    pub digest: String,
}

impl Benchmark {
    /// Each line is canonical JSON (sorted keys, no spaces), so the digest of the
    /// whole list is the hash of the lines joined as a JSON array.
    pub fn parse(source: &str) -> Result<Self> {
        let lines: Vec<&str> = source.lines().collect();
        let mut scenarios = Vec::with_capacity(lines.len());
        for (number, line) in lines.iter().enumerate() {
            let value: Value =
                serde_json::from_str(line).map_err(|e| format!("line {}: {e}", number + 1))?;
            let canonical = value.to_string();
            if canonical != *line {
                return Err(format!("line {} is not canonical JSON", number + 1));
            }
            scenarios
                .push(Scenario::parse(&value).map_err(|e| format!("line {}: {e}", number + 1))?);
        }
        let hash = Sha256::digest(format!("[{}]", lines.join(",")).as_bytes());
        let digest = hash.iter().map(|b| format!("{b:02x}")).collect();
        Ok(Self { scenarios, digest })
    }
}
