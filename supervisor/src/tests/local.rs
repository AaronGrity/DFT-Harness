//! libtest runs each test in a separate thread. Build the same binary with
//! this test driver in a temporary package to exercise single-threaded fork.
use super::*;
use serde_json::json;
#[cfg(test)]
use std::process::Command;
use std::sync::atomic::Ordering;
use std::{
    env,
    os::unix::fs::{DirBuilderExt, PermissionsExt},
};

#[test]
fn adopted_pid_reuse_preserves_native_failure() {
    let pid = Pid::from_raw(123);
    let mut status = None;
    capture(&mut status, pid, WaitStatus::Exited(pid, 139));
    capture(&mut status, pid, WaitStatus::Exited(pid, 0));
    assert_eq!(status, Some((Some(139), None)));
}

#[test]
fn stop_reaches_delayed_writers() -> Result<()> {
    driver("local-fixture")
}

#[cfg(test)]
pub fn driver(name: &str) -> Result<()> {
    let tmp = env::temp_dir().join(format!("{name}-{}", std::process::id()));
    fs::DirBuilder::new().mode(0o700).create(&tmp)?;
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    let manifest = fs::read_to_string(root.join("Cargo.toml"))?;
    fs::write(
        tmp.join("Cargo.toml"),
        format!(
            "{manifest}\n[[bin]]\nname='{name}'\npath={:?}\n",
            root.join("src/main.rs")
        ),
    )?;
    fs::copy(root.join("Cargo.lock"), tmp.join("Cargo.lock"))?;
    let target = env::current_exe()?
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .to_owned();
    assert!(Command::new(env!("CARGO"))
        .current_dir(&tmp)
        .args(["rustc", "--quiet", "--offline", "--locked", "--target-dir"])
        .arg(&target)
        .args(["--bin", name, "--", "--cfg", "local_fixture"])
        .status()?
        .success());
    assert!(Command::new("timeout")
        .args(["-k", "2", "18"])
        .arg(target.join("debug").join(name))
        .env("DFT_TEST_CONTROL", tmp.join("ctrl"))
        .env("API_KEY", "must-not-leak")
        .current_dir(&tmp)
        .status()?
        .success());
    fs::remove_dir_all(tmp)?;
    Ok(())
}

// stop() is a bounded poll. A writer can already be gone while the wrapper
// is still syncing its receipt and sealing the workspace. Exercise the same
// Observe -> Verify transition as the scheduler, retaining the lease throughout.
fn verify_cancelled(job: &Job, journal: &Journal, initial: Observation) -> Result<()> {
    use crate::recovery::{recover_local, Decision};

    let dir = attempt_dir(&job.attempt)?;
    let request = dir.join("term.request");
    let grace = Duration::from_millis(40);
    assert_eq!(
        serde_json::from_slice::<Duration>(&fs::read(&request)?)?,
        grace
    );
    let entry = journal.entries()?.pop().ok_or("missing cancellation")?;
    assert_eq!(entry.attempt, job.attempt);
    assert!(entry.cancelled);
    let deadline = Instant::now() + Duration::from_secs(2);
    let mut state = initial;
    while matches!(state, Observation::Running) {
        assert_eq!(journal.pending()?.as_ref(), Some(&job.attempt));
        assert!(
            Instant::now() < deadline,
            "cancellation did not finish: {}",
            job.attempt.run_id
        );
        thread::sleep(TICK);
        match recover_local(&entry, grace) {
            (Decision::Observe, None) => continue,
            (Decision::Verify, Some(receipt)) => state = Observation::Finished(receipt),
            _ => return Err("missing or unverified cancellation receipt".into()),
        }
    }
    assert!(matches!(state, Observation::Finished(r) if r.signal == Some(9)));
    assert_eq!(journal.pending()?.as_ref(), Some(&job.attempt));
    Ok(())
}

