# DFT Harness

[简体中文](README.zh-CN.md) · [Quick start](#quick-start) · [MCP-first integration](#mcp-first-integration) · [Draft a flow](#draft-a-dft-flow) · [CLI & GUI](harness/CONSOLE.md) · [Offline knowledge](#offline-dft-knowledge) · [Architecture](ARCHITECTURE.md) · [Contribute](CONTRIBUTING.md)

**An AI agent harness for chip design-for-test (DFT) with Siemens Tessent.** Trace DRC violations to log lines, check ATPG coverage by fault model, and draft flows over SSH.

**Recommended first step is MCP-first integration.** Connect DFT Harness to the agent host you already use, such as Codex, Claude Code or Pi. The host provides the model and conversation. DFT Harness provides the Tessent DFT Skill, read-only MCP tools, offline knowledge cards and evidence boundary. Use the standalone CLI and GUI for local inspection and approval. The built-in API is a secondary path for explicitly authorized model requests. See the [host guide](harness/HOSTS.md) for an on-premises Qwen endpoint and client-specific checks.

All bundled examples, logs and waveforms are synthetic. They come from fixtures and small testbenches written for this repository. [Reproduce the examples](docs/development.md#示例来源与复验).

## A 120 ps reset pulse that edge sampling missed

A [synthetic C27 report](harness/integrations/wave-mcp/reset/synthetic.log#L5-L12) flags a possible glitch on `/gate/Y`. The signal reads `1` at both rising clock edges. Did a pulse reach the register?

![C27 overlap trace. The source drops for 120 ps between rising clock edges. Reset rises at 1045 ps and Q falls at 1053 ps.](docs/assets/c27-reset.svg)

**Yes, in the overlap trace.** Reset rises at 1045 ps and Q falls 8 ps later. The control trace shows no pulse in the same window. The DRC stays open for review.

> If this helped, **★ Star DFT Harness** on GitHub. [Share a case we missed](CONTRIBUTING.md#share-a-case) or [review a pull request](CONTRIBUTING.md#review-a-pull-request).

## Install

For Linux with Python 3.9+, install the core CLI from the checkout without pip, Rust, network access or root privileges.

```sh
./install.sh --offline
export PATH="$HOME/.local/bin:$PATH"
dft doctor
```

The interactive prompt summarizes local availability. Run `dft doctor --text` for setup hints. For scripts, `dft doctor --require ai --require tessent` returns JSON and exits 2 if a requested check fails. Choices are `ai tessent dc lc questa wave vcd csh pdf`.

Checks never contact models, start EDA tools or check out licenses. The AI check inspects the built-in client's `DFT_API_URL` and `DFT_API_MODEL`. Set `DFT_API_KEY` if authentication is required. Host agents configure their own models. Jobs use site-approved executables that may differ from PATH.

You can also run `./dft` directly from source. For a precompiled supervisor, use the Linux archive on the [releases page](https://github.com/AaronGrity/DFT-Harness/releases) when available. For raw waveforms, see [optional readers and offline installs](docs/development.md#安装与离线部署). The wheel supports `python -m pip install .` in a virtual environment.

## MCP-first integration

Start by adding DFT Harness as an MCP server to an existing agent client. A real project connection can expose the DFT Skill, `dft_lookup`, project-scoped read-only tools and the offline knowledge pack when those fields are approved. The host keeps control of the conversation, model, permissions and approval flow. You do not need to configure `DFT_API_URL` for this path. The synthetic smoke test below intentionally exposes only its fixed example tools.

From the DFT Harness checkout, create a new connection directory. The `--out` directory must not already exist. This first command uses the fixed synthetic case to verify client connectivity.

```sh
harness_root="$PWD"
host_dir="$(mktemp -d)/dft-agent"
"$harness_root/dft" connect --example --out "$host_dir"
cd "$host_dir"
"$harness_root/dft" host
```

Open this directory with the client you use and confirm the generated MCP entry before asking a DFT question.

| Client | Start in the generated directory | Confirm the MCP connection |
| --- | --- | --- |
| Codex | `codex` | `codex mcp list` or `/mcp` |
| Claude Code | `claude` | `claude mcp list` or `/mcp` |
| Pi | `pi` | `pi mcp list` |

The generated directory contains `.codex/config.toml`, `.mcp.json`, `.pi/mcp.json` and the DFT Skill files. Review the paths and disclosure policy before enabling the connection. For a real project, replace `--example` with `-p <project-profile> --root <design-root> --disclosure <approved-policy>` and choose a new `--out` directory. See [Connect an agent](#connect-an-agent) and the [host guide](harness/HOSTS.md) for the full project command, trust prompts and on-premises model setup.

## Quick start

Run these commands from the repository root on **Linux with Python 3.9+**. The demo uses the standard library and bundled synthetic data. No EDA license or design files are needed. The interactive prompts and most guides are in Simplified Chinese.

```sh
demo=harness/integrations/wave-mcp
./dft --plain -q C27 \
  --log "$demo/reset/synthetic.log"

./dft --plain --example flat \
  --view wave --select drc-overlap
./dft --plain --example flat \
  --view wave --select drc-control
```

The `--log` command reads the report. The two `--example` commands replay recorded observations from the same [testbench](harness/integrations/wave-mcp/reset/tb.sv) with different input timing.

| Trace | Reset pin (`/right/state/`) | Q at 1200 ps |
| --- | --- | --- |
| [Overlap](harness/integrations/wave-mcp/reset/overlap.vcd) | High from 1045 to 1165 ps | `0` |
| [Control](harness/integrations/wave-mcp/reset/control.vcd) | No pulse in the observed window | `1` |

To analyze raw VCD or FST files, follow the [waveform guide](harness/integrations/wave-mcp/DEBUG.md).

## What the harness checks

Each question links to a synthetic regression test you can run locally.

| Engineering question | What DFT Harness does |
| --- | --- |
| [Do five C4 violations mean five endpoints?](harness/tests/console/test_light_facts.py#L40-L51) | Groups findings by source and counts four distinct endpoints. The two largest groups share one endpoint and together reach three of the four. |
| [Is 94.25% the transition coverage?](harness/tests/console/test_light_prompt.py#L643-L652) | The interactive prompt sees a stuck-at report. It withholds the number for a transition query and returns it for stuck-at. |
| [Why did retargeting select the wrong instance?](harness/tests/advice/test_host_setup.py#L199-L240) | The MCP example points to evidence `E1`. The [path selector](harness/examples/tam.json#L16-L27) should be `2` but reads `1`. Start by checking the access path. |

The ATPG example uses interactive `dft`. The `--plain` view summarizes the report. For an indexed run, [check the stage and coverage denominator](harness/CONSOLE.md) before comparing results.

## Draft a DFT flow

Start with a top module, the input stage, test features and fault models. This example creates a new review directory outside the checkout.

```sh
review="$(mktemp -d)/review"
./dft flow build --top soc_top \
  --input rtl \
  --features mbist,edt,occ \
  --faults stuck,transition \
  --out "$review"
./dft flow check "$review" \
  --format json
```

Open `reports/architecture.md` in the review directory. The draft has **13 stages**. It flags IJTAG, scan and ATPG as inferred requirements for you to confirm, lists missing clocks and libraries, and separates stuck-at and transition ATPG and simulation steps.

`intact: true` means the generated files match their manifest. The draft still reports `executable: false` and `signoff_granted: false`. [Review the inputs and stage handoffs](harness/FLOW.md) before preparing a job.

## Work on your own design

Run `export PATH="$PWD:$PATH"` once from the checkout root. Switch to a design directory and run `dft`. Use `/quit` to exit. The agent starts in the caller's directory. Sample data loads only when you select it.

| Task and guide | Command with example paths |
| --- | --- |
| [Inspect a clock violation](harness/CONSOLE.md) | `dft --log logs/scan.log -q C4` |
| [Explore a design in the GUI](harness/CONSOLE.md) | `dft gui -p dft.project.json` |
| [Review a run against its plan](harness/FLOW.md) | `dft -p dft.project.json --index run.json` |
| [Trace an unknown value](harness/integrations/wave-mcp/XTRACE.md) | `dft trace-x --help` |
| [Diagnose a pattern mismatch](harness/integrations/wave-mcp/PATTERN.md) | `dft diagnose-pattern --help` |
| [Prepare a core handoff](harness/OWNER.md) | `dft owner --help` |

The project model covers flat and hierarchical chips, 2.5D chiplets and 3D stacks. The native GUI requires Tk and a display. For supported cases, you can locate the circuit in Tessent Visualizer or the signal in Questa SIM Wave after registering the session. See [supported versions and limits](harness/EDA.md).

## Connect an agent

`dft connect` writes Codex, Pi and Claude Code MCP configuration plus a [DFT Skill](harness/skills/tessent-dft-assistant/SKILL.md) into a new directory. Use the host agent as the primary model interface. Try the synthetic test access mechanism (TAM) case from the checkout root.

```sh
host_dir="$(mktemp -d)/dft-host"
./dft connect --example \
  --out "$host_dir"
printf '%s\n' "$host_dir"
```

Review `.codex/config.toml`, `.pi/mcp.json` and `.mcp.json` before enabling them. Open the generated directory with Codex, Pi or Claude Code, then confirm the DFT MCP server in that host. Once the [host is connected](harness/HOSTS.md), try this prompt.

The generated directory also contains a `DFT-HARNESS.md` capability panel, `AGENTS.md` for Codex and `CLAUDE.md` for Claude Code. Run `dft host` inside the directory to see the configured host connections, Skill, MCP tools and read-only boundary. The host session itself still needs confirmation in Codex, Pi or Claude Code.

| Host | Start from the generated directory | Check the DFT MCP server |
| --- | --- | --- |
| Codex | `codex` | `codex mcp list` or `/mcp` |
| Pi | `pi` | `pi mcp list` |
| Claude Code | `claude` | `claude mcp list` or `/mcp` |

> Use `dft_recommend` to investigate `TAM retarget FIR_2`. Cite the evidence and tell me what to check first.

The expected finding is `E1` on path `p2`. Check the selection register update before investigating the core patterns.

For a real design, supply a project profile and an approved disclosure policy. The policy limits which fields the MCP server can return. The host’s own tools have separate permissions. Do not commit a generated connection directory that contains site-specific paths or authorization material.

## Offline DFT knowledge

The built-in pack contains reviewed, version-labelled engineering cards for Tessent Shell, Scan, ATPG, OCC, EDT, MBIST, IJTAG, SSN, multi-die access, DRC, waveform X, first miscompare, coverage, chain debug and signoff. Cards provide checks, evidence boundaries and stop conditions. Project evidence remains authoritative.

```sh
./dft knowledge check
./dft knowledge list
./dft knowledge search "C4 clock load"
```

When an agent host has `dft_lookup`, the model should call it for version-sensitive Tessent semantics, DRC/C4, waveform X, first miscompare, ATPG or coverage, MBIST, IJTAG/SSN, multi-die access, ECO recheck and handoff/signoff questions. A result is a knowledge-card citation. It is not a project observation or a signoff decision. A no-hit response contains `knowledge_gap`, which marks a missing local reference and must not be filled with an invented command.

The [knowledge-pack design](docs/designs/2026-12-19-offline-dft-knowledge-pack-design.md) and [implementation plan](docs/plans/2026-12-19-offline-dft-knowledge-pack.md) describe the review and packaging contracts.

## Build and verify

Run `./dft doctor` to inspect the installation, `make test-smoke` for broad offline checks, and `make test-closed-loop` to exercise the planning-to-Debug-Case lifecycle. The closed-loop test uses synthetic files and does not invoke EDA. A source checkout reports `pair_compatible: false` until you build a matching Rust supervisor. Planning and log inspection work directly from source.

[Build and upgrade](docs/development.md) · [Code map](ARCHITECTURE.md) · [Terminology](GLOSSARY.md) · [Validation scope](harness/VALIDATION.md)

## Help improve the next release

**Join us as a reviewer.** Pick an [open pull request](https://github.com/AaronGrity/DFT-Harness/pulls) and check one claim you know well. Did the fix catch the reset pulse and leave the control trace unchanged? A comment in English or Chinese is enough. See [how to review](CONTRIBUTING.md#review-a-pull-request) or [volunteer for future reviews](https://github.com/AaronGrity/DFT-Harness/issues/new?template=03-reviewer.yml).

Found a log format we misread, a missed waveform transition or a missing flow dependency? [Share a synthetic case](CONTRIBUTING.md#share-a-case) in English or Chinese. If someone has already reported it, add a counterexample or try the fix and report the result. Sharing internal changes is voluntary.

## License

DFT Harness is open source under the [Apache License, Version 2.0](LICENSE) (Apache-2.0). You can use, modify and distribute it, including for commercial purposes.

When redistributing the software, include the license, retain applicable notices and prominently mark files you changed. See [third-party notices](THIRD_PARTY_NOTICES.txt) for the bundled font and Rust dependencies.

DFT Harness is an independent project. Your site supplies commercial EDA tools and licenses. Job execution requires separate approval. Engineering signoff stays with the project team.

### Unified debug entry point

`dft debug` reads the log first, then coordinates DRC, pattern mismatch, C27, and X-propagation investigations from the evidence supplied by the engineer. It never starts an EDA tool, edits a design, or approves a repair.

```sh
./dft debug path/to/run.log --format text
./dft debug path/to/run.log --x-case case.json \\
  --netlist inserted.v --wave capture.fst --out debug-session.json
```

The session report contains bounded log evidence, investigation status, limitations, and next actions. Without a waveform it does not infer the historical onset of X.

Keep the same-run `.exit` file beside the log. When `exit=0` and the log contains `check_design_rules` followed by a normal `exit`, the session is `REVIEW` and shows that it is ready for human review. This still is not stage signoff. Check the DRC report, TSDB deliverables and project acceptance conditions before advancing.

To request an AI review, first create a local preview. This step does not contact the model:

```sh
./dft debug path/to/run.log --question 'Analyze the first failure using the evidence' --format text
```

Sending requires an approved disclosure policy and an exact preview digest:

```sh
./dft debug path/to/run.log \\
  --question 'Analyze the first failure using the evidence' \\
  --disclosure policy.json --project-id chip-a \\
  --send --preview-sha256 PREVIEW_SHA256
```

### Link debugging, repair and regression with a Debug Case

When one issue must be followed from the first error through regression, create an immutable manifest. It stores bounded evidence and SHA-256 digests. It does not grant approval or turn model output into an executable command.

```sh
./dft debug path/to/run.log --session --case-out case.json
# Bind the structured review and frozen plan first.
./dft case link case.json --kind advice --file structured-advice.json --out case-advice.json
./dft plan -p project.json --stage gate.verify --debug-case case-advice.json \\
  --baseline baseline.json --policy policy.json --run-id run1 --out frozen-plan.json
./dft case link case-advice.json --kind plan --file frozen-plan.json --out case-plan.json

# After the first run fails, link the candidate repair, run and verification.
./dft propose --plan frozen-plan.json --advice structured-advice.json \\
  --debug-case case-advice.json > candidate.json
./dft case link case-plan.json --kind proposal --file candidate.json --out case-proposal.json
./dft case link case-proposal.json --kind run --file run/published.json --out case-run.json
./dft case link case-run.json --kind verification --file verify.json --out case-final.json
./dft case link case-final.json --kind signoff --file signoff.json --out case-signed.json
./dft case show case-signed.json
```

`dft suggest --task debug --debug-case case.json` can produce a structured suggestion from the same bounded evidence. `propose --debug-case case-advice.json` checks that the advice file belongs to the case. `plan --debug-case case-advice.json` requires an advice link and writes the case digest into the frozen plan. The Rust supervisor reads only its existing strict execution fields and ignores the Debug Case contents.

The model output from `dft debug --question` is an evidence review and does not create an executable candidate by default. A candidate still comes from a cited structured suggestion and engineer review. A plan can be linked only when it pins the parent case digest.

Example structured suggestion request

```sh
./dft suggest 'Propose the smallest repair candidate' -p project.json --task debug \\
  --release R1 --object top --assembly chip --debug-case case.json \\
  --disclosure policy.json --send --preview-sha256 PREVIEW_SHA256
```
