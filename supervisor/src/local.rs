//! Linux, single-threaded controller only. There is no executable wrapper
//! entry point. A short-lived fork inherits the approved Case, closes all
//! control descriptors and becomes a private session leader and subreaper.
use crate::{
    contract::{parse, sha, Limits, Result, Tool},
    journal::{boot_ms, Attempt, Event, Identity, Journal},
    workspace::{attempt_dir, Case},
};
use nix::{
    errno::Errno,
    fcntl::{renameat2, RenameFlags},
    libc,
    sys::{
        prctl,
        signal::{killpg, Signal},
        wait::{waitid, waitpid, Id, WaitPidFlag as W, WaitStatus},
    },
    unistd::{fork, setsid, ForkResult, Pid, Uid},
};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    os::{
        fd::AsRawFd,
        unix::{fs::OpenOptionsExt, net::UnixStream, process::CommandExt},
    },
    path::Path,
    process::{Command, Stdio},
    sync::{atomic::AtomicBool, Arc},
    thread,
    time::{Duration, Instant},
};

const TICK: Duration = Duration::from_millis(10);

/// Install before dispatch. Poll between stages and during observation.
/// No signal handler touches the journal, forks or kills any process.
pub fn interrupts() -> Result<Arc<AtomicBool>> {
    let flag = Arc::new(AtomicBool::new(false));
    for sig in [libc::SIGINT, libc::SIGTERM] {
        signal_hook::flag::register(sig, flag.clone())?;
    }
    signal_hook::flag::register(libc::SIGHUP, Arc::new(AtomicBool::new(false)))?;
    Ok(flag)
}

#[derive(Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Job {
    pub attempt: Attempt,
    pub identity: Identity,
}

#[derive(Serialize, Deserialize, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub struct Receipt {
    pub schema: u8,
    pub run_id: String,
    pub stage_id: String,
    pub attempt: u32,
    pub token: String,
    pub plan_sha256: String,
    pub native_exit: Option<i32>,
    pub signal: Option<i32>,
    pub log_sha256: String,
    pub finished_at: u64,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Completion {
    secret: String,
    receipt: Receipt,
}

pub enum Observation {
    Running,
    Finished(Receipt),
}

fn machine() -> Result<(String, String)> {
    Ok((
        fs::read_to_string("/proc/sys/kernel/hostname")?
            .trim_end()
            .into(),
        fs::read_to_string("/proc/sys/kernel/random/boot_id")?
            .trim_end()
            .into(),
    ))
}

// stat field 2 (comm) can contain whitespace or closing parentheses.
fn process(pid: i32) -> Result<Option<(i32, i32, u64)>> {
    let s = match fs::read_to_string(format!("/proc/{pid}/stat")) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
        r => r?,
    };
    let v: Vec<_> = s
        .rsplit_once(')')
        .ok_or("bad process")?
        .1
        .split_whitespace()
        .collect();
    if v.len() < 20 {
        return Err("short process record".into());
    }
    if matches!(v[0], "Z" | "X") {
        return Ok(None);
    }
    Ok(Some((v[2].parse()?, v[3].parse()?, v[19].parse()?)))
}

fn credential(a: &Attempt, id: &Identity, secret: &str) -> Result<String> {
    let data = serde_json::to_vec(&(
        a,
        &id.host,
        &id.boot_id,
        id.pid,
        id.pgid,
        id.start_ticks,
        secret,
    ))?;
    Ok(format!("uid:{}:{}", Uid::current(), sha(&data)))
}

// Fixed once from the journal's boot clock before fork. Neither expensive
// preparation nor a controller restart grants the tool another interval.
#[derive(Clone, Copy, Serialize)]
struct Deadlines {
    run_ms: u64,
    total_ms: u64,
}
impl Deadlines {
    fn for_attempt(j: &Journal, a: &Attempt, limits: &Limits) -> Result<Self> {
        let e = j
            .entries()?
            .pop()
            .filter(|e| e.attempt == *a)
            .ok_or("unknown attempt")?;
        let (boot, _) = crate::journal::clock()?;
        let (prior, _) = j.stopped(&e, &boot, e.reserved_ms)?;
        let start = e.reserved_ms - u64::try_from(prior.as_millis())?;
        Ok(Self {
            run_ms: e.reserved_ms + u64::from(limits.run_seconds) * 1000,
            total_ms: start + u64::from(limits.total_seconds) * 1000,
        })
    }

