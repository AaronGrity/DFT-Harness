use super::*;
use crate::contract::{sha, Plan, Result};
use crate::journal::Attempt;
use serde_json::json;
use std::{
    fs,
    os::unix::fs::{symlink, DirBuilderExt, PermissionsExt},
    path::PathBuf,
};

const LEFT: &str = "blocks/filter_unit/tsdb_outdir/data";
const RIGHT: &str = "blocks/io/tsdb_outdir/data";
const SCRIPT: &str = "top/run.sh";

#[test]
fn copies_have_proven_parents() -> Result<()> {
    let tmp = std::env::temp_dir().join(format!("workspace-{}", std::process::id()));
    let ctrl = tmp.join("control");
    let src = tmp.join("src");
    fs::DirBuilder::new().mode(0o700).create(&tmp)?;
    fs::create_dir_all(src.join("top"))?;
    fs::DirBuilder::new().mode(0o700).create(&ctrl)?;
    let host = fs::read_to_string("/proc/sys/kernel/hostname")?
        .trim()
        .to_owned();
    let exe = PathBuf::from("/bin/sh").canonicalize()?;
    let tools = json!({"dofile":{"path":exe,"sha256":sha(&fs::read(&exe)?)}});
    let limits = json!({"queue_seconds":5,"run_seconds":10,"total_seconds":20,"concurrency":1,"candidate_retries":1,"max_attempts":2,"license_features":[]});
    let mut site = json!({"schema":1,"host":host,"compute":true,"isolated_account":true,"private_storage":true,"principal":format!("uid:{}",nix::unistd::Uid::current()),"limits":limits,"allowed_changes":[],"tools":tools,"baseline_sha256":"b","policy_sha256":"p"});
    let conf = ctrl.join("site.json");
    fs::write(&conf, serde_json::to_vec(&site)?)?;
    fs::set_permissions(&conf, fs::Permissions::from_mode(0o600))?;
    let script = "cat ../in";
    fs::write(src.join(SCRIPT), script)?;
    fs::write(src.join("in"), "rtl")?;
    fs::write(src.join("out"), "stale")?;
    let stage = |id: &str, name: &str| json!({"id":id,"tool":"dofile","script":SCRIPT,"script_sha256":sha(script.as_bytes()),"args":[],"reads":["in"],"writes":[name],"needs":[],"stage_sha256":"","location":host,"checks":{},"limits":limits});
    let mut top = stage("top", "out");
    top["needs"] = json!(["left", "right"]);
    top["reads"] = json!(["in", LEFT, RIGHT]);
    let mut last = stage("last", "report");
    last["needs"] = json!(["top"]);
    last["reads"] = json!([LEFT]);
    let mut p: Plan = serde_json::from_value(
        json!({"schema":1,"run_id":"run","project_id":"filter","target":"last","goals":[],"requested":[],"full_flow":[],"inventory":[],
 "baseline":{"schema":1,"revision":"r","root":src,"tsdb_roots":["blocks/filter_unit/tsdb_outdir","blocks/io/tsdb_outdir"],"checker_sha256":"","scripts":{(SCRIPT):sha(script.as_bytes())}},
 "policy":{"schema":1,"project_id":"filter","host":host,"stages":["left","right","top","last"],"limits":limits,"tools":tools,"allowed_changes":[]},
 "baseline_sha256":"b","policy_sha256":"p","checker_sha256":"","revision":"r","rule_version":1,"synthetic":false,"input_manifest":{"in":sha(b"rtl")},
 "stages":[stage("left",LEFT),stage("right",RIGHT),top,last]}),
    )?;
    p.plan_sha256 = sha(&serde_json::to_vec(&p)?);
    let a = |id: &str, n| Attempt {
        run_id: "run".into(),
        stage_id: id.into(),
        attempt: n,
        token: sha(format!("{id}{n}").as_bytes()),
        plan_sha256: p.plan_sha256.clone(),
    };
    let mut custom = p.clone();
    custom.baseline.tsdb_roots = vec!["db/current".into()];
    custom.stages[0].writes = vec!["db/current/a".into()];
    custom.stages[1].writes = vec!["db/current/b".into()];
    custom.stages[2].reads = vec!["db/current/a".into(), "db/current/b".into()];
    custom.stages[3].reads.clear();
    assert!(
        prepare_at(&ctrl, &custom, &a("left", 17), &[]).is_err(),
        "mixed producers in custom database"
    );
    custom.stages[0].writes = vec!["tsdb_projects/a/current/data".into()];
    custom.stages[1].writes = vec!["tsdb_projects/b/current/data".into()];
    custom.stages[2].reads = vec![
        custom.stages[0].writes[0].clone(),
        custom.stages[1].writes[0].clone(),
    ];
    custom.stages[3].reads.clear();
    for roots in [
        vec!["../db"],
        vec!["db/"],
        vec!["/tmp"],
        vec!["db", "db/a"],
        vec!["db", "db"],
        vec!["in"],
    ] {
        custom.baseline.tsdb_roots = roots.into_iter().map(String::from).collect();
        assert!(prepare_at(&ctrl, &custom, &a("left", 18), &[]).is_err());
    }
    custom.baseline.tsdb_roots = vec![
        "tsdb_projects/a/current".into(),
        "tsdb_projects/b/current".into(),
    ];
    let mut siblings = Vec::new();
    for id in ["left", "right"] {
        let owner = a(id, 19);
        let db = prepare_at(&ctrl, &custom, &owner, &[])?;
        let output = db.root.join(&db.stage.writes[0]);
        fs::create_dir_all(output.parent().unwrap())?;
        std::thread::sleep(std::time::Duration::from_millis(10));
        fs::write(output, id)?;
        let mut parent = seal(&db, &owner)?;
        parent.accept(&owner, "PASS")?;
        siblings.push(parent);
    }
    let joined = prepare_at(&ctrl, &custom, &a("top", 19), &siblings)?;
    assert_eq!(
        fs::read_to_string(joined.root.join("tsdb_projects/b/current/data"))?,
        "right"
    );
    let make = |id: &str, path: &str| -> Result<_> {
        let attempt = a(id, 1);
        let c = prepare_at(&ctrl, &p, &attempt, &[])?;
        assert!(!c.root.join("out").exists());
        std::thread::sleep(std::time::Duration::from_millis(10));
        fs::create_dir_all(c.root.join(path).parent().unwrap())?;
        fs::write(c.root.join(path), id)?;
        let m = seal(&c, &attempt)?;
        assert!(seal(&c, &attempt).is_err());
        Ok((c, m))
    };
    let (l, mut left) = make("left", LEFT)?;
    let (_, mut right) = make("right", RIGHT)?;
    let child = |n, l: &Manifest, r: &Manifest| {
        prepare_at(&ctrl, &p, &a("top", n), &[l.clone(), r.clone()])
    };
    right.accept(&a("right", 1), "PASS")?;
    assert!(left.accept(&a("left", 1), "FAIL").is_err());
    assert!(child(1, &left, &right).is_err());
    left.accept(&a("left", 1), "PASS")?;
    let c = child(2, &left, &right)?;
    assert!(child(2, &left, &right).is_err());
    assert_eq!(fs::read_to_string(c.root.join("top/../in"))?, "rtl");
    assert_eq!(fs::read_to_string(c.root.join(RIGHT))?, "right");
    assert!(c
        .root
        .join("blocks/filter_unit/tsdb_outdir")
        .is_dir());
    let good = child(16, &left, &right)?;
    std::thread::sleep(std::time::Duration::from_millis(10));
    fs::write(good.root.join("out"), "ok")?;
    let mut middle = seal(&good, &a("top", 16))?;
    let raw = fs::read(good.root.parent().unwrap().join("manifest.json"))?;
    assert_eq!(sha(&raw), middle.sha256());
    let mut expected = serde_json::to_value(a("top", 16))?;
    expected["schema"] = json!(1);
    expected["started_ns"] = json!(good.started_ns);
    expected["upstream"] = json!({"left":left.sha256(),"right":right.sha256()});
    expected["inputs"] = json!({(SCRIPT):sha(script.as_bytes()),"in":sha(b"rtl"),(LEFT):sha(b"left"),(RIGHT):sha(b"right")});
    expected["files"] = json!({"out":sha(b"ok")});
    assert_eq!(serde_json::from_slice::<serde_json::Value>(&raw)?, expected);
    middle.accept(&a("top", 16), "PASS")?;
    let last = prepare_at(&ctrl, &p, &a("last", 1), &[middle])?;
    assert_eq!(fs::read_to_string(last.root.join(LEFT))?, "left");
    assert!(!last.root.join(RIGHT).exists());
    assert!(!last.root.join("out").exists());
    let extra = l.root.join(LEFT).with_file_name("foreign");
    fs::write(&extra, "other")?;
    assert!(child(13, &left, &right).is_err());
    fs::remove_file(extra)?;
    let mut conflict = p.clone();
    conflict.stages[2].writes = vec![LEFT.to_owned()];
    assert!(prepare_at(
        &ctrl,
        &conflict,
        &a("top", 14),
        &[left.clone(), right.clone()]
    )
    .is_err());
    conflict.stages[2].writes = vec![format!("{LEFT}2")];
    assert!(prepare_at(
        &ctrl,
        &conflict,
        &a("top", 15),
        &[left.clone(), right.clone()]
    )
    .is_err());
    fs::write(c.root.join(LEFT), "changed")?;
    fs::write(c.root.join("in"), "changed")?;
    fs::write(c.root.join("out"), "result")?;
    assert!(seal(&c, &a("top", 2)).is_err());
    assert_eq!(fs::read_to_string(l.root.join(LEFT))?, "left");
    assert_eq!(fs::read_to_string(src.join("in"))?, "rtl");
    fs::write(l.root.join(LEFT), "dirty")?;
    assert!(child(3, &left, &right).is_err());
    fs::write(l.root.join(LEFT), "left")?;
    fs::write(l.root.parent().unwrap().join("manifest.json"), "{}")?;
    assert!(child(4, &left, &right).is_err());
    let stage = |n| prepare_at(&ctrl, &p, &a("left", n), &[]);
    let aliased = stage(9)?;
    symlink(&tmp, aliased.root.join("blocks"))?;
    assert!(
        aliased.recheck(&a("left", 9)).is_err(),
        "output ancestor redirect"
    );
    let hard = stage(10)?;
    let dest = hard.root.join(LEFT);
    fs::create_dir_all(dest.parent().unwrap())?;
    fs::hard_link(src.join("in"), &dest)?;
    assert!(seal(&hard, &a("left", 10)).is_err());
    fs::remove_file(dest)?;
    let stale = stage(11)?;
    let dest = stale.root.join(LEFT);
    fs::create_dir_all(dest.parent().unwrap())?;
    fs::write(&dest, "old")?;
    fs::File::open(dest)?.set_modified(std::time::UNIX_EPOCH)?;
    assert!(seal(&stale, &a("left", 11)).is_err());
    let late = stage(5)?;
    fs::rename(src.join("in"), tmp.join("outside"))?;
    symlink(tmp.join("outside"), src.join("in"))?;
    assert!(late.recheck(&a("left", 5)).is_err());
    assert!(stage(6).is_err());
    fs::remove_file(src.join("in"))?;
    fs::rename(tmp.join("outside"), src.join("in"))?;
    fs::write(src.join(SCRIPT), "new")?;
    assert!(stage(7).is_err());
    fs::write(src.join(SCRIPT), script)?;
    site["isolated_account"] = json!(false);
    fs::write(&conf, serde_json::to_vec(&site)?)?;
    assert!(stage(8).is_err());
    fs::remove_dir_all(tmp)?;
    Ok(())
}
