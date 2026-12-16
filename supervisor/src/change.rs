//! The reviewed script consumes a closed JSON record. Never edit source,
//! substitute script text, change checks or infer equivalence from filenames.
use crate::{
    contract::{relative, sha, valid_id, Change, Plan, Result},
    journal::Attempt,
    workspace,
};
use serde::{Deserialize, Serialize};
use std::path::Path;

// Alphabetical order matches freeze.compact (ASCII identifiers only).
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Config {
    chain_count: u32,
    input_path: String,
    mode_mapping: String,
    schema: u8,
    target: String,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Template {
    template: String,
    stage: String,
    file: String,
    original: Config,
    input_paths: Vec<String>,
    modes: Vec<String>,
    chain_range: Vec<u32>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(untagged)]
enum Value {
    Name(String),
    Count(u32),
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Candidate {
    schema: u8,
    run_id: String,
    pub stage_id: String,
    template: String,
    field: Change,
    value: Value,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Patch {
    pub parent: Attempt,
    pub candidate: Candidate,
    pub file: String,
    pub before: Config,
    pub after: Config,
    pub patch_sha256: String,
}

impl Patch {
    pub fn marker(&self) -> Result<String> {
        let field = serde_json::to_value(&self.candidate.field)?;
        Ok(format!(
            "Error: DFT_TEMPLATE {}",
            field.as_str().ok_or("field")?
        ))
    }
}

pub fn baseline(p: &Plan) -> Result<()> {
    for (name, hash) in p
        .input_manifest
        .iter()
        .chain(p.stages.iter().map(|s| (&s.script, &s.script_sha256)))
    {
        if workspace::digest(&p.baseline.root.join(name), 0)? != *hash {
            return Err("baseline drift".into());
        }
    }
    Ok(())
}

pub fn validate(p: &Plan, a: &Attempt, c: &Candidate) -> Result<Patch> {
    let patch = rebuild(p, a, c)?;
    baseline(p)?;
    Ok(patch)
}

pub fn rebuild(p: &Plan, a: &Attempt, c: &Candidate) -> Result<Patch> {
    let t = p.baseline.trial.as_ref().ok_or("no authorized template")?;
    let s = p
        .stages
        .iter()
        .find(|s| s.id == t.stage)
        .ok_or("unknown trial stage")?;
    let b = &t.original;
    let safe = |name: &str| relative(name) && name.split('/').all(valid_id);
    let input = |name: &String| {
        safe(name)
            && s.reads.contains(name)
            && p.input_manifest.contains_key(name)
            && !p.baseline.scripts.contains_key(name)
            && !p
                .baseline
                .tsdb_roots
                .iter()
                .any(|db| Path::new(name).starts_with(db))
    };
    if c.schema != 1
        || a.attempt != 1
        || a.run_id != p.run_id
        || c.run_id != a.run_id
        || a.plan_sha256 != p.plan_sha256
        || c.stage_id != s.id
        || a.stage_id != s.id
        || c.template != t.template
        || !valid_id(&t.template)
        || s.limits.candidate_retries != 1
        || s.limits.max_attempts < 2
        || !p.policy.allowed_changes.contains(&c.field)
        || !input(&t.file)
        || !t.file.ends_with(".json")
        || p.stages
            .iter()
            .any(|other| other.id != s.id && other.reads.contains(&t.file))
        || b.schema != 1
        || !valid_id(&b.target)
        || s.checks.design != b.target
        || !valid_id(&b.mode_mapping)
        || b.chain_count == 0
        || !input(&b.input_path)
        || b.input_path == t.file
        || p.input_manifest[&t.file] != sha(&serde_json::to_vec(b)?)
    {
        return Err("unauthorized template or scope".into());
    }
    let mut after = b.clone();
    match (&c.field, &c.value) {
        (Change::InputPath, Value::Name(n))
            if input(n) && *n != t.file && t.input_paths.contains(n) =>
        {
            after.input_path = n.clone()
        }
        (Change::ModeMapping, Value::Name(n)) if valid_id(n) && t.modes.contains(n) => {
            after.mode_mapping = n.clone()
        }
        (Change::ChainCount, Value::Count(n)) => {
            let [lo, hi] = t.chain_range.as_slice() else {
                return Err("no approved chain range".into());
            };
            if *lo == 0 || *hi > i32::MAX as u32 || !(lo..=hi).contains(&n) {
                return Err("unapproved chain count".into());
            }
            after.chain_count = *n
        }
        _ => return Err("unapproved field or value".into()),
    }
    if &after == b {
        return Err("no progress".into());
    }
    Ok(Patch {
        parent: a.clone(),
        candidate: c.clone(),
        file: t.file.clone(),
        before: b.clone(),
        patch_sha256: sha(&serde_json::to_vec(&after)?),
        after,
    })
}
