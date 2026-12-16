//! One private local control root for all runs. A flock serializes each
//! supervisor. Only committed terminal events remove resource conflicts.
use crate::{
    contract::{relative, valid_id, Plan, Result},
    private,
};
use nix::fcntl::{Flock, FlockArg};
use rusqlite::{params, Connection, TransactionBehavior};
use serde::{Deserialize, Serialize};
use std::{
    fs::{self, File, OpenOptions},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
    time::Duration,
};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Attempt {
    pub run_id: String,
    pub stage_id: String,
    pub attempt: u32,
    pub token: String,
    pub plan_sha256: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Identity {
    pub host: String,
    pub boot_id: String,
    pub pid: i32,
    pub pgid: i32,
    pub start_ticks: u64,
    pub credential_ref: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
pub enum Event {
    Intent,
    Started(Identity),
    CancelRequested,
    Pending,
    /// Trusted executor or reconciler verified whole group quiescence.
    VerifiedExit,
    /// Trusted executor proved no submission, including during recovery.
    VerifiedNotStarted,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Entry {
    pub attempt: Attempt,
    pub event: Event,
    pub identity: Option<Identity>,
    pub reserved_ms: u64,
    pub cancelled: bool,
    // Pinned atomically with VerifiedExit. A replacement publication cannot
    // bless edits to either the decision or its trusted launch snapshot.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub decision_hashes: Option<(String, String)>,
}
impl Entry {
    fn transition(&mut self, event: Event) -> Result<bool> {
        match &event {
            Event::Started(id)
                if self.event == Event::Intent
                    && id.pid > 0
                    && id.pgid > 0
                    && id.start_ticks > 0
                    && !id.boot_id.is_empty()
                    && !id.host.is_empty()
                    && !id.credential_ref.is_empty() =>
            {
                self.identity = Some(id.clone());
            }
            Event::CancelRequested if !self.cancelled => self.cancelled = true,
            Event::Pending => (),
            Event::VerifiedExit if self.identity.is_some() => (),
            Event::VerifiedNotStarted if self.identity.is_none() => (),
            _ => return Err("invalid attempt transition".into()),
        }
        self.event = event;
        Ok(matches!(
            self.event,
            Event::VerifiedExit | Event::VerifiedNotStarted
        ))
    }
}

// All output files beneath a top-level directory share a write lease.
// This also covers custom TSDB directory names. Track the resolved targets
// and every existing ancestor with its remaining suffix for bind aliases.
#[derive(Serialize, Deserialize)]
struct Claim {
    path: PathBuf,
    anchors: Vec<(u64, u64, PathBuf)>,
}
fn overlap(a: &Path, b: &Path) -> bool {
    a.starts_with(b) || b.starts_with(a)
}
impl Claim {
    fn resolve(path: &Path) -> Result<Self> {
        let mut ancestor = path;
        let base = loop {
            match ancestor.symlink_metadata() {
                Ok(_) => break ancestor.canonicalize()?,
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                    ancestor = ancestor.parent().ok_or("missing root")?;
                }
                Err(e) => return Err(e.into()),
            }
        };
        let tail = path.strip_prefix(ancestor)?;
        let m = base.metadata()?;
        if !m.is_dir() && (!tail.as_os_str().is_empty() || !m.is_file() || m.nlink() != 1) {
            return Err("unsafe write target".into());
        }
        let mut path = base.clone();
        if !tail.as_os_str().is_empty() {
            path.push(tail);
        }
        let mut anchors = Vec::new();
        for parent in base.ancestors() {
            let m = parent.metadata()?;
            anchors.push((m.dev(), m.ino(), path.strip_prefix(parent)?.into()));
        }
        Ok(Self { path, anchors })
    }
    fn conflicts(&self, other: &Self) -> bool {
        overlap(&self.path, &other.path)
            || self.anchors.iter().any(|(d, i, p)| {
                other.anchors.iter().any(|(dd, ii, q)| {
                    d == dd
                        && i == ii
                        && (p.as_os_str().is_empty() || q.as_os_str().is_empty() || overlap(p, q))
                })
            })
    }
}
fn claims(root: &Path, writes: &[String]) -> Result<Vec<Claim>> {
    let root = root.canonicalize()?;
    let mut out = std::collections::BTreeMap::new();
    for name in writes {
        if !relative(name) {
            return Err("invalid write".into());
        }
        let mut prefix = root.clone();
        for (n, part) in name.split('/').enumerate() {
            prefix.push(part);
            let claim = Claim::resolve(&prefix)?;
            let rel = claim.path.strip_prefix(&root)?;
            let first = rel.iter().next().ok_or("unsafe write root")?;
            if n == 0 && prefix != claim.path {
                // Retargeting an alias cannot free the logical declaration.
                out.insert(
                    prefix.clone(),
                    Claim {
                        path: prefix.clone(),
                        anchors: vec![],
                    },
                );
            }
            if prefix != claim.path {
                let resolved = Claim::resolve(&root.join(first))?;
                out.insert(resolved.path.clone(), resolved);
            }
            // Lease every intermediate directory itself. A nested bind
            // mount can expose the same database under unrelated parents.
            out.insert(claim.path.clone(), claim);
        }
    }
    Ok(out.into_values().collect())
}

// Linux monotonic boot clock, including suspension. A reboot invalidates
// elapsed-time evidence and must never grant a fresh allowance.
pub(crate) fn clock() -> Result<(String, u64)> {
    let boot = fs::read_to_string("/proc/sys/kernel/random/boot_id")?;
    Ok((boot.trim().into(), boot_ms()?))
}

pub(crate) fn boot_ms() -> Result<u64> {
    let uptime = fs::read_to_string("/proc/uptime")?;
    let seconds = uptime
        .split_whitespace()
        .next()
        .ok_or("no uptime")?
        .parse::<f64>()?;
    Ok(Duration::try_from_secs_f64(seconds)?
        .as_millis()
        .try_into()?)
}
pub struct Journal {
    db: Connection,
    run: String,
    _lock: Flock<File>,
}

impl Journal {
    pub fn open(root: &Path, run: &str) -> Result<Self> {
        private(root, true)?;
        if !valid_id(run) {
            return Err("invalid run".into());
        }
        let lock = root.join(format!("{run}.lock"));
        let file = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(false)
            .mode(0o600)
            .custom_flags(nix::libc::O_NOFOLLOW)
            .open(&lock)?;
        private(&lock, false)?;
        let guard = Flock::lock(file, FlockArg::LockExclusiveNonblock).map_err(|(_, e)| e)?;
        let path = root.join("control.sqlite");
        match OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&path)
        {
            Ok(_) => File::open(root)?.sync_all()?,
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => (),
            Err(e) => return Err(e.into()),
        }
        private(&path, false)?;
        let db = Connection::open(path)?;
        db.execute_batch("PRAGMA synchronous=EXTRA;
            CREATE TABLE IF NOT EXISTS publications(run TEXT PRIMARY KEY, digest TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(run TEXT PRIMARY KEY,plan TEXT NOT NULL,
              baseline TEXT NOT NULL,limits_json TEXT NOT NULL,boot TEXT NOT NULL,start_ms INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS attempts(token TEXT PRIMARY KEY,run TEXT NOT NULL,
              stage TEXT NOT NULL,number INTEGER NOT NULL,limits_json TEXT NOT NULL,
              entry TEXT NOT NULL,claims TEXT NOT NULL,terminal INTEGER NOT NULL DEFAULT 0,
              UNIQUE(run,stage,number));
            CREATE UNIQUE INDEX IF NOT EXISTS serial ON attempts(run) WHERE terminal=0;")?;
        Ok(Self {
            db,
            run: run.into(),
            _lock: guard,
        })
    }
    pub fn entries(&self) -> Result<Vec<Entry>> {
        let mut stmt = self
            .db
            .prepare("SELECT entry FROM attempts WHERE run=? ORDER BY rowid")?;
        let rows = stmt.query_map([&self.run], |r| r.get::<_, String>(0))?;
        rows.map(|r| Ok(serde_json::from_str(&r?)?)).collect()
    }
    pub fn pending(&self) -> Result<Option<Attempt>> {
        use rusqlite::OptionalExtension;
        let raw: Option<String> = self
            .db
            .query_row(
                "SELECT entry FROM attempts WHERE run=? AND terminal=0",
                [&self.run],
                |r| r.get(0),
            )
            .optional()?;
        raw.map(|s| Ok(serde_json::from_str::<Entry>(&s)?.attempt))
            .transpose()
    }
    pub fn pin_publication(&self, bytes: &[u8]) -> Result<()> {
        self.db.execute(
            "INSERT OR REPLACE INTO publications VALUES(?,?)",
            params![self.run, crate::contract::sha(bytes)],
        )?;
        Ok(())
    }
    // No writer lock or schema initialization for read-only clients.
    pub fn verify_publication(root: &Path, run: &str, bytes: &[u8]) -> Result<()> {
        let path = root.join("control.sqlite");
        private(&path, false)?;
        let db = Connection::open_with_flags(path, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        let digest: String =
            db.query_row("SELECT digest FROM publications WHERE run=?", [run], |r| {
                r.get(0)
            })?;
        if digest != crate::contract::sha(bytes) {
            return Err("untrusted or stale publication".into());
        }
        Ok(())
    }
    pub fn stopped(&self, entry: &Entry, boot: &str, ms: u64) -> Result<(Duration, Duration)> {
        let (current, now) = clock()?;
        if boot != current || ms > now {
            return Err("invalid completion clock".into());
        }
        let total = elapsed_at(&self.db, &self.run, boot, ms)?;
        let age = Duration::from_millis(
            ms.checked_sub(entry.reserved_ms)
                .ok_or("early completion")?,
        );
        Ok((total, age))
    }
    pub fn elapsed(&self) -> Result<Duration> {
        elapsed(&self.db, &self.run)
    }
    pub fn age(&self, entry: &Entry) -> Result<Duration> {
        self.elapsed()?; // also validate the boot identity
        Ok(Duration::from_millis(
            clock()?
                .1
                .checked_sub(entry.reserved_ms)
                .ok_or("reservation clock regressed")?,
        ))
    }
    /// Call only with a freshly authorized frozen plan.
    pub fn reserve(&mut self, p: &Plan, stage: &str) -> Result<Attempt> {
        if self.run != p.run_id || p.plan_sha256.len() != 64 {
            return Err("wrong run or unfrozen plan".into());
        }
        let s = p
            .stages
            .iter()
            .find(|s| s.id == stage)
            .ok_or("unknown stage")?;
        let tx = self
            .db
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let (boot, ms) = clock()?;
        tx.execute(
            "INSERT OR IGNORE INTO runs VALUES(?,?,?,?,?,?)",
            params![
                self.run,
                p.plan_sha256,
                p.baseline_sha256,
                serde_json::to_string(&p.policy.limits)?,
                boot,
                ms
            ],
        )?;
        let plan: String = tx.query_row("SELECT plan FROM runs WHERE run=?", [&self.run], |r| {
            r.get(0)
        })?;
        if plan != p.plan_sha256 {
            return Err("run already bound".into());
        }
        let (count, busy): (u32, bool) = tx.query_row(
            "SELECT count(*) FILTER (WHERE stage=?2), count(*) FILTER (WHERE terminal=0)>0
             FROM attempts WHERE run=?1",
            params![self.run, stage],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )?;
        if busy
            || count >= s.limits.max_attempts
            || count >= p.policy.limits.max_attempts
            || elapsed(&tx, &self.run)?.as_secs()
                >= s.limits.total_seconds.min(p.policy.limits.total_seconds) as u64
        {
            return Err("pending attempt or exhausted budget".into());
        }
        let resources = claims(&p.baseline.root, &s.writes)?;
        {
            let mut stmt = tx.prepare("SELECT claims FROM attempts WHERE terminal=0")?;
            for row in stmt.query_map([], |r| r.get::<_, String>(0))? {
                let held: Vec<Claim> = serde_json::from_str(&row?)?;
                if held
                    .iter()
                    .any(|h| resources.iter().any(|new| h.conflicts(new)))
                {
                    return Err("write conflict".into());
                }
            }
        }
        let token = tx.query_row("SELECT lower(hex(randomblob(32)))", [], |r| r.get(0))?;
        let a = Attempt {
            run_id: self.run.clone(),
            stage_id: stage.into(),
            attempt: count + 1,
            token,
            plan_sha256: plan,
        };
        let entry = Entry {
            attempt: a.clone(),
            event: Event::Intent,
            identity: None,
            reserved_ms: ms,
            cancelled: false,
            decision_hashes: None,
        };
        tx.execute(
            "INSERT INTO attempts(token,run,stage,number,limits_json,entry,claims)
             VALUES(?,?,?,?,?,?,?)",
            params![
                a.token,
                a.run_id,
                stage,
                a.attempt,
                serde_json::to_string(&s.limits)?,
                serde_json::to_string(&entry)?,
                serde_json::to_string(&resources)?
            ],
        )?;
        tx.commit()?;
        Ok(a)
    }
    pub fn record(&mut self, a: &Attempt, event: Event) -> Result<()> {
        self.commit(a, event, None)
    }
    pub fn record_decision(&mut self, a: &Attempt, hashes: (String, String)) -> Result<()> {
        self.commit(a, Event::VerifiedExit, Some(hashes))
    }
    fn commit(
        &mut self,
        a: &Attempt,
        event: Event,
        hashes: Option<(String, String)>,
    ) -> Result<()> {
        let tx = self
            .db
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let raw: String = tx.query_row(
            "SELECT entry FROM attempts WHERE run=? AND token=? AND terminal=0",
            params![self.run, a.token],
            |r| r.get(0),
        )?;
        let mut entry: Entry = serde_json::from_str(&raw)?;
        if entry.attempt != *a {
            return Err("wrong attempt".into());
        }
        let terminal = entry.transition(event)?;
        entry.decision_hashes = hashes;
        tx.execute(
            "UPDATE attempts SET entry=?,terminal=? WHERE token=?",
            params![serde_json::to_string(&entry)?, terminal, a.token],
        )?;
        tx.commit()?;
        Ok(())
    }
}
fn elapsed(db: &Connection, run: &str) -> Result<Duration> {
    let (current, ms) = clock()?;
    elapsed_at(db, run, &current, ms)
}
fn elapsed_at(db: &Connection, run: &str, current: &str, ms: u64) -> Result<Duration> {
    let (boot, start): (String, u64) =
        db.query_row("SELECT boot,start_ms FROM runs WHERE run=?", [run], |r| {
            Ok((r.get(0)?, r.get(1)?))
        })?;
    if current != boot {
        return Err("budget clock changed".into());
    }
    Ok(Duration::from_millis(
        ms.checked_sub(start).ok_or("budget clock regressed")?,
    ))
}
#[cfg(test)]
#[path = "tests/journal.rs"]
mod tests;
