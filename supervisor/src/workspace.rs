//! Private, single-writer run directory. Call only with an authorized Plan,
//! a journal reservation, and the site's isolation attestation. Copying is
//! not containment. Arbitrary scripts must never share the operator account.
use crate::{
    contract::{relative, sha, valid_id, Executable, Plan, Result, Stage},
    journal::Attempt,
    private, site_at,
};
use nix::fcntl::{openat2, OFlag, OpenHow, ResolveFlag};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File, OpenOptions},
    io::{self, Read},
    os::{
        fd::FromRawFd,
        unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt},
    },
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};

type Hashes = BTreeMap<String, String>;

pub(crate) fn directory(path: &Path, exclusive: bool) -> Result<()> {
    match fs::DirBuilder::new().mode(0o700).create(path) {
        Ok(()) => File::open(path.parent().ok_or("invalid path")?)?.sync_all()?,
        Err(e) if !exclusive && e.kind() == io::ErrorKind::AlreadyExists => {}
        Err(e) => return Err(e.into()),
    }
    private(path, true)
}

fn location(control: &Path, a: &Attempt) -> Result<PathBuf> {
    if !valid_id(&a.run_id) || !valid_id(&a.stage_id) || !valid_id(&a.token) || a.attempt == 0 {
        return Err("invalid attempt path".into());
    }
    Ok(control
        .join("runs")
        .join(&a.run_id)
        .join("attempts")
        .join(&a.stage_id)
        .join(format!("{}-{}", a.attempt, a.token)))
}
pub fn attempt_dir(a: &Attempt) -> Result<PathBuf> {
    location(&crate::control_root()?, a)
}

// Resolve every component atomically. Refuse aliases, devices, pipes and
// hard links. No fallback on hosts without Linux openat2 support.
fn pinned(path: &Path) -> Result<File> {
    let how = OpenHow::new()
        .flags(OFlag::O_RDONLY | OFlag::O_CLOEXEC | OFlag::O_NONBLOCK | OFlag::O_NOCTTY)
        .resolve(ResolveFlag::RESOLVE_NO_SYMLINKS);
    let fd = openat2(nix::libc::AT_FDCWD, path, how)?;
    // SAFETY: openat2 returned a fresh owned descriptor on success.
    let f = unsafe { File::from_raw_fd(fd) };
    let m = f.metadata()?;
    if !m.is_file() || m.nlink() != 1 {
        return Err("unsafe file".into());
    }
    Ok(f)
}

/// Read the same bounded, non-aliased bytes for preflight and pinned dispatch.
pub(crate) fn reviewed_plan(path: &Path, expected: &str) -> Result<Vec<u8>> {
    const LIMIT: u64 = 64 * 1024 * 1024;
    let mut raw = Vec::new();
    pinned(path)?.take(LIMIT + 1).read_to_end(&mut raw)?;
    if raw.len() as u64 > LIMIT || sha(&raw) != expected {
        return Err("frozen plan differs from requested digest".into());
    }
    Ok(raw)
}

fn fingerprint(m: &fs::Metadata) -> (u64, u64, u64, i64, i64) {
    (m.dev(), m.ino(), m.size(), m.ctime(), m.ctime_nsec())
}

pub(crate) fn digest(path: &Path, start: u64) -> Result<String> {
    let mut f = pinned(path)?;
    let before = f.metadata()?;
    if before.len() == 0 || before.modified()?.duration_since(UNIX_EPOCH)?.as_nanos() < start.into()
    {
        return Err("empty or stale file".into());
    }
    let mut h = Sha256::new();
    io::copy(&mut f, &mut h)?;
    if fingerprint(&before) != fingerprint(&pinned(path)?.metadata()?) {
        return Err("file changed during hashing".into());
    }
    Ok(format!("{:x}", h.finalize()))
}

fn create(path: &Path) -> Result<File> {
    Ok(OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(path)?)
}

fn copy(src: &Path, dst: &Path, expected: &str) -> Result<()> {
    let mut f = pinned(src)?;
    let before = f.metadata()?;
    fs::create_dir_all(dst.parent().ok_or("invalid destination")?)?;
    let mut out = create(dst)?;
    io::copy(&mut f, &mut out)?;
    out.sync_all()?;
    if fingerprint(&before) != fingerprint(&pinned(src)?.metadata()?) || digest(dst, 0)? != expected
    {
        return Err("copy differs from approved input".into());
    }
    Ok(())
}

#[derive(Clone, Serialize, Deserialize)]
struct Wire {
    schema: u8,
    #[serde(flatten)]
    owner: Attempt,
    started_ns: u64,
    files: Hashes,
    inputs: Hashes,
    upstream: Hashes,
}

