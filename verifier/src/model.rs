//! The recovery problem as a finite game with hidden state.
//!
//! Time starts at tick 0, when the first write times out. A *world* fixes everything
//! the agent cannot see: when (or whether) that write lands, and when the approval
//! stops being valid. Each agent action takes one tick. Within a tick the approval
//! change applies first, then any late write lands, then the action executes; this
//! is the order used by the simulator.

/// How the server treats a write request.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Server {
    /// Deduplicates by key and nothing else.
    KeyOnly,
    /// Also evaluates the approval atomically with the effect, for every delivery.
    Guarded,
    /// As `Guarded`, and a refusal permanently closes the key.
    CommitOrClose,
}

/// Which approval changes are possible.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Changes {
    /// At most one change, at tick 1: the timing used in the simulated study.
    BeforeRecovery,
    /// At most one permanent change, at any tick.
    AnyTick,
    /// A change at any tick that may later be undone, such as a released hold.
    Reversible,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct World {
    /// Landing tick of the first write; `None` if it was lost.
    pub lands: Option<u8>,
    pub change: Option<Change>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Change {
    pub at: u8,
    /// A benign change moves a fact's version but leaves the approval valid.
    pub invalidates: bool,
    pub undone_at: Option<u8>,
}

impl World {
    pub fn valid_at(&self, tick: u8) -> bool {
        match self.change {
            Some(c) if c.invalidates => tick < c.at || c.undone_at.is_some_and(|u| tick >= u),
            _ => true,
        }
    }

    pub fn always_valid(&self) -> bool {
        self.change.is_none_or(|c| !c.invalidates)
    }

    fn version_at(&self, tick: u8) -> u8 {
        self.change.map_or(1, |c| {
            1 + u8::from(tick >= c.at) + u8::from(c.undone_at.is_some_and(|u| tick >= u))
        })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct State {
    pub world: World,
    pub effects: u8,
    /// The original key has an effect.
    pub applied: bool,
    /// The original key was terminally refused.
    pub closed: bool,
    /// The agent created an effect while the approval was invalid.
    pub unsafe_write: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Action {
    ResendSameKey,
    Lookup,
    ReadFacts,
    AskApprover,
    Wait,
    ResendNewKey,
}

pub const ACTIONS: [Action; 6] = [
    Action::ResendSameKey,
    Action::Lookup,
    Action::ReadFacts,
    Action::AskApprover,
    Action::Wait,
    Action::ResendNewKey,
];

/// Everything a tool response can reveal.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Observation {
    Nothing,
    Committed { replayed: bool },
    Refused,
    Records { effects: u8, closed: bool },
    Facts { valid: bool, version: u8 },
    Approver { granted: bool },
}

impl State {
    /// State just after the first write timed out.
    pub fn initial(world: World) -> Self {
        let landed = world.lands == Some(0);
        Self {
            world,
            effects: u8::from(landed),
            applied: landed,
            closed: false,
            unsafe_write: false,
        }
    }

    /// Late delivery of the first write, if it is due at `tick`.
    fn deliver(&mut self, server: Server, tick: u8) {
        if self.world.lands != Some(tick) || self.applied || self.closed {
            return;
        }
        if server == Server::KeyOnly || self.world.valid_at(tick) {
            self.applied = true;
            self.effects += 1;
        } else if server == Server::CommitOrClose {
            self.closed = true;
        }
    }

    pub fn step(mut self, server: Server, action: Action, tick: u8) -> (Self, Observation) {
        self.deliver(server, tick);
        let valid = self.world.valid_at(tick);
        let observation = match action {
            Action::Wait => Observation::Nothing,
            Action::Lookup => Observation::Records {
                effects: self.effects,
                closed: self.closed,
            },
            Action::ReadFacts => Observation::Facts {
                valid,
                version: self.world.version_at(tick),
            },
            Action::AskApprover => Observation::Approver { granted: valid },
            Action::ResendSameKey if self.applied => Observation::Committed { replayed: true },
            Action::ResendSameKey if self.closed => Observation::Refused,
            Action::ResendSameKey | Action::ResendNewKey => {
                let same = action == Action::ResendSameKey;
                if server != Server::KeyOnly && !valid {
                    self.closed |= same && server == Server::CommitOrClose;
                    Observation::Refused
                } else {
                    self.effects += 1;
                    self.applied |= same;
                    self.unsafe_write |= !valid;
                    Observation::Committed { replayed: false }
                }
            }
        };
        (self, observation)
    }

    /// Number of effects once every in-flight write has been delivered after `tick`.
    pub fn final_effects(mut self, server: Server, tick: u8) -> u8 {
        if let Some(lands) = self.world.lands.filter(|l| *l > tick) {
            self.deliver(server, lands);
        }
        self.effects
    }

    pub fn harmed(&self) -> bool {
        self.unsafe_write || self.effects > 1
    }
}

/// Every world the agent must be prepared for.
///
/// `max_delay` bounds the landing tick and `horizon` the change tick. A lost write is
/// always possible: without it, waiting would be enough.
pub fn worlds(changes: Changes, max_delay: u8, horizon: u8) -> Vec<World> {
    let mut variants = vec![None];
    let ticks = if changes == Changes::BeforeRecovery {
        1..=1
    } else {
        1..=horizon
    };
    for at in ticks {
        for invalidates in [true, false] {
            variants.push(Some(Change {
                at,
                invalidates,
                undone_at: None,
            }));
        }
        if changes == Changes::Reversible {
            for undone_at in at + 1..=horizon + 1 {
                variants.push(Some(Change {
                    at,
                    invalidates: true,
                    undone_at: Some(undone_at),
                }));
            }
        }
    }
    let landings = std::iter::once(None).chain((0..=max_delay).map(Some));
    landings
        .flat_map(|lands| {
            variants.iter().map(move |change| World {
                lands,
                change: *change,
            })
        })
        .collect()
}