    fn expired(self, now: u64) -> bool {
        now >= self.run_ms || now >= self.total_ms
    }
}

fn launch(
    a: &Attempt,
    case: &Case,
    mut gate: UnixStream,
    secret: &str,
    deadlines: Deadlines,
) -> Result<()> {
    // Keep only the private handshake socket. In particular never retain
    // SQLite file locks, journal flock, terminal or frontend pipe writers.
    let fd = gate.as_raw_fd();
    if fd < 3 {
        return Err("missing standard descriptors".into());
    }
    // SAFETY: child has a private descriptor table, never returns or drops
    // the inherited controller objects, and exits with _exit.
    unsafe {
        if fd > 3 {
            Errno::result(
                libc::syscall(libc::SYS_close_range, 3u32, (fd - 1) as u32, 0u32) as i32,
            )?;
        }
        Errno::result(
            libc::syscall(libc::SYS_close_range, (fd + 1) as u32, u32::MAX, 0u32) as i32,
        )?;
        let null = File::open("/dev/null")?;
        for n in 0..3 {
            Errno::result(libc::dup2(null.as_raw_fd(), n))?;
        }
        for sig in [libc::SIGCHLD, libc::SIGTERM, libc::SIGINT, libc::SIGHUP] {
            libc::signal(sig, libc::SIG_DFL);
        }
        nix::sys::signal::SigSet::empty().thread_set_mask()?;
    }
    setsid()?;
    prctl::set_child_subreaper(true)?;
    gate.write_all(b"R")?;
    let mut release = [0];
    gate.read_exact(&mut release)?;
    if release != *b"G" {
        return Err("missing authorization".into());
    }
    drop(gate);
    let dir = attempt_dir(a)?;
    let mut log = create(&dir.join("tool.log"))?;
    let script = case.root.join(&case.stage.script);
    let flags: &[&str] = match case.stage.tool {
        Tool::Tessent => &[],
        Tool::Dc => &["-e", "-o", "pipefail"],
        Tool::Questa => &["-ef"],
        Tool::Dofile => &["-shell", "-dofile"],
    };
    // The durable Started transaction can itself take us past the gate.
    let (native_exit, signal) = if deadlines.expired(boot_ms()?) {
        (None, None)
    } else {
        let child = Command::new(&case.executable.path)
            .args(flags)
            .arg(Path::new(".").join(script.file_name().ok_or("no script")?))
            .current_dir(script.parent().ok_or("no directory")?)
            .env_clear()
            .env("PATH", "/usr/bin:/bin")
            .env("LC_ALL", "C")
            .stdin(Stdio::null())
            .stdout(log.try_clone()?)
            .stderr(log.try_clone()?)
            .process_group(0)
            .spawn()?;
        drain(&dir, Pid::from_raw(child.id() as i32), deadlines)?
    };
    // Capture the clock at whole-group quiescence, not after hashing a
    // large log or when a restarted controller eventually consumes it.
    let stopped = crate::journal::clock()?;
    let run = crate::control_root()?.join("runs").join(&a.run_id);
    if deadlines.expired(stopped.1) {
        publish(
            &run,
            &format!("{}.timeout", a.token),
            &(a, deadlines, &stopped),
        )?;
    }
    publish(&run, &format!("{}.stopped", a.token), &(a, stopped))?;
    log.sync_all()?;
    let mut hash = Sha256::new();
    std::io::Seek::rewind(&mut log)?;
    io::copy(&mut log, &mut hash)?;
    let receipt = Receipt {
        schema: 1,
        run_id: a.run_id.clone(),
        stage_id: a.stage_id.clone(),
        attempt: a.attempt,
        token: a.token.clone(),
        plan_sha256: a.plan_sha256.clone(),
        native_exit,
        signal,
        log_sha256: format!("{:x}", hash.finalize()),
        finished_at: crate::now()?,
    };
    publish(&dir, "receipt.json", &receipt)?;
    // This subreaper survives loss of the controller. Pin the generation
    // digest before reporting completion, even if recovery happens much later.
    let digest = crate::workspace::seal(case, a)
        .ok()
        .map(|m| m.sha256().to_owned());
    publish(&run, &format!("{}.seal", a.token), &digest)?;
    publish(
        &dir,
        "completion.json",
        &Completion {
            secret: secret.into(),
            receipt,
        },
    )
}

fn create(path: &Path) -> Result<File> {
    Ok(OpenOptions::new()
        .create_new(true)
        .read(true)
        .write(true)
        .mode(0o600)
        .open(path)?)
}

