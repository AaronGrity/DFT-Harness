//! Only authenticated executor observations enter reconciliation. No adapter
//! here can launch jobs. Commit VerifiedExit once, after preserving evidence.
use crate::{
    journal::{Attempt, Entry, Event},
    local::{self, Job, Receipt},
};
use std::time::Duration;

#[derive(Debug, PartialEq, Eq)]
pub enum Decision {
    Observe,
    Verify,
    Incomplete,
    Pending,
}

pub struct Observation {
    owner: Attempt,
    state: State,
}
enum State {
    Live,
    // Executor proved that all writers stopped, independently of exit data.
    Ended(Option<Receipt>),
}

pub fn reconcile(a: &Attempt, seen: &[Observation]) -> Decision {
    let [observation] = seen else {
        return Decision::Pending;
    };
    if observation.owner != *a {
        return Decision::Pending;
    }
    match &observation.state {
        State::Live => Decision::Observe,
        State::Ended(None) => Decision::Incomplete,
        State::Ended(Some(r)) => {
            if r.schema != 1
                || r.run_id != a.run_id
                || r.stage_id != a.stage_id
                || r.attempt != a.attempt
                || r.token != a.token
                || r.plan_sha256 != a.plan_sha256
                || r.finished_at == 0
                || r.log_sha256.len() != 64
                || !r.log_sha256.bytes().all(|b| b.is_ascii_hexdigit())
            {
                return Decision::Pending;
            }
            match (r.native_exit, r.signal) {
                (None, None) => Decision::Incomplete,
                (Some(0..=255), None) | (None, Some(1..=64)) => Decision::Verify,
                _ => Decision::Pending,
            }
        }
    }
}

/// Poll only the outstanding journal entry. Local checks binding, machine,
/// wrapper identity and completion credential before returning a fact.
pub fn recover_local(entry: &Entry, grace: Duration) -> (Decision, Option<Receipt>) {
    let pending = (Decision::Pending, None);
    let Some(identity) = &entry.identity else {
        return pending;
    };
    if matches!(
        entry.event,
        Event::VerifiedExit | Event::VerifiedNotStarted | Event::Intent
    ) {
        return pending;
    }
    let job = Job {
        attempt: entry.attempt.clone(),
        identity: identity.clone(),
    };
    let result = if entry.cancelled {
        local::stop(&job, grace)
    } else {
        local::observe(&job)
    };
    let state = match result {
        Err(_) => return pending,
        Ok(local::Observation::Running) => State::Live,
        Ok(local::Observation::Finished(r)) => State::Ended(Some(r)),
    };
    let seen = Observation {
        owner: job.attempt,
        state,
    };
    let decision = reconcile(&entry.attempt, std::slice::from_ref(&seen));
    match seen.state {
        State::Ended(r) if decision != Decision::Pending => (decision, r),
        _ => (decision, None),
    }
}

#[cfg(test)]
#[path = "tests/fake_queue.rs"]
mod fake_queue;
#[cfg(test)]
#[path = "tests/recovery.rs"]
mod tests;
