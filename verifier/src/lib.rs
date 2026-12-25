//! A second implementation of the RetryHarbor recovery study, in two parts.
//!
//! * [`world`], [`policy`], [`score`] and [`replay`] re-implement the simulator,
//!   the scripted policies and the scorer, following the protocol
//!   (`docs/11-recovery-study.md`), then replay every published run and compare
//!   each event and each score with the Python record.
//! * [`model`] and [`search`] abstract the recovery problem to a finite game and
//!   search *all* strategies an agent could follow, which checks the paper's
//!   propositions mechanically for bounded parameters.

pub mod model;
pub mod policy;
pub mod replay;
pub mod scenario;
pub mod score;
pub mod search;
pub mod world;

/// Everything here fails closed with a message naming the offending record.
pub type Result<T> = std::result::Result<T, String>;
