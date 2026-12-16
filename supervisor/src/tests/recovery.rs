use super::{fake_queue::Queue, *};

fn attempt() -> Attempt {
    Attempt {
        run_id: "run".into(),
        stage_id: "dc".into(),
        attempt: 1,
        token: "a".repeat(64),
        plan_sha256: "b".repeat(64),
    }
}
fn receipt(a: &Attempt) -> Receipt {
    Receipt {
        schema: 1,
        run_id: a.run_id.clone(),
        stage_id: a.stage_id.clone(),
        attempt: a.attempt,
        token: a.token.clone(),
        plan_sha256: a.plan_sha256.clone(),
        native_exit: Some(139),
        signal: None,
        log_sha256: "d".repeat(64),
        finished_at: 110,
    }
}

#[test]
fn recovery_never_resubmits() {
    let a = attempt();
    let mut q = Queue::default();
    let key = q.submit(&a);
    assert_eq!(q.query(&a, None, 104, false), Decision::Pending);
    assert_eq!(q.query(&a, None, 105, false), Decision::Observe);
    q.offline = true;
    assert_eq!(q.query(&a, Some(&key), 105, true), Decision::Pending);
    q.offline = false;
    q.refuse_cancel = true;
    assert_eq!(q.query(&a, Some(&key), 105, true), Decision::Pending);
    q.refuse_cancel = false;
    q.rows[0].key.submitted += 1;
    assert_eq!(q.query(&a, Some(&key), 106, true), Decision::Pending);
    q.rows[0].key = key.clone();
    q.rows[0].owner.token.push('x');
    assert_eq!(q.query(&a, Some(&key), 106, true), Decision::Pending);
    assert_eq!(q.rows.len(), 1);
    assert!(q.killed.is_empty());

    let mut q = Queue::default();
    q.submit(&a);
    q.submit(&a);
    assert_eq!(q.query(&a, None, 106, true), Decision::Pending);
    assert!(q.killed.is_empty());
    assert_eq!(q.rows.len(), 2);

    let mut q = Queue::default();
    let key = q.submit(&a);
    assert_eq!(q.query(&a, Some(&key), 106, true), Decision::Incomplete);
    assert!(q.killed == [key]);
}

#[test]
fn late_receipt_requires_owner_and_exit() {
    let a = attempt();
    let mut q = Queue::default();
    let k = q.submit(&a);
    q.rows[0].done = true;
    assert_eq!(q.query(&a, Some(&k), 110, false), Decision::Incomplete);
    let mut r = receipt(&a);
    r.attempt += 1;
    q.rows[0].receipt = Some(r);
    assert_eq!(q.query(&a, Some(&k), 111, false), Decision::Pending);
    let mut r = receipt(&a);
    r.native_exit = None;
    q.rows[0].receipt = Some(r);
    assert_eq!(q.query(&a, Some(&k), 112, false), Decision::Incomplete);
    q.rows[0].receipt = Some(receipt(&a));
    assert_eq!(q.query(&a, Some(&k), 113, false), Decision::Verify);
}

#[test]
fn ambiguous_or_foreign_observations_freeze() {
    let a = attempt();
    let live = || Observation {
        owner: a.clone(),
        state: State::Live,
    };
    assert_eq!(reconcile(&a, &[]), Decision::Pending);
    assert_eq!(reconcile(&a, &[live(), live()]), Decision::Pending);
    let mut other = live();
    other.owner.plan_sha256.push('x');
    assert_eq!(reconcile(&a, &[other]), Decision::Pending);
}

#[test]
fn controller_killed_live_and_after_receipt() -> crate::Result<()> {
    crate::local::tests::driver("recovery-fixture")
}
