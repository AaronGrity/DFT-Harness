//! Deterministic queue with delayed visibility and independently delayed receipts.
use super::*;

#[derive(Clone, PartialEq, Eq)]
pub struct Key {
    pub site: &'static str,
    pub queue: &'static str,
    pub id: u64,
    pub submitted: u64,
}

#[derive(Clone)]
pub struct Row {
    pub key: Key,
    pub owner: Attempt,
    pub visible: u64,
    pub done: bool,
    pub receipt: Option<Receipt>,
}

#[derive(Default)]
pub struct Queue {
    pub rows: Vec<Row>,
    pub offline: bool,
    pub refuse_cancel: bool,
    pub killed: Vec<Key>,
}

impl Queue {
    pub fn submit(&mut self, a: &Attempt) -> Key {
        let key = Key {
            site: "lab",
            queue: "short",
            id: 1 + self.rows.len() as u64,
            submitted: 100,
        };
        self.rows.push(Row {
            key: key.clone(),
            owner: a.clone(),
            visible: 105,
            done: false,
            receipt: None,
        });
        key
    }

    pub fn query(&mut self, a: &Attempt, ack: Option<&Key>, now: u64, cancel: bool) -> Decision {
        if self.offline {
            return Decision::Pending;
        }
        // An incomplete token index cannot establish uniqueness.
        let mut matches: Vec<_> = self
            .rows
            .iter_mut()
            .filter(|r| {
                r.owner.token == a.token
                    || ack.is_some_and(|k| {
                        k.id == r.key.id && k.site == r.key.site && k.queue == r.key.queue
                    })
            })
            .collect();
        let mut seen = Vec::new();
        for row in &matches {
            if row.visible > now
                || row.key.site != "lab"
                || row.key.queue != "short"
                || row.key.submitted != 100
                || ack.is_some_and(|k| *k != row.key)
            {
                return Decision::Pending;
            }
            seen.push(Observation {
                owner: row.owner.clone(),
                state: if row.done {
                    State::Ended(row.receipt.clone())
                } else {
                    State::Live
                },
            });
        }
        let decision = reconcile(a, &seen);
        if cancel && decision == Decision::Observe {
            if self.refuse_cancel {
                return Decision::Pending;
            }
            let row = &mut matches[0];
            self.killed.push(row.key.clone());
            row.done = true;
            seen[0].state = State::Ended(None);
            return reconcile(a, &seen);
        }
        decision
    }
}