// Only the supervisor can construct these. Never deserialize approval,
// status or manifest bytes from an attempt directory.
#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Snapshot {
    dir: PathBuf,
    wire: Wire,
    tsdb_roots: Vec<String>,
    hash: String,
    exit_hashes: Option<(String, String)>,
}

impl Snapshot {
    fn verify(&self) -> Result<()> {
        private(&self.dir, true)?;
        let path = self.dir.join("manifest.json");
        private(&path, false)?;
        if digest(&path, 0)? != self.hash {
            return Err("changed parent manifest".into());
        }
        if let Some((receipt, log)) = &self.exit_hashes {
            if digest(&self.dir.join("receipt.json"), 0)? != *receipt
                || digest(&self.dir.join("tool.log"), 0)? != *log
            {
                return Err("changed receipt or log".into());
            }
        }
        let root = self.dir.join("case");
        private(&root, true)?;
        verify_files(&root, &self.wire.inputs, 0)?;
        verify_files(&root, &self.wire.files, self.wire.started_ns)?;
        check_trees(
            &root,
            &self.tsdb_roots,
            self.wire.inputs.keys().chain(self.wire.files.keys()),
        )
    }
}

#[derive(Clone)]
pub struct Manifest {
    snapshot: Snapshot,
    ancestors: BTreeMap<String, Snapshot>,
    passed: bool,
}

impl Manifest {
    // Rechecked along with every transitive artifact before downstream launch.
    pub fn pin_exit(&mut self, receipt_sha256: String, log_sha256: String) {
        self.snapshot.exit_hashes = Some((receipt_sha256, log_sha256));
    }
    pub fn files(&self) -> &Hashes {
        &self.snapshot.wire.files
    }
    pub fn sha256(&self) -> &str {
        &self.snapshot.hash
    }
    pub fn inputs(&self) -> &Hashes {
        &self.snapshot.wire.inputs
    }
    pub fn upstream(&self) -> &Hashes {
        &self.snapshot.wire.upstream
    }
    /// Caller verifies journal exit, receipt, checker and verdict ownership.
    pub fn accept(&mut self, a: &Attempt, status: &str) -> Result<()> {
        if a != &self.snapshot.wire.owner || status != "PASS" {
            return Err("unaccepted parent".into());
        }
        self.snapshot.verify()?;
        self.passed = true;
        Ok(())
    }
}

/// Only for authorized plans. Recheck the staged inputs before reservation.
/// Dispatch still verifies each immutable copy and the outputs of its parents.
pub(crate) fn verify_sources(p: &Plan) -> Result<()> {
    let root = &p.baseline.root;
    if !root.is_absolute() || root.canonicalize()?.as_os_str() != root.as_os_str() {
        return Err("invalid source root".into());
    }
    for s in &p.stages {
        if digest(&root.join(&s.script), 0)? != s.script_sha256 {
            return Err("staged script changed".into());
        }
    }
    verify_files(root, &p.input_manifest, 0)
}

fn verify_files(root: &Path, files: &Hashes, start: u64) -> Result<()> {
    for (name, expected) in files {
        if digest(&root.join(name), start)? != *expected {
            return Err(format!("changed file {name:?}").into());
        }
    }
    Ok(())
}

// A TSDB is a complete, single-producer file inventory. No implicit
// overlay from the project, a sibling branch or the consuming stage.
fn database<'a>(roots: &'a [String], name: &str) -> Option<&'a str> {
    roots
        .iter()
        .find(|root| Path::new(name).starts_with(root))
        .map(String::as_str)
}
fn check_trees<'a>(
    root: &Path,
    roots: &[String],
    names: impl Iterator<Item = &'a String>,
) -> Result<()> {
    let mut expected = BTreeSet::new();
    let mut trees = BTreeSet::new();
    for name in names {
        if let Some(db) = database(roots, name) {
            if name != db {
                trees.insert(root.join(db));
                expected.insert(root.join(name));
            }
        }
    }
    exact_inventory(trees.into_iter().collect(), expected)
}

fn exact_inventory(mut pending: Vec<PathBuf>, mut expected: BTreeSet<PathBuf>) -> Result<()> {
    while let Some(dir) = pending.pop() {
        if !dir.symlink_metadata()?.is_dir() || dir.canonicalize()? != dir {
            return Err("unsafe inventory directory".into());
        }
        for entry in fs::read_dir(dir)? {
            let entry = entry?;
            if entry.file_type()?.is_dir() {
                pending.push(entry.path())
            } else if !entry.file_type()?.is_file() || !expected.remove(&entry.path()) {
                return Err("undeclared file or link".into());
            }
        }
    }
    if !expected.is_empty() {
        return Err("missing file".into());
    }
    Ok(())
}

