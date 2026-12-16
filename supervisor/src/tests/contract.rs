use super::*;
use std::process::Command;

struct Fixture {
    bytes: Vec<u8>,
    site: Site,
    grant: Grant,
}

fn fixture() -> Fixture {
    let result = Command::new("python3.9")
        .current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../harness"))
        .args([
            "-EsB",
            "-c",
            r#"
import sys, tempfile, hashlib
from dft_agent.checks.freeze import encode
from dft_agent.flow.planner import plan
from pathlib import Path
with tempfile.TemporaryDirectory() as root:
    script = Path(root)/'scan.tcl'
    script.write_bytes(b'set_current_design filter\n')
    stage = dict(id='filter.scan',tool='dofile',design='filter',script='scan.tcl',needs=[],outputs=['out.v'])
    model = dict(name='filter', target=stage['id'], stages=[stage])
    preview = plan(model, {}, [])
    preview.update(project='filter', root=root, target=stage['id'],run_id='run1')
    baseline = dict(schema=1,revision='版本一',root=root,checker_sha256='a'*64,
                   scripts={'scan.tcl':hashlib.sha256(script.read_bytes()).hexdigest()})
    limits = dict(queue_seconds=30,run_seconds=900,total_seconds=1800,concurrency=1,
                  max_attempts=2,candidate_retries=1,license_features=['scan'])
    policy = dict(schema=1,project_id='filter',host='compute',stages=['filter.scan'],
                  allowed_changes=[],limits=limits,tools={'dofile':dict(path='/usr/bin/true',sha256=hashlib.sha256(Path('/usr/bin/true').read_bytes()).hexdigest())})
    raw = encode(preview, baseline, policy)
    assert raw == encode(preview, baseline, policy)
    sys.stdout.buffer.write(raw)
"#,
        ])
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let bytes = result.stdout;
    let p: Plan = parse(&bytes).unwrap();
    assert_eq!(p.baseline.revision, "版本一");
    let site = Site {
        schema: 1,
        host: "compute".into(),
        compute: true,
        isolated_account: true,
        private_storage: true,
        principal: "uid:123".into(),
        limits: p.policy.limits.clone(),
        tools: p.policy.tools.clone(),
        allowed_changes: vec![],
        policy_sha256: p.policy_sha256.clone(),
        baseline_sha256: p.baseline_sha256.clone(),
    };
    let grant = proposal(&bytes, &site, 200).unwrap();
    Fixture { bytes, site, grant }
}
impl Fixture {
    fn check(&self, case: &str) -> Result<Plan> {
        let mut bytes = self.bytes.clone();
        let mut s = self.site.clone();
        let mut g = self.grant.clone();
        let mut p: serde_json::Value = serde_json::from_slice(&bytes)?;
        match case {
            "valid" => {}
            "byte-changed" => bytes.push(b' '),
            "expired" => g.expires_at = 100,
            "new-host" => s.host = "other".into(),
            "login-node" => s.compute = false,
            "model-approval" => g.principal = "model".into(),
            "same-account" => s.isolated_account = false,
            "lower-limit" => s.limits.total_seconds = 1799,
            "duplicate-key" => {
                bytes.splice(1..1, br#""schema":1,"#.iter().copied());
                g.plan_sha256 = sha(&bytes);
            }
            _ => {
                match case {
                    "extra-stage" => {
                        let stage = p["stages"][0].clone();
                        p["stages"].as_array_mut().unwrap().push(stage);
                    }
                    "wider-policy" => p["policy"]["limits"]["total_seconds"] = 1900.into(),
                    "unknown-field" => p["stages"][0]["shell"] = true.into(),
                    "path" => p["stages"][0]["writes"][0] = "../escape".into(),
                    "args" => p["stages"][0]["args"] = serde_json::json!(["-c"]),
                    "missing-read" => p["stages"][0]["reads"] = serde_json::json!(["unbound.v"]),
                    "dash-script" => p["stages"][0]["script"] = "-c".into(),
                    "weaker-license" => {
                        p["stages"][0]["limits"]["license_features"] = serde_json::json!([])
                    }
                    "oversize" => {
                        p["stages"][0]["limits"]["queue_seconds"] = serde_json::json!(4294967296u64)
                    }
                    "synthetic" => p["synthetic"] = true.into(),
                    "ungated-simulation" => p["stages"][0]["task"] = "simulation".into(),
                    "lost-task" => p["goals"][0]["kind"] = "logic".into(),
                    _ => panic!(),
                }
                bytes = serde_json::to_vec(&p)?;
                g.plan_sha256 = sha(&bytes);
            }
        }
        authorize(&bytes, &g, &s, 100)
    }
}
#[test]
fn grant_is_bound_to_the_exact_plan() {
    let f = fixture();
    assert_eq!(f.check("valid").unwrap().target, "filter.scan");
    for case in [
        "byte-changed",
        "expired",
        "new-host",
        "login-node",
        "extra-stage",
        "wider-policy",
        "unknown-field",
        "duplicate-key",
        "model-approval",
        "same-account",
        "lower-limit",
        "path",
        "args",
        "synthetic",
        "ungated-simulation",
        "lost-task",
        "missing-read",
        "dash-script",
        "weaker-license",
        "oversize",
    ] {
        assert!(f.check(case).is_err(), "{case}");
    }
}

#[test]
fn reject_untrusted_control_and_duplicate_fields() {
    let f = fixture();
    let grant = serde_json::to_string(&f.grant).unwrap();
    assert!(parse::<Grant>(grant.replacen('{', r#"{"expires_at":55,"#, 1).as_bytes()).is_err());
    let site = serde_json::to_string(&f.site).unwrap();
    assert!(parse::<Site>(site.replacen('{', r#"{"model":true,"#, 1).as_bytes()).is_err());
    let raw = String::from_utf8(f.bytes)
        .unwrap()
        .replace(r#""scripts":{"#, r#""scripts":{"scan.tcl":"shadow","#);
    assert!(parse::<Plan>(raw.as_bytes()).is_err());

    use std::os::unix::fs::{symlink, PermissionsExt};
    let dir = std::env::temp_dir().join(format!("dft-test-control-{}", std::process::id()));
    fs::create_dir(&dir).unwrap();
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).unwrap();
    let path = dir.join("site.json");
    fs::write(&path, site).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o644)).unwrap();
    assert!(crate::private(&path, false).is_err());
    fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
    crate::private(&path, false).unwrap();
    symlink(&path, dir.join("link")).unwrap();
    assert!(crate::private(&dir.join("link"), false).is_err());
    fs::remove_dir_all(dir).unwrap();
}

// Two independent producers feeding the same target. Re-pin the expanded
// documents so a rejected case cannot pass merely by breaking a digest.
fn branches(second: &str) -> Result<Plan> {
    let mut f = fixture();
    let mut p: Plan = parse(&f.bytes)?;
    let mut target = p.stages.pop().unwrap();
    for (id, output) in [("left", "left.v"), ("right", second)] {
        let mut branch = target.clone();
        branch.id = id.into();
        branch.script = format!("{id}.tcl");
        branch.writes = vec![output.into()];
        branch.checks.outputs = branch.writes.clone();
        p.baseline
            .scripts
            .insert(branch.script.clone(), branch.script_sha256.clone());
        p.policy.stages.push(id.into());
        p.full_flow.push(id.into());
        p.stages.push(branch);
    }
    target.needs = vec!["left".into(), "right".into()];
    target.reads = vec!["left.v".into()];
    p.stages.push(target);
    p.baseline_sha256 = sha(&serde_json::to_vec(&p.baseline)?);
    p.policy_sha256 = sha(&serde_json::to_vec(&p.policy)?);
    f.site.baseline_sha256 = p.baseline_sha256.clone();
    f.site.policy_sha256 = p.policy_sha256.clone();
    let raw = serde_json::to_vec(&p)?;
    authorize(&raw, &proposal(&raw, &f.site, 200)?, &f.site, 100)
}

#[test]
fn no_output_can_replace_another_script() {
    branches("right.v").unwrap();
    assert!(branches("scan.tcl").is_err());
    assert!(branches("left.tcl/child").is_err());
}

#[test]
fn reject_ambiguous_producer() {
    branches("right.v").unwrap();
    assert!(branches("left.v").is_err());
    assert!(branches("left.v/subfile").is_err());
}

#[test]
fn records_require_objects() {
    let f = fixture();
    let raw = serde_json::to_vec(&(
        &f.grant.principal,
        &f.grant.run_id,
        &f.grant.plan_sha256,
        &f.grant.baseline_sha256,
        &f.grant.policy_sha256,
        &f.grant.allowed_changes,
        &f.grant.limits,
        f.grant.expires_at,
    ))
    .unwrap();
    assert!(parse::<Grant>(&raw).is_err());
    let mut plan: serde_json::Value = parse(&f.bytes).unwrap();
    plan["stages"][0]["limits"] = serde_json::json!([30, 900, 1800, 1, 2, 1, ["scan"]]);
    assert!(parse::<Plan>(&serde_json::to_vec(&plan).unwrap()).is_err());
}

/// A stubbed flow, no site configuration or tool launch. Check the Python JSON
/// through the same strict decoder and dependency rules as an actual job.
#[test]
fn offline_flow_builder_contract() {
    let result = Command::new("python3.9")
        .current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/../harness"))
        .args([
            "-EsB",
            "-c",
            r#"
import sys,json
from tests.flow.test_flow_bind import BindFlow
from dft_agent.flow.planning import plan_view
from dft_agent.core.records import compact
case=BindFlow()
case.setUp()
try:
    form, _ = case.stuck_form()
    case.call('sim.stuck',form)
    preview=plan_view(case.root,json.loads(case.profile.read_bytes()),'sim.stuck')
    sys.stdout.buffer.write(compact(case.freeze(preview))+b'\n')
finally:
    case.doCleanups()
"#,
        ])
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let bytes = result.stdout;
    let p: Plan = parse(&bytes).unwrap();
    let site = Site {
        schema: 1,
        host: "local".into(),
        compute: true,
        isolated_account: true,
        private_storage: true,
        principal: "uid:123".into(),
        limits: p.policy.limits.clone(),
        tools: p.policy.tools.clone(),
        allowed_changes: vec![],
        policy_sha256: p.policy_sha256.clone(),
        baseline_sha256: p.baseline_sha256.clone(),
    };
    let grant = proposal(&bytes, &site, 200).unwrap();
    let frozen = authorize(&bytes, &grant, &site, 100).unwrap();
    assert_eq!(frozen.target, "sim.stuck");
    assert_eq!(frozen.stages.len(), 8);
    assert_eq!(frozen.baseline.tsdb_roots.len(), 3);
    assert_eq!(frozen.stages[6].checks.fault_model, "stuck");
    assert_eq!(frozen.stages[7].checks.transcripts.len(), 2);
    let mut sim = frozen.stages[7].clone();
    assert!(!serde_json::to_value(&sim.checks)
        .unwrap()
        .as_object()
        .unwrap()
        .contains_key("chain_transcript"));
    sim.checks.chain_transcript = sim.checks.transcripts[1].clone();
    assert!(sim.valid_checks());
    sim.checks.chain_transcript = "unrelated.log".into();
    assert!(!sim.valid_checks());
    let mut gen = frozen.stages[6].clone();
    gen.checks.chain_transcript = "unrelated.log".into();
    assert!(!gen.valid_checks());
    assert!(!frozen.stages.iter().any(|s| s.id.contains("transition")));
}
