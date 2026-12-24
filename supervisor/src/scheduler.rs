//! Serial scheduler. SQLite owns reservations and terminal transitions.
//! Trusted launch snapshots and immutable decisions live outside job directories.
//! published.json is a replaceable read model, never a scheduling input.
use crate::{
    change::{self, Candidate, Patch},
    contract::{authorize, parse, sha, valid_id, Grant, Plan, Result, Stage},
    control_root,
    journal::{Attempt, Entry, Event, Journal},
    local::{self, Receipt},
    now, private,
    recovery::{recover_local, Decision},
    site_at,
    workspace::{self, Case, Manifest},
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    env, fs,
    io::Write,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::atomic::{AtomicBool, Ordering},
    thread,
    time::Duration,
};

fn read(path: &Path) -> Result<Vec<u8>> {
    private(path, false)?;
    Ok(fs::read(path)?)
}
fn grant(run: &str) -> Result<Grant> {
    if !valid_id(run) {
        return Err("invalid run id".into());
    }
    parse(&read(&control_root()?.join(format!("{run}.grant.json")))?)
}

fn checker(p: &Plan) -> Result<Command> {
    let app = env::current_exe()?.with_file_name("dft.pyz");
    if !app.symlink_metadata()?.is_file() || sha(&fs::read(&app)?) != p.checker_sha256 {
        return Err("mismatched checker".into());
    }
    let mut cmd = Command::new("/usr/bin/python3.9");
    cmd.env_clear()
        .env("PATH", "/usr/bin:/bin")
        .args(["-I", "-S", "-B"])
        .arg(app);
    Ok(cmd)
}
fn authorized(bytes: &[u8], run: &str) -> Result<Plan> {
    let p = authorize(bytes, &grant(run)?, &site_at(&control_root()?)?, now()?)?;
    checker(&p)?;
    Ok(p)
}
fn run_dir(run: &str) -> Result<PathBuf> {
    if !valid_id(run) {
        return Err("invalid run id".into());
    }
    Ok(control_root()?.join("runs").join(run))
}

// A point-in-time explanation only. Never creates control state or reserves
// a job. The scheduler repeats all authorization checks at dispatch.
fn readiness(root: &Path, path: &Path, expected: &str) -> &'static str {
    let Ok(raw) = workspace::reviewed_plan(path, expected) else {
        return "PLAN";
    };
    let Ok(plan) = parse::<Plan>(&raw) else {
        return "PLAN";
    };
    let Ok(site) = site_at(root) else {
        return "SITE";
    };
    let Ok(g) = grant(&plan.run_id) else {
        return "GRANT";
    };
    let Ok(time) = now() else {
        return "CLOCK";
    };
    if g.expires_at <= time {
        return "EXPIRED";
    }
    let Ok(accepted) = authorize(&raw, &g, &site, time) else {
        return "POLICY";
    };
    if checker(&accepted).is_err() {
        return "CHECKER";
    }
    if root
        .join("runs")
        .join(&accepted.run_id)
        .try_exists()
        .unwrap_or(true)
    {
        return "USED";
    }
    if workspace::verify_sources(&accepted).is_err() {
        return "INPUT";
    }
    "READY"
}

