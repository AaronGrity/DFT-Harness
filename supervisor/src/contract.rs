//! Authority is external to the project. Site pins both UTF-8 documents
//! inside the plan. Grant pins every byte including the final newline.
use serde::{
    de::{DeserializeOwned, MapAccess, Visitor},
    Deserialize, Deserializer, Serialize,
};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    fmt, fs,
    marker::PhantomData,
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
};

pub type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
pub fn sha(raw: &[u8]) -> String {
    format!("{:x}", Sha256::digest(raw))
}
// Serde accepts a positional sequence for any derived record. Compare
// container shapes against named serialization, preserving legitimate tuples,
// omitted defaults and the typed decoder's duplicate-key checks.
pub fn parse<T: DeserializeOwned + Serialize>(raw: &[u8]) -> Result<T> {
    use serde_json::Value;
    fn named(wire: &Value, typed: &Value) -> bool {
        match (wire, typed) {
            (Value::Array(_), Value::Object(_)) => false,
            (Value::Array(a), Value::Array(b)) => a.iter().zip(b).all(|(x, y)| named(x, y)),
            (Value::Object(a), Value::Object(b)) => {
                a.iter().all(|(k, x)| b.get(k).is_none_or(|y| named(x, y)))
            }
            _ => true,
        }
    }
    let typed: T = serde_json::from_slice(raw)?;
    if !named(
        &serde_json::from_slice(raw)?,
        &serde_json::to_value(&typed)?,
    ) {
        return Err("expected named JSON record".into());
    }
    Ok(typed)
}