// Only restore this pre-launch snapshot from private controller storage.
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Case {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub patch: Option<crate::change::Patch>,
    pub root: PathBuf,
    pub stage: Stage,
    pub executable: Executable,
    pub started_ns: u64,
    control: PathBuf,
    owner: Attempt,
    baseline_sha256: String,
    policy_sha256: String,
    sources: BTreeMap<String, PathBuf>,
    tsdb_roots: Vec<String>,
    inputs: Hashes,
    upstream: Hashes,
    ancestors: BTreeMap<String, Snapshot>,
}

impl Case {
    // Preserve provenance for the checker even when missing or unsafe
    // outputs prevent sealing. A native failure retains precedence.
    pub fn inputs(&self) -> &Hashes {
        &self.inputs
    }
    pub fn upstream(&self) -> &Hashes {
        &self.upstream
    }

    fn verify(&self, a: &Attempt) -> Result<()> {
        if a != &self.owner || self.root != location(&self.control, a)?.join("case") {
            return Err("wrong case owner".into());
        }
        private(&self.root, true)?;
        for parent in self.ancestors.values() {
            parent.verify()?
        }
        verify_files(&self.root, &self.inputs, 0)?;
        Ok(())
    }
    pub fn recheck(&self, a: &Attempt) -> Result<()> {
        self.verify(a)?;
        let site = site_at(&self.control)?;
        if site.schema != 1
            || site.host != self.stage.location
            || site.baseline_sha256 != self.baseline_sha256
            || site.policy_sha256 != self.policy_sha256
            || site.tools.get(&self.stage.tool) != Some(&self.executable)
        {
            return Err("site drift".into());
        }
        for (name, path) in &self.sources {
            let expected = match &self.patch {
                Some(patch) if name == &patch.file => sha(&serde_json::to_vec(&patch.before)?),
                _ => self.inputs[name].clone(),
            };
            if digest(path, 0)? != expected {
                return Err("input drift".into());
            }
        }
        exact_inventory(
            vec![self.root.clone()],
            self.inputs.keys().map(|n| self.root.join(n)).collect(),
        )?;
        self.executable.verify()
    }
}

pub fn prepare(p: &Plan, a: &Attempt, parents: &[Manifest]) -> Result<Case> {
    prepare_at(&crate::control_root()?, p, a, parents)
}

pub(crate) fn prepare_at(
    control: &Path,
    p: &Plan,
    a: &Attempt,
    parents: &[Manifest],
) -> Result<Case> {
    prepare_trial(control, p, a, parents, None)
}