#[derive(Deserialize, Serialize, PartialEq, Debug)]
#[serde(rename_all = "UPPERCASE")]
enum Status {
    Pass,
    Fail,
    Incomplete,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Answer {
    schema: u8,
    run_id: String,
    stage_id: String,
    attempt: u32,
    token: String,
    plan_sha256: String,
    rule_version: u8,
    request_sha256: String,
    status: Status,
    reasons: Vec<String>,
    risks: Vec<String>,
    evidence_ids: Vec<String>,
}

fn check(
    p: &Plan,
    a: &Attempt,
    case: &Case,
    receipt: &Receipt,
    manifest: Option<&Manifest>,
) -> Result<Answer> {
    let mut request = serde_json::to_value(a)?;
    let obj = request.as_object_mut().ok_or("invalid attempt")?;
    obj.extend([
        ("schema".into(),json!(1)),
        ("rule_version".into(),json!(p.rule_version)),
        ("stage".into(),json!(case.stage)),
        ("case_root".into(),json!(case.root)),
        ("receipt".into(),json!(receipt)),
        ("manifest".into(), json!({"inputs":case.inputs(),"upstream":case.upstream(),"tsdb_roots":p.baseline.tsdb_roots,"manifest_sha256":manifest.map(Manifest::sha256)}))
    ]);
    let raw = serde_json::to_vec(&request)?;
    let mut child = checker(p)?
        .arg("--worker")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?;
    let written = child.stdin.take().ok_or("checker input")?.write_all(&raw);
    let out = child.wait_with_output()?;
    written?;
    if !out.status.success() {
        return Err("checker exited unsuccessfully".into());
    }
    let ans: Answer = parse(&out.stdout)?;
    if ans.schema != 1
        || ans.rule_version != p.rule_version
        || ans.run_id != a.run_id
        || ans.stage_id != a.stage_id
        || ans.attempt != a.attempt
        || ans.token != a.token
        || ans.plan_sha256 != a.plan_sha256
        || ans.request_sha256 != sha(&raw)
    {
        return Err("foreign checker result".into());
    }
    if ans.status == Status::Pass {
        let m = manifest.ok_or("missing manifest")?;
        let mut ids = BTreeSet::from([
            format!("receipt.json#{}", sha(&serde_json::to_vec(receipt)?)),
            format!("tool.log#{}", receipt.log_sha256),
            format!("manifest.json#{}", m.sha256()),
        ]);
        for (name, h) in m.inputs().iter().chain(m.files()) {
            ids.insert(format!("{name}#{h}"));
        }
        if ids != ans.evidence_ids.iter().cloned().collect() || !ans.reasons.is_empty() {
            return Err("unchecked evidence".into());
        }
    }
    Ok(ans)
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Record {
    owner: Attempt,
    receipt: Receipt,
    manifest_sha256: Option<String>,
    status: Status,
    reasons: Vec<String>,
    risks: Vec<String>,
    evidence_ids: Vec<String>,
    elapsed_ms: u64,
}

fn adjudicate(
    p: &Plan,
    entry: &Entry,
    case: &Case,
    receipt: Receipt,
    elapsed: Duration,
    timed_out: bool,
) -> Result<Record> {
    let a = &entry.attempt;
    let seal = run_dir(&p.run_id)?.join(format!("{}.seal", a.token));
    let expected: Option<String> = parse(&read(&seal)?)?;
    let m = workspace::restore(case, a).and_then(|m| {
        if Some(m.sha256()) != expected.as_deref() {
            return Err("unsealed or changed manifest".into());
        }
        Ok(m)
    });
    let mut rec = Record {
        owner: a.clone(),
        receipt,
        manifest_sha256: expected,
        status: Status::Incomplete,
        reasons: vec![],
        risks: vec![],
        evidence_ids: vec![],
        elapsed_ms: elapsed.as_millis().try_into()?,
    };
    match check(p, a, case, &rec.receipt, m.as_ref().ok()) {
        Ok(ans) => {
            rec.status = ans.status;
            rec.reasons = ans.reasons;
            rec.risks = ans.risks;
            rec.evidence_ids = ans.evidence_ids;
        }
        Err(e) => rec.reasons.push(format!("checker unavailable: {e}")),
    }
    if let Err(e) = m {
        if rec.manifest_sha256.is_some() {
            rec.status = Status::Fail;
        }
        rec.reasons
            .push(format!("cannot verify sealed evidence: {e}"));
    }
    if rec.receipt.native_exit.is_some_and(|v| v != 0) || rec.receipt.signal.is_some() {
        rec.status = Status::Fail;
        rec.reasons.push(format!(
            "native exit {:?}, signal {:?}",
            rec.receipt.native_exit, rec.receipt.signal
        ));
    } else if entry.cancelled || rec.receipt.native_exit != Some(0) {
        if rec.status == Status::Pass {
            rec.status = Status::Incomplete;
        }
        rec.reasons.push("cancelled or missing exit".into());
    }
    if timed_out {
        rec.reasons.push("budget timeout".into());
    }
    Ok(rec)
}

fn accepted(case: &Case, rec: &Record) -> Result<Manifest> {
    let a = &rec.owner;
    let mut m = workspace::restore(case, a)?;
    if Some(m.sha256()) != rec.manifest_sha256.as_deref() || m.upstream() != case.upstream() {
        return Err("changed manifest".into());
    }
    m.pin_exit(
        sha(&serde_json::to_vec(&rec.receipt)?),
        rec.receipt.log_sha256.clone(),
    );
    m.accept(a, "PASS")?;
    Ok(m)
}

fn cancel(dir: &Path) -> Result<()> {
    match local::publish(dir, "cancel.json", &true) {
        Ok(()) => Ok(()),
        Err(_) if dir.join("cancel.json").try_exists()? => Ok(()),
        Err(e) => Err(e),
    }
}
fn cancelled(dir: &Path, signal: &AtomicBool) -> Result<bool> {
    if signal.load(Ordering::SeqCst) && !dir.join("cancel.json").try_exists()? {
        cancel(dir)?;
    }
    Ok(dir.join("cancel.json").try_exists()?)
}

fn observe(
    p: &Plan,
    j: &mut Journal,
    dir: &Path,
    entry: &mut Entry,
    signal: &AtomicBool,
) -> Result<Option<(Receipt, Duration, bool)>> {
    let stage = p
        .stages
        .iter()
        .find(|s| s.id == entry.attempt.stage_id)
        .ok_or("unknown stage")?;
    let stopped = dir.join(format!("{}.stopped", entry.attempt.token));
    let expired = |total: Duration, age: Duration| {
        total.as_secs() >= stage.limits.total_seconds as u64
            || age.as_secs() >= stage.limits.run_seconds as u64
    };
    loop {
        let (decision, receipt) = recover_local(entry, Duration::from_secs(1));
        match decision {
            Decision::Observe => {
                if !entry.cancelled
                    && (cancelled(dir, signal)?
                        || (!stopped.try_exists()? && expired(j.elapsed()?, j.age(entry)?)))
                {
                    cancel(dir)?;
                    j.record(&entry.attempt, Event::CancelRequested)?;
                    entry.cancelled = true;
                    entry.event = Event::CancelRequested;
                } else {
                    thread::sleep(Duration::from_millis(30));
                }
            }
            Decision::Pending => {
                j.record(&entry.attempt, Event::Pending)?;
                return Ok(None);
            }
            Decision::Verify | Decision::Incomplete => {
                let (owner, (boot, ms)): (Attempt, (String, u64)) = parse(&read(&stopped)?)?;
                if owner != entry.attempt {
                    return Err("foreign completion clock".into());
                }
                let (total, age) = j.stopped(entry, &boot, ms)?;
                if !entry.cancelled && expired(total, age) {
                    cancel(dir)?;
                    j.record(&entry.attempt, Event::CancelRequested)?;
                    entry.cancelled = true;
                }
                return Ok(receipt.map(|r| (r, age, expired(total, age))));
            }
        }
    }
}

fn blocked(stage: &Stage, reason: String) -> Value {
    json!({"id":stage.id,"job_state":"blocked","status":"BLOCKED","reasons":[reason]})
}

pub struct Summary {
    value: Value,
    code: i32,
}
impl Summary {
    fn publish(j: &Journal, p: &Plan, rows: &[Value], state: &str) -> Result<Self> {
        let dir = run_dir(&p.run_id)?;
        let latest: BTreeMap<_, _> = rows
            .iter()
            .map(|r| (r["id"].as_str().unwrap(), r))
            .collect();
        let passed: BTreeSet<_> = latest
            .values()
            .filter(|v| v["status"] == "PASS")
            .filter_map(|r| r["id"].as_str())
            .collect();
        let scope = |ids: &Vec<String>, omitted: &[String]| {
            let count = ids
                .iter()
                .filter(|id| passed.contains(id.as_str()) && !omitted.contains(id))
                .count();
            let missing: Vec<_> = ids
                .iter()
                .filter(|id| omitted.contains(id) || !latest.contains_key(id.as_str()))
                .collect();
            json!({"stages":ids,"total":ids.len(),"passed":count,"missing":missing,"complete":state=="finished" && count==ids.len()})
        };
        let request = scope(&p.requested, &[]);
        let rejected = p.project_scope.as_ref().map_or(&[][..], |s| &s.unmatched);
        let mut full = scope(&p.full_flow, rejected);
        let mut configs = BTreeMap::new();
        let mut goals = Vec::new();
        for goal in &p.goals {
            let config = goal
                .configuration
                .as_deref()
                .or_else(|| {
                    p.stages
                        .iter()
                        .find(|s| s.id == goal.stage)
                        .and_then(|s| s.configuration.as_deref())
                })
                .unwrap_or("unknown");
            if p.project_scope.is_none() {
                let cfg = configs
                    .entry(config)
                    .or_insert_with(|| json!({"goals":[],"complete":state=="finished"}));
                cfg["goals"].as_array_mut().unwrap().push(json!(goal.id));
                if !passed.contains(goal.stage.as_str()) {
                    cfg["complete"] = json!(false);
                }
            }
            let mut g = json!(goal);
            g["configuration"] = json!(config);
            g["status"] = rows
                .iter()
                .rev()
                .find(|r| r["id"] == goal.stage)
                .map(|r| r["status"].clone())
                .unwrap_or_default();
            goals.push(g);
        }
        if let Some(project) = &p.project_scope {
            let ready = state == "finished" && project.defined && project.blockers.is_empty();
            if !ready {
                full["complete"] = json!(false);
            }
            for goal in &project.goals {
                let cfg = configs
                    .entry(goal.configuration.as_str())
                    .or_insert_with(|| json!({"goals":[],"complete":ready}));
                cfg["goals"].as_array_mut().unwrap().push(json!(goal.id));
                if !goal.blockers.is_empty()
                    || rejected.contains(&goal.stage)
                    || !passed.contains(goal.stage.as_str())
                {
                    cfg["complete"] = json!(false);
                    full["complete"] = json!(false);
                }
            }
        }
        let risks: Vec<_> = rows
            .iter()
            .flat_map(|r| {
                r["risks"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .map(|risk| json!({"stage":r["id"],"risk":risk}))
            })
            .collect();
        let mut value = json!({"schema":1,"run_id":p.run_id,"directory":dir,"plan_sha256":p.plan_sha256,"job_state":state,
            "stages":rows,"passed":passed.len(),"complete":full["complete"],"risks":risks,"request":request,"full_flow":full,
            "goals":goals,"configurations":configs,"jobs":rows.iter().filter(|r|r["attempt"].is_number()).count()});
        // Pin exact bytes, including every attempt, receipt, status and
        // summary field. A crash in this window fails closed until resume.
        if let Some(project) = &p.project_scope {
            value["project_scope"] = json!(project);
        }
        let bytes = serde_json::to_vec(&value)?;
        j.pin_publication(&bytes)?;
        local::atomic(&dir, "published.json", &bytes, true)?;
        let code = if latest.values().any(|r| r["status"] == "FAIL") {
            1
        } else if request["complete"] == true {
            0
        } else {
            2
        };
        Ok(Self { value, code })
    }
}

fn launch(
    p: &Plan,
    stage: &Stage,
    dir: &Path,
    parents: &[Manifest],
    j: &mut Journal,
    signal: &AtomicBool,
    patch: Option<&Patch>,
) -> Result<()> {
    let reauthorize = || -> Result<()> {
        let raw = read(&dir.join("plan.json"))?;
        if sha(&raw) != p.plan_sha256
            || authorized(&raw, &p.run_id)?.plan_sha256 != p.plan_sha256
            || cancelled(dir, signal)?
        {
            return Err("authorization changed or cancelled".into());
        }
        Ok(())
    };
    reauthorize()?;
    let a = j.reserve(p, &stage.id)?;
    let result = (|| {
        let case = if let Some(patch) = patch {
            workspace::prepare_trial(&control_root()?, p, &a, parents, Some(patch))?
        } else {
            workspace::prepare(p, &a, parents)?
        };
        local::publish(dir, &format!("{}.case", a.token), &case)?;
        local::start_checked(&a, &case, j, |_| {
            if let Some(patch) = patch {
                change::baseline(p)?;
                recoverable(dir, p, patch)?;
            }
            reauthorize()
        })?;
        Ok(())
    })();
    if result.is_err()
        && j.entries()?
            .last()
            .is_some_and(|e| e.attempt == a && e.identity.is_none())
    {
        j.record(&a, Event::VerifiedNotStarted)?;
    }
    result
}

pub fn drive(p: &Plan, j: &mut Journal) -> Result<Summary> {
    schedule(p, j, None)
}

fn schedule(p: &Plan, j: &mut Journal, trial: Option<Patch>) -> Result<Summary> {
    let signal = local::interrupts()?;
    let dir = run_dir(&p.run_id)?;
    let mut rows = Vec::new();
    let mut passed = BTreeMap::<String, Manifest>::new();
    let entries = j.entries()?;
    for entry in &entries {
        if entry.attempt.plan_sha256 != p.plan_sha256 {
            return Err("foreign journal".into());
        }
    }
    // On recovery, never submit an earlier blocked branch ahead of a live job.
    let pending = j.pending()?;
    let mut recovering = pending.is_some();
    for stage in &p.stages {
        let mut attempts: Vec<_> = entries
            .iter()
            .filter(|e| e.attempt.stage_id == stage.id)
            .map(Some)
            .collect();
        let patch = trial.as_ref().filter(|x| x.parent.stage_id == stage.id);
        if attempts.is_empty() || patch.is_some() {
            attempts.push(None)
        }
        for old in attempts {
            let parents: Option<Vec<_>> = stage
                .needs
                .iter()
                .map(|id| passed.get(id).cloned())
                .collect();
            let mut entry = if let Some(e) = old {
                if e.event == Event::VerifiedNotStarted {
                    rows.push(blocked(stage, "not started".into()));
                    continue;
                }
                e.clone()
            } else {
                if recovering || cancelled(&dir, &signal)? || parents.is_none() {
                    rows.push(blocked(
                        stage,
                        "cancelled, recovering or prerequisite not passed".into(),
                    ));
                    continue;
                }
                let result = launch(p, stage, &dir, parents.as_ref().unwrap(), j, &signal, patch);
                if let Err(e) = result {
                    if j.pending()?.is_none() {
                        rows.push(blocked(stage, e.to_string()));
                        continue;
                    }
                }
                j.entries()?.pop().ok_or("missing attempt")?
            };
            let attempt = entry.attempt.clone();
            let a = &attempt;
            let result_name = format!("{}.result", a.token);
            let result_path = dir.join(&result_name);
            if entry.event != Event::VerifiedExit {
                recovering = false;
                let mut live = rows.clone();
                let mut row = serde_json::to_value(a)?;
                row["id"] = json!(stage.id);
                row["job_state"] = json!("running");
                live.push(row);
                Summary::publish(j, p, &live, "running")?;
                let Some((receipt, elapsed, timed_out)) = observe(p, j, &dir, &mut entry, &signal)?
                else {
                    live.last_mut().unwrap()["job_state"] = json!("uncertain");
                    return Summary::publish(j, p, &live, "uncertain");
                };
                if !result_path.try_exists()? {
                    let case: Case = parse(&read(&dir.join(format!("{}.case", a.token)))?)?;
                    let rec = adjudicate(p, &entry, &case, receipt, elapsed, timed_out)?;
                    local::publish(&dir, &result_name, &rec)?;
                }
            }
            let (case, mut rec, hashes) = decision(&dir, &entry)?;
            if entry.event != Event::VerifiedExit {
                j.record_decision(a, hashes)?;
            } else if entry.decision_hashes.is_none() && p.baseline.trial.is_some() {
                return Err("missing trial decision pin".into());
            }
            if rec.status == Status::Pass {
                if parents.is_none()
                    || case
                        .upstream()
                        .iter()
                        .any(|(id, h)| passed.get(id).map(Manifest::sha256) != Some(h))
                {
                    rec.status = Status::Incomplete;
                    rec.reasons.push("unverified upstream".into());
                } else {
                    match verify_patch(&dir, p, &case, a).and_then(|_| accepted(&case, &rec)) {
                        Ok(m) => {
                            passed.insert(stage.id.clone(), m);
                        }
                        Err(e) => {
                            rec.status = Status::Fail;
                            rec.reasons.push(format!("evidence changed: {e}"));
                        }
                    }
                }
            }
            let mut row = serde_json::to_value(&rec)?;
            row.as_object_mut().unwrap().remove("owner");
            row.as_object_mut()
                .unwrap()
                .extend(serde_json::to_value(a)?.as_object().unwrap().clone());
            row["id"] = json!(stage.id);
            row["rule_version"] = json!(p.rule_version);
            row["job_state"] = json!("finished");
            row["inputs"] = json!(case.inputs());
            row["upstream"] = json!(case.upstream());
            if let Some(patch) = &case.patch {
                row["patch"] = json!(patch);
            }
            rows.push(row);
        }
    }
    Summary::publish(
        j,
        p,
        &rows,
        if cancelled(&dir, &signal)? {
            "cancelled"
        } else {
            "finished"
        },
    )
}

fn existing(arg: &str) -> Result<(PathBuf, Plan)> {
    let run = Path::new(arg)
        .file_name()
        .and_then(|s| s.to_str())
        .ok_or("no run")?;
    let dir = run_dir(run)?;
    if arg != run && Path::new(arg) != dir {
        return Err("wrong control path".into());
    }
    private(&control_root()?, true)?;
    private(&dir, true)?;
    let raw = read(&dir.join("plan.json"))?;
    let mut p: Plan = parse(&raw)?;
    p.plan_sha256 = sha(&raw);
    if p.run_id != run || grant(run)?.plan_sha256 != p.plan_sha256 {
        return Err("wrong frozen plan".into());
    }
    Ok((dir, p))
}

pub fn cli(args: &[String]) -> Result<i32> {
    let root = control_root()?;
    let (plan, mut journal) = match args {
        [act, flag, path, key, expected]
            if act == "readiness" && flag == "--plan" && key == "--plan-sha256" =>
        {
            let gate = readiness(&root, Path::new(path), expected);
            println!("{}", json!({"gate":gate,"can_start":gate == "READY"}));
            return Ok(0);
        }
        [act, flag, path, rest @ ..] if act == "run" && flag == "--plan" => {
            // Check the same bytes that go through authorization and into the journal.
            let (raw, rest, pinned) = match rest {
                [key, expected, dir @ ..] if key == "--plan-sha256" && dir.len() <= 1 => {
                    (workspace::reviewed_plan(Path::new(path), expected)?, dir, true)
                }
                [] | [_] => (fs::read(path)?, rest, false),
                _ => return Err("invalid run arguments".into()),
            };
            let id = parse::<Plan>(&raw)?.run_id;
            let p = authorized(&raw, &id)?;
            if pinned {
                workspace::verify_sources(&p)?;
            }
            let dir = run_dir(&id)?;
            if rest.first().is_some_and(|path| Path::new(path) != dir) {
                return Err("wrong control path".into());
            }
            let journal = Journal::open(&root, &id)?;
            workspace::directory(&root.join("runs"), false)?;
            workspace::directory(&dir, true)?;
            local::atomic(&dir, "plan.json", &raw, false)?;
            (p, journal)
        }
        [act, arg, flag, file] if act == "trial" && flag == "--candidate" => {
            let (dir, p) = existing(arg)?;
            let mut j = Journal::open(&root, &p.run_id)?;
            let candidate: Candidate = parse(&fs::read(file)?)?;
            let patch = preflight(&dir, &p, &j, &candidate)?;
            let summary = schedule(&p, &mut j, Some(patch))?;
            println!("{}", summary.value);
            return Ok(summary.code);
        }
        [act, arg] if act == "export" => {
            let (dir, p) = existing(arg)?;
            let j = Journal::open(&root, &p.run_id)?;
            match export(&dir, &p, &j) {
                Ok(v) => {
                    println!("{v}");
                    return Ok(0);
                }
                Err(e) => {
                    println!("{}", json!({"schema":1,"status":"BLOCKED"}));
                    return Err(e);
                }
            }
        }
        [act, arg] => {
            let (dir, p) = existing(arg)?;
            match act.as_str() {
                "status" => {
                    let bytes = read(&dir.join("published.json"))?;
                    Journal::verify_publication(&root, &p.run_id, &bytes)?;
                    let v: Value = parse(&bytes)?;
                    if v["plan_sha256"] != p.plan_sha256 || v["run_id"] != p.run_id {
                        return Err("wrong publication".into());
                    }
                    for row in v["stages"].as_array().ok_or("missing rows")? {
                        if row["status"] != "PASS" {
                            continue;
                        }
                        let token = row["token"].as_str().ok_or("missing token")?;
                        let rec: Record = parse(&read(&dir.join(format!("{token}.result")))?)?;
                        if rec.status != Status::Pass
                            || rec.owner.token != token
                            || rec.owner.stage_id != row["id"]
                            || rec.owner.plan_sha256 != p.plan_sha256
                            || json!(rec.receipt) != row["receipt"]
                        {
                            return Err("wrong recorded decision".into());
                        }
                        let case: Case = parse(&read(&dir.join(format!("{token}.case")))?)?;
                        verify_patch(&dir, &p, &case, &rec.owner)?;
                        accepted(&case, &rec)?;
                    }
                    println!("{v}");
                    return Ok(0);
                }
                "verify" => {
                    let status = checker(&p)?.arg("verify").arg(dir).status()?;
                    return Ok(status.code().unwrap_or(1));
                }
                "cancel" => match Journal::open(&root, &p.run_id) {
                    Ok(j) => {
                        if j.pending()?.is_none()
                            && j.entries()?.iter().any(|e| {
                                e.attempt.stage_id == p.target && e.event == Event::VerifiedExit
                            })
                        {
                            return Err("run already finished".into());
                        }
                        cancel(&dir)?;
                        (p, j)
                    }
                    Err(e)
                        if e.downcast_ref::<nix::errno::Errno>()
                            == Some(&nix::errno::Errno::EAGAIN) =>
                    {
                        cancel(&dir)?;
                        println!(
                            "{}",
                            json!({"run_id":p.run_id,"job_state":"cancel_requested"})
                        );
                        return Ok(0);
                    }
                    Err(e) => return Err(e),
                },
                "resume" => {
                    let j = Journal::open(&root, &p.run_id)?;
                    (p, j)
                }
                _ => return Err("unsupported command".into()),
            }
        }
        _ => {
            return Err(
                "expected approve/run --plan FILE, trial RUN --candidate FILE or resume/status/cancel/verify/export RUN".into(),
            )
        }
    };
    let summary = drive(&plan, &mut journal)?;
    println!("{}", summary.value);
    Ok(summary.code)
}

// A reviewed wrapper emits one typed failure marker on a clean native exit.
// Missing or mixed diagnostics, stale evidence and crashes are not repairable.
fn recoverable(dir: &Path, p: &Plan, patch: &Patch) -> Result<()> {
    let a = &patch.parent;
    let rec: Record = parse(&read(&dir.join(format!("{}.result", a.token)))?)?;
    let case: Case = parse(&read(&dir.join(format!("{}.case", a.token)))?)?;
    let m = workspace::restore(&case, a)?;
    let path = workspace::attempt_dir(a)?;
    let log = read(&path.join("tool.log"))?;
    let marker = patch.marker()?;
    let design = format!(
        "// command: set_current_design {}",
        case.stage.checks.design
    );
    let lines: Vec<_> = std::str::from_utf8(&log)?.lines().collect();
    if rec.owner != *a
        || a.plan_sha256 != p.plan_sha256
        || rec.status != Status::Fail
        || rec.receipt.signal.is_some()
        || rec.receipt.native_exit != Some(0)
        || rec.reasons != ["tool or simulation failure"]
        || rec.manifest_sha256.as_deref() != Some(m.sha256())
        || read(&path.join("receipt.json"))? != serde_json::to_vec(&rec.receipt)?
        || case.inputs().get(&patch.file) != p.input_manifest.get(&patch.file)
        || sha(&log) != rec.receipt.log_sha256
        || lines != [marker.as_str(), design.as_str(), "// command: exit"]
    {
        return Err("not a recoverable template failure".into());
    }
    Ok(())
}

fn verify_patch(dir: &Path, p: &Plan, case: &Case, a: &Attempt) -> Result<()> {
    match &case.patch {
        None if a.attempt == 1 => Ok(()),
        Some(x)
            if a.attempt == 2
                && x.parent.stage_id == a.stage_id
                && case.inputs().get(&x.file) == Some(&x.patch_sha256)
                && change::rebuild(p, &x.parent, &x.candidate)? == *x =>
        {
            recoverable(dir, p, x)
        }
        _ => Err("unverified trial".into()),
    }
}

fn current_authority(dir: &Path, p: &Plan, j: &Journal) -> Result<()> {
    let raw = read(&dir.join("plan.json"))?;
    if authorized(&raw, &p.run_id)?.plan_sha256 != p.plan_sha256
        || j.pending()?.is_some()
        || dir.join("cancel.json").try_exists()?
    {
        return Err("run unavailable".into());
    }
    Ok(())
}

fn finished(dir: &Path, p: &Plan, j: &Journal) -> Result<Value> {
    current_authority(dir, p, j)?;
    let bytes = read(&dir.join("published.json"))?;
    Journal::verify_publication(&control_root()?, &p.run_id, &bytes)?;
    let v: Value = parse(&bytes)?;
    if v["job_state"] != "finished"
        || v["jobs"] != j.entries()?.len()
        || v["plan_sha256"] != p.plan_sha256
    {
        return Err("unfinished or stale publication".into());
    }
    Ok(v)
}

fn decision(dir: &Path, e: &Entry) -> Result<(Case, Record, (String, String))> {
    let token = &e.attempt.token;
    let raw_case = read(&dir.join(format!("{token}.case")))?;
    let raw_result = read(&dir.join(format!("{token}.result")))?;
    let hashes = (sha(&raw_case), sha(&raw_result));
    if e.decision_hashes
        .as_ref()
        .is_some_and(|expected| *expected != hashes)
    {
        return Err("changed attempt decision or launch snapshot".into());
    }
    let rec: Record = parse(&raw_result)?;
    if rec.owner != e.attempt {
        return Err("foreign decision".into());
    }
    Ok((parse(&raw_case)?, rec, hashes))
}

fn published_decision(dir: &Path, e: &Entry, v: &Value) -> Result<(Case, Record)> {
    let a = &e.attempt;
    if e.decision_hashes.is_none() {
        return Err("missing decision pin".into());
    }
    let (case, rec, _) = decision(dir, e)?;
    let row = v["stages"]
        .as_array()
        .and_then(|rows| rows.iter().find(|r| r["token"] == a.token))
        .ok_or("missing publication")?;
    if rec.owner != *a
        || json!(rec.status) != row["status"]
        || json!(rec.reasons) != row["reasons"]
        || json!(rec.risks) != row["risks"]
        || json!(rec.elapsed_ms) != row["elapsed_ms"]
        || json!(case.upstream()) != row["upstream"]
        || json!(rec.receipt) != row["receipt"]
        || json!(rec.evidence_ids) != row["evidence_ids"]
        || json!(case.patch) != row["patch"]
        || json!(case.inputs()) != row["inputs"]
        || json!(rec.manifest_sha256) != row["manifest_sha256"]
    {
        return Err("foreign or changed record".into());
    }
    Ok((case, rec))
}

fn preflight(dir: &Path, p: &Plan, j: &Journal, c: &Candidate) -> Result<Patch> {
    let v = finished(dir, p, j)?;
    let mut affected = BTreeSet::from([&c.stage_id]);
    let entries = j.entries()?;
    let mut patch = None;
    for stage in &p.stages {
        let row = v["stages"]
            .as_array()
            .and_then(|rows| rows.iter().find(|r| r["id"] == stage.id))
            .ok_or("missing stage")?;
        let mut matches = entries.iter().filter(|e| e.attempt.stage_id == stage.id);
        if stage.needs.iter().any(|id| affected.contains(id)) {
            affected.insert(&stage.id);
            if matches.next().is_some() || row["status"] != "BLOCKED" {
                return Err("affected stage already attempted".into());
            }
            continue;
        }
        let e = matches.next().ok_or("unresolved stage")?;
        let a = &e.attempt;
        if matches.next().is_some()
            || a.attempt != 1
            || e.cancelled
            || e.event != Event::VerifiedExit
            || row["token"] != a.token
        {
            return Err("retry exhausted or uncertain".into());
        }
        let (case, rec) = published_decision(dir, e, &v)?;
        if stage.id == c.stage_id {
            if row["status"] != "FAIL"
                || j.elapsed()?.as_secs() >= stage.limits.total_seconds.into()
            {
                return Err("no failure or budget".into());
            }
            let x = change::validate(p, a, c)?;
            recoverable(dir, p, &x)?;
            patch = Some(x);
        } else {
            if rec.status != Status::Pass {
                return Err("other unresolved failure".into());
            }
            accepted(&case, &rec)?;
        }
    }
    patch.ok_or_else(|| "no eligible attempt".into())
}

fn export(dir: &Path, p: &Plan, j: &Journal) -> Result<Value> {
    let v = finished(dir, p, j)?;
    if v["request"]["complete"] != true {
        return Err("request incomplete".into());
    }
    let mut patch = None;
    let mut affected = Vec::new();
    let mut evidence = Vec::new();
    for e in j.entries()? {
        let a = &e.attempt;
        if e.cancelled || e.event != Event::VerifiedExit {
            return Err("unverified exit".into());
        }
        let (case, rec) = published_decision(dir, &e, &v)?;
        if rec.status == Status::Pass {
            verify_patch(dir, p, &case, a)?;
            accepted(&case, &rec)?;
            if case.patch.is_some() || case.stage.needs.iter().any(|id| affected.contains(id)) {
                affected.push(a.stage_id.clone());
            }
            if let Some(x) = case.patch {
                patch = Some(x)
            }
        }
        evidence.push(json!({"owner":a,"status":rec.status,"evidence_ids":rec.evidence_ids}));
    }
    let x = patch.ok_or("no passing trial")?;
    change::baseline(p)?;
    let diff = json!({"schema":1,"status":"REVIEW","revision":p.revision,"baseline_sha256":p.baseline_sha256,
        "file":x.file,"before":x.before,"after":x.after,"patch_sha256":x.patch_sha256,"rechecked":affected,
        "request":v["request"],"full_flow":v["full_flow"],"risks":v["risks"],"evidence":evidence});
    current_authority(dir, p, j)?;
    Ok(diff)
}