// Serde rejects duplicate struct fields, but a plain map silently overwrites.
fn unique<'de, D, K, V>(d: D) -> std::result::Result<BTreeMap<K, V>, D::Error>
where
    D: Deserializer<'de>,
    K: Deserialize<'de> + Ord,
    V: Deserialize<'de>,
{
    struct Map<K, V>(PhantomData<(K, V)>);
    impl<'de, K: Deserialize<'de> + Ord, V: Deserialize<'de>> Visitor<'de> for Map<K, V> {
        type Value = BTreeMap<K, V>;
        fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
            f.write_str("unique keys")
        }
        fn visit_map<A: MapAccess<'de>>(
            self,
            mut a: A,
        ) -> std::result::Result<Self::Value, A::Error> {
            let mut out = BTreeMap::new();
            while let Some((k, v)) = a.next_entry()? {
                if out.insert(k, v).is_some() {
                    return Err(serde::de::Error::custom("duplicate key"));
                }
            }
            Ok(out)
        }
    }
    d.deserialize_map(Map(PhantomData))
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq, PartialOrd, Ord, Copy)]
#[serde(rename_all = "lowercase")]
pub enum Tool {
    Tessent,
    Dofile,
    Dc,
    Questa,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Executable {
    pub path: PathBuf,
    pub sha256: String,
}
impl Executable {
    pub fn verify(&self) -> Result<()> {
        let file = fs::File::open(&self.path)?;
        let m = file.metadata()?;
        if !self.path.is_absolute()
            || self.path.canonicalize()? != self.path
            || !m.is_file()
            || m.mode() & 0o111 == 0
            || m.mode() & 0o022 != 0
        {
            return Err("unsafe executable".into());
        }
        let mut hash = Sha256::new();
        std::io::copy(&mut &file, &mut hash)?;
        if format!("{:x}", hash.finalize()) != self.sha256 {
            return Err("executable drift".into());
        }
        Ok(())
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Limits {
    pub queue_seconds: u32,
    pub run_seconds: u32,
    pub total_seconds: u32,
    pub concurrency: u32,
    pub max_attempts: u32,
    pub candidate_retries: u32,
    pub license_features: Vec<String>,
}
impl Limits {
    fn within(&self, max: &Self) -> bool {
        self.queue_seconds <= max.queue_seconds
            && self.run_seconds > 0
            && self.run_seconds <= max.run_seconds
            && self.total_seconds > 0
            && self.total_seconds <= max.total_seconds
            && self.concurrency == 1
            && self.concurrency <= max.concurrency
            && self.max_attempts <= max.max_attempts
            && self.candidate_retries <= 1
            && self.candidate_retries <= max.candidate_retries
            && self.max_attempts > self.candidate_retries
            && self
                .license_features
                .iter()
                .all(|v| valid_id(v) && max.license_features.contains(v))
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Change {
    InputPath,
    ModeMapping,
    ChainCount,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Site {
    pub schema: u8,
    pub host: String,
    pub compute: bool,
    pub isolated_account: bool,
    pub private_storage: bool,
    pub principal: String,
    pub limits: Limits,
    pub allowed_changes: Vec<Change>,
    #[serde(deserialize_with = "unique")]
    pub tools: BTreeMap<Tool, Executable>,
    pub baseline_sha256: String,
    pub policy_sha256: String,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Grant {
    pub principal: String,
    pub run_id: String,
    pub plan_sha256: String,
    pub baseline_sha256: String,
    pub policy_sha256: String,
    pub allowed_changes: Vec<Change>,
    pub limits: Limits,
    pub expires_at: u64,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Policy {
    pub schema: u8,
    pub project_id: String,
    pub host: String,
    pub stages: Vec<String>,
    pub limits: Limits,
    pub allowed_changes: Vec<Change>,
    #[serde(deserialize_with = "unique")]
    pub tools: BTreeMap<Tool, Executable>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Baseline {
    pub schema: u8,
    pub revision: String,
    pub root: PathBuf,
    pub checker_sha256: String,
    #[serde(deserialize_with = "unique")]
    pub scripts: BTreeMap<String, String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tsdb_roots: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub trial: Option<crate::change::Template>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Goal {
    pub id: String,
    pub stage: String,
    pub kind: Option<String>,
    pub instance: Option<String>,
    pub definition: Option<String>,
    pub path: Option<String>,
    pub link: Option<String>,
    pub group: Option<String>,
    pub scan_mode: Option<String>,
    pub atpg_mode: Option<String>,
    pub fault_model: Option<String>,
    pub configuration: Option<String>,
    pub capabilities: Option<Vec<String>>,
    pub access: Option<Access>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Access {
    pub schema: u8,
    pub reachable: bool,
    pub missing: Vec<String>,
    pub visible: Vec<String>,
    pub paths: Vec<Route>,
}
#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Route {
    pub forward: Vec<String>,
    pub r#return: Vec<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(untagged)]
pub enum Sims {
    Count(u32),
    Reported(String),
}
impl Default for Sims {
    fn default() -> Self {
        Self::Count(0)
    }
}

#[derive(Clone, Debug, Default, Deserialize, Serialize)]
#[serde(default, deny_unknown_fields)]
pub struct Checks {
    pub design: String,
    pub mode: String,
    pub scan_mode: String,
    pub atpg_mode: String,
    pub fault_model: String,
    pub tessent: String,
    pub tests: Vec<String>,
    pub fail_on_rules: Vec<String>,
    pub sims: Sims,
    pub outputs: Vec<String>,
    pub transcripts: Vec<String>,
    #[serde(skip_serializing_if = "String::is_empty")]
    pub chain_transcript: String,
    pub benches: Vec<String>,
    pub vector_format: String,
    pub coverage: bool,
    pub require_drc: bool,
    pub sampled: bool,
    pub fault_injection: bool,
    #[serde(skip_serializing_if = "String::is_empty")]
    pub denominator: String,
    #[serde(deserialize_with = "unique")]
    pub min_coverage: BTreeMap<String, f64>,
    #[serde(deserialize_with = "unique")]
    pub scan_chains: BTreeMap<String, u32>,
    #[serde(deserialize_with = "unique")]
    pub faults: BTreeMap<String, u64>,
    #[serde(deserialize_with = "unique")]
    pub scope: BTreeMap<String, String>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Stage {
    pub id: String,
    pub needs: Vec<String>,
    pub tool: Tool,
    pub script: String,
    pub script_sha256: String,
    pub args: Vec<String>,
    pub reads: Vec<String>,
    pub writes: Vec<String>,
    pub location: String,
    pub limits: Limits,
    pub checks: Checks,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub task: Option<String>,
    #[serde(
        default,
        deserialize_with = "unique",
        skip_serializing_if = "BTreeMap::is_empty"
    )]
    pub context: BTreeMap<String, String>,
    pub stage_sha256: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub configuration: Option<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ScopeGoal {
    pub id: String,
    pub stage: String,
    pub configuration: String,
    pub owner: String,
    pub blockers: Vec<String>,
}

/// Immutable reporting context. Never use this to select work or grant authority.
#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ProjectScope {
    pub schema: u8,
    pub sha256: String,
    pub defined: bool,
    pub goals: Vec<ScopeGoal>,
    pub blockers: Vec<String>,
    pub excluded: BTreeMap<String, String>,
    pub unmatched: Vec<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Plan {
    pub schema: u8,
    pub run_id: String,
    pub project_id: String,
    pub target: String,
    pub stages: Vec<Stage>,
    pub goals: Vec<Goal>,
    pub requested: Vec<String>,
    pub full_flow: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub project_scope: Option<ProjectScope>,
    pub inventory: Vec<String>,
    pub baseline: Baseline,
    pub policy: Policy,
    pub baseline_sha256: String,
    pub policy_sha256: String,
    pub checker_sha256: String,
    pub revision: String,
    pub rule_version: u8,
    pub synthetic: bool,
    #[serde(deserialize_with = "unique")]
    pub input_manifest: BTreeMap<String, String>,
    /// Optional immutable context for the offline DFT debug workflow.
    /// It carries no execution authority and is never consulted by the scheduler.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub debug_case_sha256: Option<String>,
    #[serde(skip)]
    pub plan_sha256: String,
}

impl Plan {
    // Database membership is an operator declaration in the pinned baseline.
    // A database is supplied either by the source snapshot or by one stage.
    pub fn validate_databases(&self) -> Result<()> {
        let mut seen = Vec::<&Path>::new();
        for root in &self.baseline.tsdb_roots {
            let db = Path::new(root);
            if !relative(root)
                || seen
                    .iter()
                    .any(|other| db.starts_with(other) || other.starts_with(db))
            {
                return Err("invalid or overlapping TSDB roots".into());
            }
            seen.push(db);
            let mut producer = None;
            for (owner, name) in self.input_manifest.keys().map(|n| (None, n)).chain(
                self.stages
                    .iter()
                    .flat_map(|stage| stage.writes.iter().map(move |n| (Some(&stage.id), n))),
            ) {
                let path = Path::new(name);
                if db.starts_with(path)
                    || (path.starts_with(db)
                        && producer.replace(owner).is_some_and(|old| old != owner))
                {
                    return Err("TSDB file conflict or mixed producers".into());
                }
            }
            if self.stages.iter().any(|s| {
                let script = Path::new(&s.script);
                db.starts_with(script) || script.starts_with(db)
            }) {
                return Err("script overlaps TSDB".into());
            }
        }
        Ok(())
    }
}

pub fn valid_id(id: &str) -> bool {
    id.len() <= 96
        && id.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
        && id
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
}
pub fn relative(name: &str) -> bool {
    name.split('/').all(|part| {
        !matches!(part, "" | "." | "..")
            && !part.contains(['\\', '\0'])
            && !part.chars().any(char::is_control)
    })
}
fn digest(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}
fn distinct(items: &[String]) -> bool {
    items.iter().collect::<BTreeSet<_>>().len() == items.len()
}

impl Stage {
    fn valid_checks(&self) -> bool {
        let c = &self.checks;
        let gate = match self.tool {
            Tool::Tessent | Tool::Dofile => !c.design.is_empty(),
            Tool::Dc => !c.outputs.is_empty(),
            Tool::Questa => {
                matches!(c.sims,Sims::Count(n) if n>0 && n as usize==c.transcripts.len())
            }
        };
        let simulation = self.task.as_deref() != Some("simulation")
            || match self.tool {
                Tool::Tessent | Tool::Dofile => !matches!(c.sims, Sims::Count(0)),
                Tool::Dc => false,
                Tool::Questa => gate,
            };
        gate && simulation
            && self.context.keys().all(|k| {
                matches!(
                    k.as_str(),
                    "design"
                        | "definition"
                        | "instance"
                        | "path"
                        | "mode"
                        | "scan_mode"
                        | "atpg_mode"
                        | "fault_model"
                )
            })
            && !matches!(&c.sims,Sims::Reported(v) if v!="reported")
            && distinct(&c.transcripts)
            && (c.chain_transcript.is_empty()
                || (matches!(self.tool, Tool::Questa)
                    && c.transcripts.contains(&c.chain_transcript)))
            && c.transcripts
                .iter()
                .chain(&c.outputs)
                .chain(&c.benches)
                .all(|n| self.writes.contains(n))
            && (if c.benches.is_empty() {
                c.vector_format.is_empty()
            } else {
                matches!(c.vector_format.as_str(), "single" | "cfg")
            })
            && matches!(c.denominator.as_str(), "" | "total" | "relevant")
            && c.scan_chains.values().all(|&v| v > 0)
            && c.scope.keys().all(|k| {
                matches!(
                    k.as_str(),
                    "design" | "mode" | "scan_mode" | "atpg_mode" | "fault_model"
                )
            })
            && c.min_coverage.iter().all(|(k, v)| {
                matches!(
                    k.as_str(),
                    "test_coverage.total"
                        | "test_coverage.relevant"
                        | "fault_coverage.total"
                        | "fault_coverage.relevant"
                ) && (0.0..=100.0).contains(v)
            })
    }
}

pub fn proposal(bytes: &[u8], site: &Site, expires_at: u64) -> Result<Grant> {
    let p: Plan = parse(bytes)?;
    Ok(Grant {
        principal: site.principal.clone(),
        run_id: p.run_id,
        plan_sha256: sha(bytes),
        policy_sha256: p.policy_sha256,
        baseline_sha256: p.baseline_sha256,
        allowed_changes: p.policy.allowed_changes,
        limits: p.policy.limits,
        expires_at,
    })
}

pub fn authorize(bytes: &[u8], grant: &Grant, site: &Site, now: u64) -> Result<Plan> {
    #[derive(Deserialize)]
    struct Documents<'a> {
        #[serde(borrow)]
        baseline: &'a serde_json::value::RawValue,
        #[serde(borrow)]
        policy: &'a serde_json::value::RawValue,
    }
    let mut p: Plan = parse(bytes)?;
    let docs: Documents = serde_json::from_slice(bytes)?;
    p.plan_sha256 = sha(bytes);
    let b = &p.baseline;
    let policy = &p.policy;
    if site.schema != 1
        || !site.compute
        || !site.private_storage
        || !site.isolated_account
        || !valid_id(&site.host)
        || site.host != policy.host
        || site
            .principal
            .strip_prefix("uid:")
            .is_none_or(|s| s.parse::<u32>().is_err())
        || site.principal != grant.principal
        || grant.expires_at <= now
        || grant.run_id != p.run_id
        || grant.plan_sha256 != p.plan_sha256
        || grant.policy_sha256 != site.policy_sha256
        || grant.baseline_sha256 != site.baseline_sha256
        || p.policy_sha256 != site.policy_sha256
        || p.baseline_sha256 != site.baseline_sha256
        || sha(docs.policy.get().as_bytes()) != p.policy_sha256
        || sha(docs.baseline.get().as_bytes()) != p.baseline_sha256
    {
        return Err("untrusted site, expired or mismatched grant".into());
    }
    if p.schema != 1
        || p.rule_version != 1
        || b.schema != 1
        || policy.schema != 1
        || p.synthetic
        || !b.root.is_absolute()
        || !valid_id(&p.run_id)
        || !valid_id(&p.project_id)
        || p.project_id != policy.project_id
        || b.revision.is_empty()
        || p.revision != b.revision
        || p.checker_sha256 != b.checker_sha256
        || !digest(&p.checker_sha256)
        || !p.inventory.is_empty()
        || !distinct(&p.full_flow)
        || !p.full_flow.iter().all(|s| valid_id(s))
        || p.project_scope.as_ref().is_some_and(|scope| {
            let mut ids = BTreeSet::new();
            scope.schema != 1
                || !digest(&scope.sha256)
                || scope.defined == scope.goals.is_empty()
                || !distinct(&scope.unmatched)
                || scope.unmatched.iter().any(|s| !p.full_flow.contains(s))
                || scope.goals.iter().any(|g| {
                    g.id.is_empty()
                        || !ids.insert(&g.id)
                        || g.configuration.is_empty()
                        || !p.full_flow.contains(&g.stage)
                })
        })
        || p.requested != [p.target.as_str()]
        || p.goals.is_empty()
        || p.goals.iter().any(|g| {
            g.stage != p.target
                || (matches!(g.kind.as_deref(), Some("logic" | "interconnect"))
                    && !p
                        .stages
                        .iter()
                        .any(|s| s.id == g.stage && s.task.as_deref() == Some("simulation")))
                || g.access.as_ref().is_some_and(|a| {
                    a.schema != 1
                        || !a.reachable
                        || !a.missing.is_empty()
                        || a.paths.is_empty()
                        || a.paths
                            .iter()
                            .any(|r| r.forward.is_empty() || r.r#return.is_empty())
                })
        })
        || !policy.limits.within(&site.limits)
        || grant.limits != policy.limits
        || grant.allowed_changes != policy.allowed_changes
        || !grant
            .allowed_changes
            .iter()
            .all(|v| site.allowed_changes.contains(v))
    {
        return Err("invalid scope or limits".into());
    }
    p.validate_databases()?;
    // Scripts and inputs are immutable. Each output has exactly one producer
    // across the whole closure, even if its consumers use different branches.
    let mut names: BTreeSet<&Path> = p
        .stages
        .iter()
        .map(|s| &s.script)
        .chain(p.input_manifest.keys())
        .map(Path::new)
        .collect();
    for output in p.stages.iter().flat_map(|s| &s.writes) {
        if !names.insert(Path::new(output)) {
            return Err("duplicate or protected output".into());
        }
    }
    // Path ordering compares components, so descendants follow their parent.
    if names
        .iter()
        .zip(names.iter().skip(1))
        .any(|(a, b)| b.starts_with(a))
    {
        return Err("file cannot also be a directory".into());
    }
    let mut required = BTreeSet::from([&p.target]);
    let mut inputs = BTreeSet::new();
    for s in p.stages.iter().rev() {
        if !required.remove(&s.id)
            || !p.full_flow.contains(&s.id)
            || !policy.stages.contains(&s.id)
            || !distinct(&s.needs)
            || !s.args.is_empty()
            || !relative(&s.script)
            || !s.script.split('/').next_back().is_some_and(valid_id)
            || s.script.starts_with('-')
            || !digest(&s.stage_sha256)
            || !digest(&s.script_sha256)
            || b.scripts.get(&s.script) != Some(&s.script_sha256)
            || !s.limits.within(&grant.limits)
            || s.limits.license_features != grant.limits.license_features
            || s.location != site.host
            || !distinct(&s.reads)
            || !s.valid_checks()
            || !s.reads.iter().chain(&s.writes).all(|n| relative(n))
            || s.writes.iter().any(|n| s.reads.contains(n))
        {
            return Err("unsafe or unapproved stage".into());
        }
        required.extend(&s.needs);
        inputs.extend(s.reads.iter());
        let exe = site
            .tools
            .get(&s.tool)
            .ok_or_else(|| format!("unapproved tool {:?}: check site tool registration", s.tool))?;
        if policy.tools.get(&s.tool) != Some(exe) {
            return Err(format!("wrong tool {:?}: check project and site policies", s.tool).into());
        }
        exe.verify().map_err(|err| {
            format!(
                "{:?}: {err}. Check the approved executable path, permissions and SHA-256",
                s.tool
            )
        })?;
    }
    if !required.is_empty()
        || p.stages
            .iter()
            .map(|s| &s.id)
            .collect::<BTreeSet<_>>()
            .len()
            != p.stages.len()
        || !p
            .input_manifest
            .iter()
            .all(|(k, v)| inputs.contains(k) && digest(v))
    {
        return Err("incomplete closure or invalid inputs".into());
    }
    // Every read must have a declared source or an ancestor producer.
    let mut delivered = BTreeMap::<&str, BTreeSet<&str>>::new();
    for stage in &p.stages {
        let mut files = BTreeSet::new();
        for dep in &stage.needs {
            files.extend(
                delivered
                    .get(dep.as_str())
                    .ok_or("missing dependency")?
                    .iter()
                    .copied(),
            );
        }
        for name in &stage.reads {
            if name != &stage.script
                && !p.input_manifest.contains_key(name)
                && !files.contains(name.as_str())
            {
                return Err("unbound stage input".into());
            }
        }
        files.extend(stage.writes.iter().map(String::as_str));
        delivered.insert(&stage.id, files);
    }
    Ok(p)
}

#[cfg(test)]
#[path = "tests/contract.rs"]
mod tests;
