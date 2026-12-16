use super::*;
use serde_json::json;
use std::{
    env,
    os::unix::fs::{symlink, DirBuilderExt},
    process::Command,
    thread,
    time::Duration,
};
fn plan(root: &Path, run: &str, name: &str) -> Plan {
    let limits = json!({"queue_seconds":5,"run_seconds":10,"total_seconds":20,"concurrency":1,"candidate_retries":1,"max_attempts":2,"license_features":[]});
    let mut p:Plan=serde_json::from_value(json!({
        "schema":1,"run_id":run,"project_id":"filter","target":"filter.scan","goals":[],"requested":[],"full_flow":[],"inventory":[],
        "baseline":{"schema":1,"revision":"r","root":root.join("project"),"checker_sha256":"","scripts":{}},
        "policy":{"schema":1,"project_id":"filter","host":"host","stages":["filter.scan"],"limits":limits,"tools":{},"allowed_changes":[]},
        "baseline_sha256":"b".repeat(64),"policy_sha256":"","checker_sha256":"","revision":"r","rule_version":1,"synthetic":false,"input_manifest":{},
        "stages":[{"id":"filter.scan","tool":"dofile","args":[],"script":"run","needs":[],"reads":[],"writes":[name],"script_sha256":"","stage_sha256":"","location":"host","limits":limits,"checks":{}}]
    })).unwrap();
    p.plan_sha256 = crate::contract::sha(&serde_json::to_vec(&p).unwrap());
    p
}
#[test]
fn intent_outlives_the_lock() -> Result<()> {
    if let Some(path) = env::var_os("JOURNAL_CHILD_ROOT") {
        let root = PathBuf::from(path);
        let mut j = Journal::open(&root, "run1")?;
        let a = j.reserve(&plan(&root, "run1", "tsdb/a"), "filter.scan")?;
        fs::write(root.join("token"), a.token)?;
        fs::rename(root.join("token"), root.join("ready"))?;
        thread::sleep(Duration::from_secs(15));
        panic!("expected SIGKILL")
    }
    let root = env::temp_dir().join(format!("journal-test-{}", std::process::id()));
    fs::DirBuilder::new().mode(0o700).create(&root)?;
    fs::create_dir_all(root.join("project/tsdb"))?;
    symlink("tsdb", root.join("project/alias"))?;
    let mut child = Command::new(env::current_exe()?)
        .args(["--exact", "journal::tests::intent_outlives_the_lock"])
        .env("JOURNAL_CHILD_ROOT", &root)
        .spawn()?;
    for _ in 0..500 {
        if root.join("ready").exists() {
            break;
        }
        assert!(child.try_wait()?.is_none());
        thread::sleep(Duration::from_millis(10));
    }
    let token = fs::read_to_string(root.join("ready"))?;
    assert!(Journal::open(&root, "run1").is_err());
    let mut other = Journal::open(&root, "run2")?;
    let reserve = |j: &mut Journal, path: &str| j.reserve(&plan(&root, "run2", path), "filter.scan");
    assert!(reserve(&mut other, "alias/a").is_err());
    child.kill()?;
    child.wait()?;
    let mut j = Journal::open(&root, "run1")?;
    let a = j.pending()?.unwrap();
    assert_eq!(a.token, token);
    assert_eq!(a.attempt, 1);
    assert!(j
        .reserve(&plan(&root, "run1", "tsdb/a"), "filter.scan")
        .is_err());
    for name in ["alias/a", "alias/b", "tsdb", "tsdb/a/b"] {
        assert!(reserve(&mut other, name).is_err());
    }
    let mut fake = a.clone();
    fake.token.push('x');
    assert!(j.record(&fake, Event::Pending).is_err());
    assert!(j.record(&a, Event::VerifiedExit).is_err());
    j.record(&a, Event::Pending)?;
    assert!(reserve(&mut other, "tsdb/a").is_err());
    Journal::open(&root, "run3")?.reserve(&plan(&root, "run3", "safe/x"), "filter.scan")?;
    j.record(&a, Event::VerifiedNotStarted)?;
    assert!(j.record(&a, Event::VerifiedNotStarted).is_err());
    let b = reserve(&mut other, "tsdb/a")?;
    let id = Identity {
        host: "host".into(),
        boot_id: "abc".into(),
        pid: 7,
        pgid: 7,
        start_ticks: 45,
        credential_ref: "local".into(),
    };
    other.record(&b, Event::Started(id.clone()))?;
    assert!(other.record(&b, Event::Started(id.clone())).is_err());
    other.record(&b, Event::CancelRequested)?;
    other.record(&b, Event::Pending)?;
    assert!(other.record(&b, Event::VerifiedNotStarted).is_err());
    thread::sleep(Duration::from_millis(40));
    let before = other.elapsed()?;
    drop(other);
    let mut other = Journal::open(&root, "run2")?;
    assert!(other.elapsed()? >= before && before >= Duration::from_millis(20));
    let entry = other.entries()?.remove(0);
    assert_eq!(entry.identity, Some(id));
    assert!(entry.cancelled);
    assert_eq!(entry.event, Event::Pending);
    other.record(&b, Event::VerifiedExit)?;
    assert!(reserve(&mut other, "different").is_err());
    let c = reserve(&mut other, "tsdb/a")?;
    assert_eq!(c.attempt, 2);
    assert_ne!(b.token, c.token);
    other.record(&c, Event::VerifiedNotStarted)?;
    assert!(reserve(&mut other, "tsdb/a").is_err());
    drop(other);
    let mut fourth = Journal::open(&root, "run4")?;
    fs::write(root.join("project/src"), "input")?;
    fs::hard_link(root.join("project/src"), root.join("project/link"))?;
    assert!(fourth
        .reserve(&plan(&root, "run4", "link"), "filter.scan")
        .is_err());
    let p = plan(&root, "run4", "new");
    let fourth_a = fourth.reserve(&p, "filter.scan")?;
    fourth.record(&fourth_a, Event::VerifiedNotStarted)?;
    fourth
        .db
        .execute("UPDATE runs SET boot='old' WHERE run='run4'", [])?;
    assert!(fourth.reserve(&p, "filter.scan").is_err());
    drop(fourth);
    drop(j);
    fs::remove_dir_all(root)?;
    Ok(())
}