fn nonce() -> Result<String> {
    let mut bytes = [0; 32];
    File::open("/dev/urandom")?.read_exact(&mut bytes)?;
    Ok(sha(&bytes))
}

pub(crate) fn publish(dir: &Path, name: &str, value: &impl Serialize) -> Result<()> {
    atomic(dir, name, &serde_json::to_vec(value)?, false)
}

pub(crate) fn atomic(dir: &Path, name: &str, bytes: &[u8], replace: bool) -> Result<()> {
    // A crashed publisher can leave its temporary file behind.
    let tmp = dir.join(format!(".{name}.{}.tmp", nonce()?));
    let mut file = create(&tmp)?;
    file.write_all(bytes)?;
    file.sync_all()?;
    renameat2(
        None,
        &tmp,
        None,
        &dir.join(name),
        if replace {
            RenameFlags::empty()
        } else {
            RenameFlags::RENAME_NOREPLACE
        },
    )?;
    File::open(dir)?.sync_all()?;
    Ok(())
}

type NativeResult = (Option<i32>, Option<i32>);
fn capture(status: &mut Option<NativeResult>, native: Pid, event: WaitStatus) {
    // Reaping frees the numeric PID for later adopted descendants.
    if status.is_some() {
        return;
    }
    match event {
        WaitStatus::Exited(p, n) if p == native => *status = Some((Some(n), None)),
        WaitStatus::Signaled(p, s, _) if p == native => *status = Some((None, Some(s as i32))),
        _ => (),
    }
}

// Only the subreaper signals the native group. Before each signal
// require an unreaped matching child. No other process reaps it.
fn deliver(native: Pid, sig: Signal) -> bool {
    waitid(Id::PGid(native), W::WNOHANG | W::WNOWAIT | W::WEXITED).is_ok()
        && killpg(native, sig).is_ok()
}

// The controller may exit before TERM delivery. Keep escalation and
// monotonic grace timing in the wrapper, alongside group ownership.
enum Cancellation {
    Listening,
    Grace(Instant, Duration),
    Killed,
}
impl Cancellation {
    fn poll(&mut self, request: &Path, native: Pid, deadlines: Deadlines) -> Result<()> {
        match self {
            Self::Listening => {
                let grace = if deadlines.expired(boot_ms()?) {
                    Duration::from_secs(1)
                } else if request.try_exists()? {
                    crate::private(request, false)?;
                    serde_json::from_slice::<Duration>(&fs::read(request)?)?
                        .min(Duration::from_secs(1))
                } else {
                    return Ok(());
                };
                if deliver(native, Signal::SIGTERM) {
                    *self = Self::Grace(Instant::now(), grace);
                }
            }
            Self::Grace(sent, grace)
                if sent.elapsed() >= *grace && deliver(native, Signal::SIGKILL) =>
            {
                *self = Self::Killed;
            }
            _ => (),
        }
        Ok(())
    }
}

// ECHILD across *all* children also covers double forks and setsid escapes.
fn drain(dir: &Path, native: Pid, deadlines: Deadlines) -> Result<NativeResult> {
    let mut status = None;
    let request = dir.join("term.request");
    let mut cancellation = Cancellation::Listening;
    loop {
        // A bad clock or request must never detach the writer.
        if cancellation.poll(&request, native, deadlines).is_err()
            && deliver(native, Signal::SIGKILL)
        {
            cancellation = Cancellation::Killed;
        }
        match waitpid(None, Some(W::WNOHANG | W::__WALL)) {
            Ok(WaitStatus::StillAlive) => thread::sleep(TICK),
            Ok(event) => capture(&mut status, native, event),
            Err(Errno::EINTR) => (),
            Err(Errno::ECHILD) => return status.ok_or_else(|| "no native exit".into()),
            Err(e) => return Err(e.into()),
        }
    }
}

pub fn start(a: &Attempt, case: &Case, journal: &mut Journal) -> Result<Job> {
    start_checked(a, case, journal, |_| Ok(()))
}

