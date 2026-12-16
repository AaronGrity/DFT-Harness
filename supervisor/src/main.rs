//! Production uses the operator's passwd home, never a project-provided root.
//! Pre-provision ~/.dft-supervisor (0700) and site.json (0600). The operator
//! attests a private, persistent local volume and exclusive account.
mod change;
mod contract;
mod journal;
#[allow(unexpected_cfgs)]
#[allow(dead_code)] // Test-only single-thread fixture uses the plain start entry.
mod local;
mod recovery;
mod scheduler;
mod workspace;
use contract::{authorize, parse, proposal, Result, Site};
use nix::unistd::{Uid, User};
use std::{
    env,
    fs::{self, File, OpenOptions},
    io::{BufRead, BufReader, IsTerminal, Write},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};

fn now() -> Result<u64> {
    Ok(SystemTime::now().duration_since(UNIX_EPOCH)?.as_secs())
}

fn control_root() -> Result<PathBuf> {
    let uid = Uid::current();
    if uid != Uid::effective() {
        return Err("setuid not supported".into());
    }
    #[cfg(debug_assertions)]
    if let Some(path) = env::var_os("DFT_TEST_CONTROL") {
        return Ok(PathBuf::from(path));
    }
    Ok(User::from_uid(uid)?
        .ok_or("unknown user")?
        .dir
        .join(".dft-supervisor"))
}

fn private(path: &Path, directory: bool) -> Result<()> {
    let m = path.symlink_metadata()?;
    if !path.is_absolute()
        || path.canonicalize()?.as_os_str() != path.as_os_str()
        || m.uid() != Uid::current().as_raw()
        || m.mode() & 0o077 != 0
        || (if directory {
            !m.is_dir()
        } else {
            !m.is_file() || m.nlink() != 1
        })
    {
        return Err("insecure control path".into());
    }
    Ok(())
}

fn site_at(root: &Path) -> Result<Site> {
    private(root, true)?;
    let path = root.join("site.json");
    private(&path, false)?;
    let site: Site = parse(&fs::read(path)?)?;
    let actual = fs::read_to_string("/proc/sys/kernel/hostname")?;
    if !site.compute
        || !site.private_storage
        || !site.isolated_account
        || site.host != actual.trim_end()
        || site.principal != format!("uid:{}", Uid::current())
    {
        return Err("site or account not approved".into());
    }
    Ok(site)
}

fn approve(path: &Path) -> Result<()> {
    let root = control_root()?;
    let site = site_at(&root)?;
    let bytes = fs::read(path)?;
    let mut tty = OpenOptions::new().read(true).write(true).open("/dev/tty")?;
    if !tty.is_terminal() {
        return Err("trusted terminal required".into());
    }
    let mut reader = BufReader::new(tty.try_clone()?);
    let mut grant = proposal(&bytes, &site, u64::MAX)?;
    let p = authorize(&bytes, &grant, &site, now()?)?;
    if p.baseline.root.starts_with(&root)
        || root.starts_with(&p.baseline.root)
        || !p.baseline.root.is_dir()
        || p.baseline.root.canonicalize()? != p.baseline.root
    {
        return Err("control and project must be separate".into());
    }
    // Debug formatting escapes control characters, even in untrusted metadata.
    writeln!(
        tty,
        "Operator {}. Review project {:?}, target {:?}, run {:?}, revision {:?}, source {:?}.",
        grant.principal, p.project_id, p.target, p.run_id, p.revision, p.baseline.root
    )?;
    writeln!(
        tty,
        "Changes {:?}\nLimits {:?}\nGoals {:?}\nInputs {:?}",
        grant.allowed_changes, grant.limits, p.goals, p.input_manifest
    )?;
    if let Some(trial) = &p.baseline.trial {
        writeln!(tty, "Trial {trial:?}")?;
    }
    for stage in &p.stages {
        writeln!(tty, "Stage {stage:?}")?;
    }
    writeln!(
        tty,
        "Tools {:?}\nPlan SHA-256 {}\nBaseline {}\nPolicy {}\nChecker {}",
        site.tools, grant.plan_sha256, grant.baseline_sha256, grant.policy_sha256, p.checker_sha256
    )?;
    write!(tty, "Expiration (UTC Unix seconds): ")?;
    tty.flush()?;
    let mut line = String::new();
    reader.read_line(&mut line)?;
    grant.expires_at = line.trim().parse()?;
    write!(
        tty,
        "Type APPROVE {} to authorize until {} UTC Unix seconds: ",
        p.run_id, grant.expires_at
    )?;
    tty.flush()?;
    line.clear();
    reader.read_line(&mut line)?;
    if line.trim() != format!("APPROVE {}", p.run_id) {
        return Err("approval declined".into());
    }
    authorize(&bytes, &grant, &site_at(&root)?, now()?)?;
    let raw = serde_json::to_vec(&grant)?;
    let mut file = OpenOptions::new()
        .create_new(true)
        .write(true)
        .mode(0o600)
        .open(root.join(format!("{}.grant.json", p.run_id)))?;
    file.write_all(&raw)?;
    file.sync_all()?;
    File::open(root)?.sync_all()?;
    println!(
        "{}",
        serde_json::json!({"run_id":p.run_id,"plan_sha256":grant.plan_sha256})
    );
    Ok(())
}

fn run() -> Result<i32> {
    let args: Vec<_> = env::args().skip(1).collect();
    match args.as_slice() {
        [action, flag, path] if action == "approve" && flag == "--plan" => {
            approve(Path::new(path)).map(|_| 0)
        }
        _ => scheduler::cli(&args),
    }
}

#[allow(unreachable_code)]
fn main() {
    #[allow(unexpected_cfgs)]
    {
        #[cfg(local_fixture)]
        {
            local::tests::exercise().unwrap();
            return;
        }
    }
    match run() {
        Ok(code) => std::process::exit(code),
        Err(e) => {
            eprintln!("{}", serde_json::json!({"error":e.to_string()}));
            std::process::exit(1)
        }
    }
}
