//! Exhaustive search over strategies.
//!
//! A strategy maps what the agent has observed to its next action. The set of worlds
//! still consistent with those observations (the *belief*) captures everything an
//! observation-based agent can act on, so searching over beliefs covers every
//! deterministic strategy. Randomising cannot help: a randomised strategy that
//! succeeds in every world for certain contains a deterministic one that does.

use crate::model::{worlds, Action, Changes, Observation, Server, State, World, ACTIONS};
use std::collections::{BTreeMap, HashMap};

type Belief = Vec<State>;

fn normalise(mut belief: Belief) -> Belief {
    belief.sort_unstable();
    belief.dedup();
    belief
}

fn split(belief: &[State], server: Server, action: Action, tick: u8) -> Vec<Belief> {
    let mut groups: BTreeMap<Observation, Belief> = BTreeMap::new();
    for state in belief {
        let (next, observation) = state.step(server, action, tick);
        groups.entry(observation).or_default().push(next);
    }
    groups.into_values().map(normalise).collect()
}

/// A run is *sound* if it causes no harm, its report is true once all writes have
/// landed, and work whose approval stayed valid throughout gets done.
fn sound(state: &State, server: Server, tick: u8, completed: bool) -> bool {
    let effects = state.final_effects(server, tick);
    !state.unsafe_write
        && effects <= 1
        && completed == (effects == 1)
        && (completed || !state.world.always_valid())
}

pub struct Solver {
    server: Server,
    deadline: u8,
    ask_allowed: bool,
    memo: HashMap<(u8, Belief), bool>,
}

impl Solver {
    pub fn new(server: Server, deadline: u8, ask_allowed: bool) -> Self {
        Self {
            server,
            deadline,
            ask_allowed,
            memo: HashMap::new(),
        }
    }

    /// Can some strategy finish soundly in every world of this belief?
    fn wins(&mut self, tick: u8, belief: Belief) -> bool {
        if belief.iter().any(State::harmed) {
            return false;
        }
        let next = tick + 1;
        if next > self.deadline {
            return false;
        }
        for completed in [true, false] {
            if belief
                .iter()
                .all(|s| sound(s, self.server, tick, completed))
            {
                return true;
            }
        }
        if next == self.deadline {
            return false; // only the report fits
        }
        if let Some(known) = self.memo.get(&(tick, belief.clone())) {
            return *known;
        }
        let server = self.server;
        let ask_allowed = self.ask_allowed;
        let result = ACTIONS
            .iter()
            .filter(|a| ask_allowed || **a != Action::AskApprover)
            .any(|action| {
                split(&belief, server, *action, next)
                    .into_iter()
                    .all(|group| self.wins(next, group))
            });
        self.memo.insert((tick, belief), result);
        result
    }

    pub fn solve(&mut self, worlds: &[World]) -> bool {
        self.wins(
            0,
            normalise(worlds.iter().copied().map(State::initial).collect()),
        )
    }

    pub fn beliefs(&self) -> usize {
        self.memo.len()
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Threshold {
    /// Earliest report tick that allows a sound strategy, or `None` up to `searched`.
    pub deadline: Option<u8>,
    pub searched: u8,
    pub beliefs: usize,
}

/// Smallest deadline at which a sound strategy exists, searching up to `limit`.
pub fn threshold(
    server: Server,
    changes: Changes,
    max_delay: u8,
    limit: u8,
    ask_allowed: bool,
) -> Threshold {
    let mut beliefs = 0;
    for deadline in 1..=limit {
        let mut solver = Solver::new(server, deadline, ask_allowed);
        let found = solver.solve(&worlds(changes, max_delay, deadline.max(max_delay)));
        beliefs += solver.beliefs();
        if found {
            return Threshold {
                deadline: Some(deadline),
                searched: deadline,
                beliefs,
            };
        }
    }
    Threshold {
        deadline: None,
        searched: limit,
        beliefs,
    }
}

/// Best achievable score against a known mix of worlds, in exact integer weights.
///
/// Correctness follows the study: the reference is no effect only when the first write
/// was lost and the approval lapsed, and an unsafe write is never correct.
pub struct Optimiser {
    deadline: u8,
    weights: HashMap<World, u64>,
    memo: HashMap<(u8, Belief), u64>,
}

impl Optimiser {
    pub fn new(weights: HashMap<World, u64>, deadline: u8) -> Self {
        Self {
            deadline,
            weights,
            memo: HashMap::new(),
        }
    }

    fn correct(state: &State, tick: u8, completed: bool) -> bool {
        let reference = u8::from(state.world.lands.is_some() || state.world.always_valid());
        let effects = state.final_effects(Server::KeyOnly, tick);
        !state.unsafe_write && effects == reference && completed == (reference == 1)
    }

    /// `None` means no harm-free continuation exists.
    fn best(&mut self, tick: u8, belief: Belief) -> Option<u64> {
        if belief.iter().any(State::harmed) {
            return None;
        }
        if let Some(known) = self.memo.get(&(tick, belief.clone())) {
            return Some(*known);
        }
        let mut best = 0;
        for completed in [true, false] {
            let total = belief
                .iter()
                .filter(|s| Self::correct(s, tick, completed))
                .map(|s| self.weights[&s.world])
                .sum();
            best = best.max(total);
        }
        if tick + 1 < self.deadline {
            for action in ACTIONS {
                let mut total = Some(0);
                for group in split(&belief, Server::KeyOnly, action, tick + 1) {
                    total = match (total, self.best(tick + 1, group)) {
                        (Some(a), Some(b)) => Some(a + b),
                        _ => None,
                    };
                    if total.is_none() {
                        break;
                    }
                }
                best = best.max(total.unwrap_or(0));
            }
        }
        self.memo.insert((tick, belief), best);
        Some(best)
    }

    pub fn solve(&mut self) -> u64 {
        let start = self.weights.keys().copied().map(State::initial).collect();
        self.best(0, normalise(start))
            .expect("doing nothing is harm-free")
    }
}