pub(crate) fn prepare_trial(
    control: &Path,
    p: &Plan,
    a: &Attempt,
    parents: &[Manifest],
    patch: Option<&crate::change::Patch>,
) -> Result<Case> {
    let site = site_at(control)?;
    p.validate_databases()?;
    let roots = &p.baseline.tsdb_roots;
    let src = &p.baseline.root;
    let stage = p
        .stages
        .iter()
        .find(|s| s.id == a.stage_id)
        .ok_or("unknown stage")?;
    let executable = p.policy.tools.get(&stage.tool).ok_or("tool missing")?;
    if a.run_id != p.run_id
        || a.plan_sha256 != p.plan_sha256
        || p.plan_sha256.is_empty()
        || p.synthetic
        || !src.is_absolute()
        || src.canonicalize()?.as_os_str() != src.as_os_str()
        || src.starts_with(control)
        || control.starts_with(src)
        || site.schema != 1
        || site.policy_sha256 != p.policy_sha256
        || site.baseline_sha256 != p.baseline_sha256
        || site.host != stage.location
        || site.tools.get(&stage.tool) != Some(executable)
        || p.baseline.scripts.get(&stage.script) != Some(&stage.script_sha256)
        || parents.len() != stage.needs.len()
    {
        return Err("invalid workspace authority".into());
    }
    let dir = location(control, a)?;
    let mut upstream = Hashes::new();
    let mut ancestors = BTreeMap::<String, Snapshot>::new();
    for id in &stage.needs {
        let parent = parents
            .iter()
            .find(|m| m.passed && m.snapshot.wire.owner.stage_id == *id)
            .ok_or("missing passing parent")?;
        upstream.insert(id.clone(), parent.sha256().into());
        for snap in parent.ancestors.values().chain([&parent.snapshot]) {
            let owner = &snap.wire.owner;
            if owner.run_id != a.run_id
                || owner.plan_sha256 != a.plan_sha256
                || location(control, owner)? != snap.dir
                || ancestors
                    .insert(owner.stage_id.clone(), snap.clone())
                    .is_some_and(|old| old.hash != snap.hash)
            {
                return Err("inconsistent upstream lineage".into());
            }
        }
    }
    let mut available = BTreeMap::new();
    for snap in ancestors.values() {
        snap.verify()?;
        for (name, hash) in &snap.wire.files {
            if available
                .insert(name.clone(), (snap.dir.join("case"), hash.clone()))
                .is_some()
            {
                return Err("multiple writers".into());
            }
        }
    }
    let mut sources = BTreeMap::new();
    let mut inputs = Hashes::new();
    let mut databases = BTreeMap::new();
    let root = dir.join("case");
    for name in &stage.writes {
        if !relative(name)
            || name == &stage.script
            || p.input_manifest.contains_key(name)
            || available.contains_key(name)
            || stage.reads.contains(name)
        {
            return Err("unsafe output".into());
        }
        if let Some(db) = database(roots, name) {
            databases.insert(db, root.clone());
        }
    }
    for name in stage.reads.iter().chain([&stage.script]) {
        if !relative(name) {
            return Err("unsafe input".into());
        }
        let (origin, hash) = if name == &stage.script {
            (src.clone(), stage.script_sha256.clone())
        } else if let Some(hash) = p.input_manifest.get(name) {
            (src.clone(), hash.clone())
        } else {
            available.get(name).ok_or("missing input")?.clone()
        };
        if let Some(db) = database(roots, name) {
            if databases
                .insert(db, origin.clone())
                .is_some_and(|old| old != origin)
            {
                return Err("mixed TSDB versions".into());
            }
        }
        sources.insert(name.clone(), origin.join(name));
        inputs.insert(name.clone(), hash);
    }
    for (db, origin) in databases {
        if origin == root {
            continue;
        }
        check_trees(
            &origin,
            roots,
            inputs.keys().filter(|n| database(roots, n) == Some(db)),
        )?;
    }
    let mut path = control.to_owned();
    for part in dir.strip_prefix(control)? {
        path.push(part);
        directory(&path, path == dir)?;
    }
    directory(&root, true)?;
    for (name, source) in &sources {
        if let Some(patch) = patch.filter(|x| &x.file == name) {
            if a.attempt != 2
                || a.stage_id != patch.parent.stage_id
                || digest(source, 0)? != inputs[name]
            {
                return Err("wrong trial input".into());
            }
            let path = root.join(name);
            fs::create_dir_all(path.parent().ok_or("missing parent")?)?;
            let mut file = create(&path)?;
            std::io::Write::write_all(&mut file, &serde_json::to_vec(&patch.after)?)?;
            file.sync_all()?;
            inputs.insert(name.clone(), patch.patch_sha256.clone());
        } else {
            copy(source, &root.join(name), &inputs[name])?
        }
    }
    let mut case = Case {
        patch: patch.cloned(),
        root,
        stage: stage.clone(),
        executable: executable.clone(),
        started_ns: 0,
        control: control.into(),
        owner: a.clone(),
        baseline_sha256: p.baseline_sha256.clone(),
        policy_sha256: p.policy_sha256.clone(),
        sources,
        tsdb_roots: roots.clone(),
        inputs,
        upstream,
        ancestors,
    };
    case.recheck(a)?;
    case.started_ns = SystemTime::now()
        .duration_since(UNIX_EPOCH)?
        .as_nanos()
        .try_into()?;
    Ok(case)
}

pub fn seal(case: &Case, a: &Attempt) -> Result<Manifest> {
    seal_inner(case, a, true)
}

pub fn restore(case: &Case, a: &Attempt) -> Result<Manifest> {
    seal_inner(case, a, false)
}

fn seal_inner(case: &Case, a: &Attempt, create: bool) -> Result<Manifest> {
    case.verify(a)?;
    let dir = location(&case.control, a)?;
    private(&dir, true)?;
    let mut files = Hashes::new();
    for name in &case.stage.writes {
        files.insert(
            name.clone(),
            digest(&case.root.join(name), case.started_ns)?,
        );
    }
    let wire = Wire {
        schema: 1,
        owner: a.clone(),
        started_ns: case.started_ns,
        files,
        inputs: case.inputs.clone(),
        upstream: case.upstream.clone(),
    };
    // The common plan digest binds the frozen host, tool, script, revision
    // and rule version. Upstream hashes bind complete parent attempt keys.
    let raw = serde_json::to_vec(&wire)?;
    let hash = sha(&raw);
    // A controller may have died after sealing and before committing exit.
    // Recompute from the trusted launch snapshot and compare every byte.
    if create {
        crate::local::atomic(&dir, "manifest.json", &raw, false)?;
    }
    let snapshot = Snapshot {
        exit_hashes: None,
        dir,
        wire,
        hash,
        tsdb_roots: case.tsdb_roots.clone(),
    };
    snapshot.verify()?;
    Ok(Manifest {
        snapshot,
        ancestors: case.ancestors.clone(),
        passed: false,
    })
}

#[cfg(test)]
#[path = "tests/workspace.rs"]
mod tests;