#[test]
fn reservation_keeps_both_alias_and_target() -> Result<()> {
    let root = env::temp_dir().join(format!("alias-test-{}", std::process::id()));
    fs::DirBuilder::new().mode(0o700).create(&root)?;
    let project = root.join("project");
    fs::create_dir_all(project.join("first"))?;
    fs::create_dir(project.join("second"))?;
    symlink("first", project.join("tsdb"))?;
    Journal::open(&root, "old")?.reserve(&plan(&root, "old", "tsdb/x"), "filter.scan")?;
    fs::remove_file(project.join("tsdb"))?;
    symlink("second", project.join("tsdb"))?;
    for path in ["first/y", "tsdb/y"] {
        assert!(Journal::open(&root, "new")?
            .reserve(&plan(&root, "new", path), "filter.scan")
            .is_err());
    }
    fs::remove_dir_all(root)?;
    Ok(())
}

#[test]
fn nested_bind_alias_blocks_different_suffixes() -> Result<()> {
    let root = env::temp_dir().join(format!("bind-test-{}", std::process::id()));
    fs::DirBuilder::new().mode(0o700).create(&root)?;
    for dir in ["a/db", "b/db"] {
        fs::create_dir_all(root.join(dir))?;
    }
    let held = claims(&root, &["a/db/x".into()])?;
    let mut next = claims(&root, &["b/db/y".into()])?;
    let conflicts = |other: &[Claim]| held.iter().any(|a| other.iter().any(|b| a.conflicts(b)));
    assert!(!conflicts(&next));
    // Model two fixed bind mounts without mount privileges. Only the two
    // db directories have the same physical identity below the project.
    let a = root.join("a/db").metadata()?;
    let b = root.join("b/db").metadata()?;
    for claim in &mut next {
        for (dev, ino, _) in &mut claim.anchors {
            if (*dev, *ino) == (b.dev(), b.ino()) {
                (*dev, *ino) = (a.dev(), a.ino());
            }
        }
    }
    fs::remove_dir_all(root)?;
    assert!(conflicts(&next));
    Ok(())
}