/// Last scheduling check after all expensive input validation. Failure
/// closes the gate before the native tool can start.
pub fn start_checked(
    a: &Attempt,
    case: &Case,
    journal: &mut Journal,
    before_release: impl FnOnce(&Journal) -> Result<()>,
) -> Result<Job> {
    if fs::read_dir("/proc/self/task")?.count() != 1
        || !case.stage.args.is_empty()
        || case.root != attempt_dir(a)?.join("case")
        || journal.pending()?.as_ref() != Some(a)
    {
        return Err("invalid launch context".into());
    }
    let deadlines = Deadlines::for_attempt(journal, a, &case.stage.limits)?;
    let secret = nonce()?;
    let (mut controller, wrapper) = UnixStream::pair()?;
    controller.set_read_timeout(Some(Duration::from_secs(5)))?;
    // SAFETY: the supervisor is single-threaded. No SQLite or inherited
    // controller state is used or dropped in the child.
    let pid = match unsafe { fork()? } {
        ForkResult::Child => {
            drop(controller);
            let ok = launch(a, case, wrapper, &secret, deadlines).is_ok();
            unsafe { libc::_exit(if ok { 0 } else { 1 }) }
        }
        ForkResult::Parent { child } => child,
    };
    drop(wrapper);
    let result = (|| {
        let mut ready = [0];
        controller.read_exact(&mut ready)?;
        let pid = pid.as_raw();
        let (pgid, sid, start_ticks) = process(pid)?.ok_or("wrapper exited")?;
        let (host, boot_id) = machine()?;
        if ready != *b"R" || pgid != pid || sid != pid || host != case.stage.location {
            return Err("wrong wrapper".into());
        }
        let mut id = Identity {
            host,
            boot_id,
            pid,
            pgid,
            start_ticks,
            credential_ref: String::new(),
        };
        id.credential_ref = credential(a, &id, &secret)?;
        let job = Job {
            attempt: a.clone(),
            identity: id.clone(),
        };
        publish(&attempt_dir(a)?, "binding.json", &job)?;
        case.recheck(a)?;
        // Revocation leaves the reservation in Intent. No G was sent,
        // so the controller can safely commit VerifiedNotStarted.
        before_release(journal)?;
        if deadlines.expired(boot_ms()?) {
            return Err("budget exhausted before release".into());
        }
        journal.record(a, Event::Started(id))?;
        controller.write_all(b"G")?;
        Ok(job)
    })();
    drop(controller);
    if result.is_err() {
        let _ = waitpid(pid, Some(W::WNOHANG));
    }
    result
}

/// Err means pending. Never infer completion from an absent PID.
pub fn observe(job: &Job) -> Result<Observation> {
    let id = &job.identity;
    let a = &job.attempt;
    let dir = attempt_dir(a)?;
    let binding = dir.join("binding.json");
    crate::private(&binding, false)?;
    if parse::<Job>(&fs::read(binding)?)? != *job
        || id.pid <= 1
        || id.pgid != id.pid
        || machine()? != (id.host.clone(), id.boot_id.clone())
        || !id
            .credential_ref
            .starts_with(&format!("uid:{}:", Uid::current()))
    {
        return Err("unverified local identity".into());
    }
    if let Some(fields) = process(id.pid)? {
        if fields != (id.pgid, id.pid, id.start_ticks) {
            return Err("wrapper identity changed".into());
        }
        return Ok(Observation::Running);
    }
    let _ = waitpid(Pid::from_raw(id.pid), Some(W::WNOHANG));
    let proof = dir.join("completion.json");
    crate::private(&proof, false)?;
    let c: Completion = parse(&fs::read(proof)?)?;
    let r = c.receipt;
    if credential(a, id, &c.secret)? != id.credential_ref
        || r.schema != 1
        || r.run_id != a.run_id
        || r.stage_id != a.stage_id
        || r.attempt != a.attempt
        || r.token != a.token
        || r.plan_sha256 != a.plan_sha256
    {
        return Err("unverified completion".into());
    }
    Ok(Observation::Finished(r))
}

/// Caller records CancelRequested first. A live result retains the lease.
pub fn stop(job: &Job, grace: Duration) -> Result<Observation> {
    let dir = attempt_dir(&job.attempt)?;
    if let done @ Observation::Finished(_) = observe(job)? {
        return Ok(done);
    }
    // Idempotent recovery never resets the original grace interval.
    if !dir.join("term.request").try_exists()? {
        publish(&dir, "term.request", &grace)?;
    }
    let since = Instant::now();
    while since.elapsed() < grace.saturating_add(TICK * 10) {
        thread::sleep(TICK);
        if let done @ Observation::Finished(_) = observe(job)? {
            return Ok(done);
        }
    }
    observe(job)
}

#[allow(unexpected_cfgs)]
#[cfg(any(test, local_fixture))]
#[path = "tests/local.rs"]
pub mod tests;
