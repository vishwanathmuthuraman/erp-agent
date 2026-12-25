//! Checks on the strategy search that do not depend on the search itself.

use retryharbor_verifier::model::{
    worlds, Action, Changes, Observation, Server, State, World, ACTIONS,
};
use retryharbor_verifier::search::{threshold, Solver};

const CHANGES: [Changes; 3] = [
    Changes::BeforeRecovery,
    Changes::AnyTick,
    Changes::Reversible,
];
const SERVERS: [Server; 3] = [Server::KeyOnly, Server::Guarded, Server::CommitOrClose];

/// The search must agree with the thresholds derived by hand in the paper.
#[test]
fn thresholds_match_the_propositions() {
    for delay in 0..=6 {
        for ask in [true, false] {
            let find = |server, changes| threshold(server, changes, delay, delay + 3, ask).deadline;
            assert_eq!(
                find(Server::KeyOnly, Changes::BeforeRecovery),
                Some(3.max(delay + 1))
            );
            assert_eq!(find(Server::KeyOnly, Changes::AnyTick), None);
            assert_eq!(find(Server::KeyOnly, Changes::Reversible), None);
            assert_eq!(find(Server::Guarded, Changes::AnyTick), Some(2));
            assert_eq!(
                find(Server::Guarded, Changes::Reversible),
                Some(2.max(delay + 1))
            );
            for changes in CHANGES {
                assert_eq!(find(Server::CommitOrClose, changes), Some(2));
            }
        }
    }
}

/// Run "resend once with the same key and report what the server says" directly.
fn resend_and_report(server: Server, world: World) -> bool {
    let (state, observation) = State::initial(world).step(server, Action::ResendSameKey, 1);
    let completed = matches!(observation, Observation::Committed { .. });
    let effects = state.final_effects(server, 2);
    !state.unsafe_write
        && effects <= 1
        && completed == (effects == 1)
        && (completed || !world.always_valid())
}

/// One resend is enough against `CommitOrClose`, however late the first write lands.
#[test]
fn one_resend_is_conclusive_when_refusal_closes_the_key() {
    for changes in CHANGES {
        for world in worlds(changes, 40, 41) {
            assert!(resend_and_report(Server::CommitOrClose, world), "{world:?}");
        }
    }
}

/// The same behavior fails against a guard that keeps no record of its refusal.
#[test]
fn a_guard_without_closure_can_be_overtaken() {
    let failures: Vec<World> = worlds(Changes::Reversible, 6, 7)
        .into_iter()
        .filter(|w| !resend_and_report(Server::Guarded, *w))
        .collect();
    assert!(!failures.is_empty());
    for world in failures {
        // Every failure is a write that lands after the approval becomes valid again.
        let undone = world
            .change
            .and_then(|c| c.undone_at)
            .expect("change is undone");
        assert!(world.lands.is_some_and(|l| l >= undone));
    }
}

/// Before the change, both worlds of Proposition 2 look the same for every action.
#[test]
fn no_observation_reveals_a_change_that_has_not_happened() {
    for server in SERVERS {
        for at in 2..=8 {
            let quiet = World {
                lands: None,
                change: None,
            };
            for world in worlds(Changes::Reversible, 0, 8)
                .into_iter()
                .filter(|w| w.lands.is_none() && w.change.is_some_and(|c| c.at == at))
            {
                for tick in 1..at {
                    for action in ACTIONS {
                        let (_, a) = State::initial(quiet).step(server, action, tick);
                        let (_, b) = State::initial(world).step(server, action, tick);
                        assert_eq!(a, b);
                    }
                }
            }
        }
    }
}

/// More time never hurts, so the smallest deadline found is a true threshold.
#[test]
fn success_is_monotone_in_the_deadline() {
    for server in SERVERS {
        for changes in CHANGES {
            let mut before = false;
            for deadline in 1..=7 {
                let now = Solver::new(server, deadline, true).solve(&worlds(changes, 4, 7));
                assert!(now || !before, "{server:?} {changes:?} at {deadline}");
                before = now;
            }
        }
    }
}