pub fn exercise() -> Result<()> {
    let ctrl = crate::control_root()?;
    fs::DirBuilder::new().mode(0o700).create(&ctrl)?;
    let src = env::current_dir()?.join("src");
    fs::create_dir_all(src.join("top"))?;
    let host = fs::read_to_string("/proc/sys/kernel/hostname")?
        .trim()
        .to_owned();
    let exe = Path::new("/bin/bash").canonicalize()?;
    let tools = json!({"dc":{"path":exe,"sha256":sha(&fs::read(&exe)?)}});
    let limits = json!({"queue_seconds":5,"run_seconds":10,"total_seconds":20,"concurrency":1,"candidate_retries":1,"max_attempts":2,"license_features":[]});
    let site = json!({"schema":1,"host":host,"compute":true,"isolated_account":true,"private_storage":true,"principal":format!("uid:{}",nix::unistd::Uid::current()),"limits":limits,"allowed_changes":[],"tools":tools,"baseline_sha256":"b","policy_sha256":"p"});
    fs::write(ctrl.join("site.json"), serde_json::to_vec(&site)?)?;
    fs::set_permissions(ctrl.join("site.json"), fs::Permissions::from_mode(0o600))?;
    let interrupted = interrupts()?;
    prctl::set_child_subreaper(true)?;
    let causes: &[&str] = if env::current_exe()?.ends_with("recovery-fixture") {
        &["crash", "completed"]
    } else {
        &[
            "delayed", "SIGINT", "SIGTERM", "timeout", "cancel", "reuse", "frontend", "pipefail",
            "escaped", "signal", "closed", "prepared",
        ]
    };
    for &cause in causes {
        interrupted.store(false, Ordering::SeqCst);
        let body = match cause {
            "delayed" => {
                "trap '' TERM; (echo ready > ../../ready; sleep .8; echo late > ../out) & wait"
            }
            "crash" => {
                "echo ready > ../../ready; read -r release < ../../resume; echo late > ../out"
            }
            "pipefail" => "(exit 139) | cat",
            "signal" => "kill -TERM $$",
            "escaped" => "setsid sleep .25 >&- 2>&- & wait",
            _ => "trap '' TERM; (echo ready > ../../ready; sleep .35; echo late > ../out) & wait",
        };
        let script = format!("echo ${{API_KEY-clean}}; {body}");
        fs::write(src.join("top/run"), &script)?;
        let hash = sha(script.as_bytes());
        let mut p: crate::contract::Plan = serde_json::from_value(json!({
        "schema":1,"run_id":cause,"project_id":"filter","target":"dc","goals":[],"requested":[],"full_flow":[],"inventory":[],
        "baseline":{"schema":1,"revision":"r","root":src,"checker_sha256":"","scripts":{"top/run":hash}},
        "policy":{"schema":1,"project_id":"filter","host":host,"stages":["dc"],"limits":limits,"tools":tools,"allowed_changes":[]},
        "baseline_sha256":"b","policy_sha256":"p","checker_sha256":"","revision":"r","rule_version":1,"synthetic":false,"input_manifest":{},
        "stages":[{"id":"dc","tool":"dc","args":[],"script":"top/run","needs":[],"reads":[],"writes":["out"],"script_sha256":hash,"stage_sha256":"","location":host,"limits":limits,"checks":{}}]
        }))?;
        if cause == "prepared" {
            p.stages[0].limits.run_seconds = 1;
        }
        p.plan_sha256 = sha(&serde_json::to_vec(&p)?);
        if matches!(cause, "crash" | "completed") {
            // SAFETY: dedicated single-threaded test driver before opening SQLite.
            if let ForkResult::Parent { child } = unsafe { fork()? } {
                assert_eq!(
                    waitpid(child, None)?,
                    WaitStatus::Signaled(child, Signal::SIGKILL, false)
                );
                let mut recovered = Journal::open(&ctrl, cause)?;
                use crate::recovery::{recover_local, Decision};
                let entries = recovered.entries()?;
                assert_eq!(entries.len(), 1);
                let e = &entries[0];
                assert_eq!(recovered.pending()?.as_ref(), Some(&e.attempt));
                let mut changed = e.clone();
                changed.identity.as_mut().unwrap().boot_id.push('x');
                assert_eq!(recover_local(&changed, Duration::ZERO).0, Decision::Pending);
                if cause == "crash" {
                    assert_eq!(recover_local(e, Duration::ZERO).0, Decision::Observe);
                    fs::write(attempt_dir(&e.attempt)?.join("resume"), b"go\n")?;
                }
                loop {
                    let (decision, receipt) = recover_local(e, Duration::ZERO);
                    if decision == Decision::Observe {
                        thread::sleep(TICK);
                        continue;
                    }
                    assert_eq!(decision, Decision::Verify);
                    let r = receipt.unwrap();
                    assert_eq!(r.native_exit, Some(0));
                    assert_eq!(r.log_sha256, sha(b"clean\n"));
                    break;
                }
                recovered.record(&e.attempt, Event::VerifiedExit)?;
                drop(recovered);
                let mut reopened = Journal::open(&ctrl, cause)?;
                assert_eq!(reopened.pending()?, None);
                assert_eq!(reopened.entries()?.len(), 1);
                assert!(reopened.record(&e.attempt, Event::VerifiedExit).is_err());
                continue;
            }
        }
        let mut journal = Journal::open(&ctrl, cause)?;
        let a = journal.reserve(&p, "dc")?;
        let case = crate::workspace::prepare(&p, &a, &[])?;
        if cause == "prepared" {
            let rejected = start_checked(&a, &case, &mut journal, |_| {
                thread::sleep(Duration::from_millis(1100));
                Ok(())
            });
            assert!(rejected.is_err());
            assert!(journal.entries()?[0].identity.is_none());
            assert!(!case.root.parent().unwrap().join("tool.log").exists());
            journal.record(&a, Event::VerifiedNotStarted)?;
            continue;
        }
        if cause == "closed" {
            assert!(start_checked(&a, &case, &mut journal, |_| Err("revoked".into())).is_err());
            thread::sleep(TICK * 5);
            assert!(!case.root.parent().unwrap().join("tool.log").exists());
            assert_eq!(journal.pending()?, Some(a.clone()));
            assert!(journal.entries()?[0].identity.is_none());
            journal.record(&a, Event::VerifiedNotStarted)?;
            assert!(journal.pending()?.is_none());
            continue;
        }
        let ready = case.root.parent().unwrap().join("ready");
        nix::unistd::mkfifo(
            &ready,
            nix::sys::stat::Mode::S_IRUSR | nix::sys::stat::Mode::S_IWUSR,
        )?;
        if cause == "crash" {
            nix::unistd::mkfifo(
                &case.root.parent().unwrap().join("resume"),
                nix::sys::stat::Mode::S_IRUSR | nix::sys::stat::Mode::S_IWUSR,
            )?;
        }
        let mut job = start(&a, &case, &mut journal)?;
        if matches!(cause, "crash" | "completed") {
            assert_eq!(fs::read_to_string(&ready)?, "ready\n");
            if cause == "completed" {
                while !case.root.parent().unwrap().join("completion.json").exists() {
                    thread::sleep(TICK)
                }
            }
            nix::sys::signal::raise(Signal::SIGKILL)?;
            unreachable!()
        }
        if cause == "delayed" {
            assert_eq!(fs::read_to_string(&ready)?, "ready\n");
            let wrapper = Pid::from_raw(job.identity.pid);
            nix::sys::signal::kill(wrapper, Signal::SIGSTOP)?;
            assert_eq!(
                waitpid(wrapper, Some(W::WUNTRACED))?,
                WaitStatus::Stopped(wrapper, Signal::SIGSTOP)
            );
            journal.record(&a, Event::CancelRequested)?;
            let state = stop(&job, Duration::from_millis(40));
            thread::sleep(Duration::from_millis(220));
            nix::sys::signal::kill(wrapper, Signal::SIGCONT)?;
            let state = state?;
            assert!(matches!(state, Observation::Running));
            verify_cancelled(&job, &journal, state)?;
        }
        let cancel = matches!(cause, "SIGINT" | "SIGTERM" | "timeout" | "cancel");
        if cancel || matches!(cause, "reuse" | "frontend") {
            assert_eq!(fs::read_to_string(&ready)?, "ready\n");
            if cause == "reuse" {
                job.attempt.token.push('a');
                assert!(stop(&job, Duration::ZERO).is_err());
                job.attempt.token.pop();
                let original = job.identity.credential_ref.clone();
                job.identity.credential_ref.push('a');
                assert!(stop(&job, Duration::ZERO).is_err());
                job.identity.credential_ref = original;
                job.identity.start_ticks += 1;
                assert!(stop(&job, Duration::ZERO).is_err());
                job.identity.start_ticks -= 1;
            }
            if let Some(sig) = match cause {
                "SIGINT" => Some(Signal::SIGINT),
                "SIGTERM" => Some(Signal::SIGTERM),
                "frontend" => Some(Signal::SIGHUP),
                _ => None,
            } {
                nix::sys::signal::raise(sig)?;
                assert_eq!(interrupted.load(Ordering::SeqCst), cancel);
            }
            if cancel {
                journal.record(&a, Event::CancelRequested)?;
                let stale = case.root.parent().unwrap().join(".term.request.tmp");
                if cause == "cancel" {
                    fs::write(&stale, b"partial")?;
                    drop(journal);
                    journal = Journal::open(&ctrl, cause)?;
                    assert!(journal.entries()?.pop().unwrap().cancelled);
                }
                let state = stop(&job, Duration::from_millis(40))?;
                verify_cancelled(&job, &journal, state)?;
                if cause == "cancel" {
                    assert_eq!(fs::read(stale)?, b"partial");
                }
            }
            thread::sleep(Duration::from_millis(400));
            assert_eq!(case.root.join("out").exists(), !cancel);
        }
        if cause == "escaped" {
            thread::sleep(Duration::from_millis(50));
            journal.record(&a, Event::CancelRequested)?;
            assert!(matches!(stop(&job, Duration::ZERO)?, Observation::Running));
        }
        let receipt = loop {
            if let Observation::Finished(r) = observe(&job)? {
                break r;
            }
            thread::sleep(TICK)
        };
        assert_eq!(receipt.log_sha256, sha(b"clean\n"));
        if cause == "pipefail" {
            assert_eq!(receipt.native_exit, Some(139))
        }
        if cause == "signal" {
            assert_eq!(receipt.signal, Some(15))
        }
        if cancel || cause == "delayed" {
            assert!(!case.root.join("out").exists());
            assert_eq!(receipt.signal, Some(9))
        }
        journal.record(&a, Event::VerifiedExit)?;
    }
    Ok(())
}
