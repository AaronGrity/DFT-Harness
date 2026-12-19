# Offline DFT Knowledge Pack Implementation Plan

> **For agentic workers:** Implement task by task with independent review at each task boundary. Steps use checkbox syntax for tracking.

**Goal:** Add a reviewable offline Markdown knowledge pack that preserves Tessent knowledge, DFT methodology, and senior-engineer debug playbooks for weak intranet models.

**Architecture:** Add a small `advice.knowledge` module for card parsing, validation, and pack status. Extend the existing `advice.reference` search to discover approved Markdown cards recursively and return stable metadata. Reuse the existing `dft_lookup`, CLI, MCP, Skill, host panel, and doctor paths so the model can choose when to retrieve knowledge without adding a vector service or runtime dependency.

**Tech Stack:** Python 3.9 standard library, Markdown files with a simple key-value header, existing argparse CLI, existing MCP stdio server, unittest, and the current zipapp allowlist.

**Spec:** `docs/designs/2026-12-19-offline-dft-knowledge-pack-design.md`

## Global Constraints

- Knowledge retrieval remains offline and deterministic.
- Python 3.9, 3.10, and 3.11 remain supported without a new runtime dependency.
- The default search includes only `reviewed` built-in cards.
- User manuals and project documents enter search only through explicit `--docs` or an already bound project context.
- Knowledge search never executes EDA, changes project scope, authorizes fields, or grants signoff.
- Complete copyrighted Tessent manuals remain under user control and are not packaged.
- Existing `dft_lookup` arguments remain compatible.
- Built-in knowledge cards contain no secrets, absolute project paths, or raw logs.
- New product Python files must be listed in `harness/modules.txt`.
- New packaged references must be added to the explicit allowlist in `harness/build.py`.

## Review Focus

- Malformed headers, duplicate IDs, invalid states, and missing experience sections must fail `dft knowledge check` with an actionable error. Test in Task 1.
- Chinese terms, aliases, exact titles, and equal-score documents must return deterministic ordering without changing legacy hit fields. Test in Task 2.
- `draft`, `deprecated`, and `conflict` cards must follow their visibility rules and never silently become authoritative. Test in Tasks 1 and 2.
- Symlinked local documents and text containing credentials or absolute project paths must stay out of built-in results. Test in Tasks 1 and 2.
- Strict MCP disclosure and existing `dft_lookup` calls must retain their current authorization and response compatibility. Test in Task 5.

---

### Task 1: Add the knowledge card parser and validator

**Files:**
- Create: `harness/dft_agent/advice/knowledge.py`
- Test: `harness/tests/advice/test_knowledge.py`
- Modify: `harness/modules.txt`

**Interfaces:**
- Produces `parse_card(path: Path, source: str = "builtin") -> dict`.
- Produces `discover_cards(root: Path, statuses: tuple[str, ...] = ("reviewed",)) -> list[dict]`.
- Produces `validate_pack(root: Path, include_draft: bool = False) -> dict` with `ok`, `cards`, `errors`, and `counts` keys.
- Produces `pack_status(root: Path) -> dict` with `ok`, `card_count`, `reviewed_count`, `pack_revision`, and `errors` keys.

- [ ] **Step 1: Write failing parser tests**

Add tests for a valid card, missing required metadata, duplicate IDs, invalid `status`, invalid `evidence`, and a malformed header. Assert that valid parsing returns `id`, `title`, `metadata`, `body`, `sections`, `path`, and `source`.

```python
def test_parse_card_returns_metadata_and_sections(self):
    card = parse_card(self.write_card("good.md", VALID_CARD))
    self.assertEqual(card["id"], "debug.x.first-unknown")
    self.assertEqual(card["metadata"]["versions"], ["2025.4"])
    self.assertIn("Candidate causes", card["sections"])
```

- [ ] **Step 2: Run the focused test and verify failure**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_knowledge`. Expected result is an import or missing-interface failure.

- [ ] **Step 3: Implement the standard-library parser**

Use UTF-8 text, a bounded header between the first two `---` lines, comma-separated values for `versions` and `design_types`, and a section map based on `## ` headings. Reject duplicate metadata keys, missing required keys, invalid states, invalid source classes, empty IDs, and absolute paths in card text. Use the allowed values from the design spec.

- [ ] **Step 4: Add experience-card validation**

When `domain == "debug"` and the card declares a playbook topic, require the sections `Candidate causes`, `First checks`, `How to falsify each candidate`, `Evidence that remains insufficient`, and `Recheck and stop conditions`. Return all validation errors in `validate_pack` so contributors can fix a batch in one run.

- [ ] **Step 5: Run the focused tests and architecture check**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_knowledge` and then `make check`. Expected result is all new tests passing and the module count including `dft_agent/advice/knowledge.py`.

- [ ] **Step 6: Commit**

```bash
git add harness/dft_agent/advice/knowledge.py harness/tests/advice/test_knowledge.py harness/modules.txt
git commit -m "add offline knowledge card validation"
```

### Task 2: Extend deterministic reference discovery and scoring

**Files:**
- Modify: `harness/dft_agent/advice/reference.py`
- Test: `harness/tests/advice/test_agent.py`
- Test: `harness/tests/advice/test_knowledge.py`

**Interfaces:**
- Preserve `lookup(query, docs=None, limit=5) -> list[dict]`.
- Preserve legacy result keys `origin`, `source`, `line`, `page`, `title`, and `text`.
- Add `id`, `domain`, `topic`, `versions`, `design_types`, `evidence`, and `status` for built-in cards.
- Keep `documents(folder)` private and use `knowledge.discover_cards` for built-in Markdown discovery.

- [ ] **Step 1: Add failing search tests**

Add tests proving that a card outside the old hard-coded `commands`, `ssn`, and `stack` names is discovered, an exact card title ranks above a body-only match, Chinese aliases resolve, equal-score results are stable, and `draft` cards are hidden by default.

```python
def test_lookup_returns_card_metadata_and_keeps_legacy_fields(self):
    hit = lookup("C4 时钟负载")[0]
    self.assertEqual(hit["id"], "tessent.drc.clock-load")
    self.assertEqual(hit["status"], "reviewed")
    self.assertIn("source", hit)
    self.assertIn("text", hit)
```

- [ ] **Step 2: Run the focused tests and verify failure**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_agent tests.advice.test_knowledge`. Expected result is failure because the built-in search still uses the fixed three-file list and has no card metadata.

- [ ] **Step 3: Implement recursive built-in discovery**

Read all approved `.md` files below `SKILL/references`, skip `index.md` as a result document, parse cards through `knowledge.parse_card`, and keep the existing line-based fallback for legacy reference files without card headers. Use the explicit `statuses` tuple for card documents and default it to `("reviewed",)`. Continue to reject symlinks in explicit local document roots.

- [ ] **Step 4: Implement stable scoring and aliases**

Score exact title and ID matches above aliases, headings, metadata, and body terms. Add a constant alias map for `DRC/C4`, `ATPG`, `OCC`, `EDT`, `MBIST`, `IJTAG`, `SSN`, `X/unknown`, and `first miscompare`. Sort by descending score and source order to keep repeated calls deterministic.

- [ ] **Step 5: Preserve local document safety**

Keep local `--docs` documents separate from built-in cards, retain the existing bounded excerpt, and never include raw file contents outside the matching excerpt. Mark local results with `origin="local"` and do not allow them to alter built-in card status.

- [ ] **Step 6: Run focused and regression tests**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_agent tests.advice.test_knowledge` and `make test-smoke`. Expected result is all existing lookup behavior plus the new metadata and ordering contracts.

- [ ] **Step 7: Commit**

```bash
git add harness/dft_agent/advice/reference.py harness/tests/advice/test_agent.py harness/tests/advice/test_knowledge.py
git commit -m "index reviewed knowledge cards in local lookup"
```

### Task 3: Add the initial reviewed knowledge pack

**Files:**
- Create: `harness/skills/tessent-dft-assistant/references/index.md`
- Create: `harness/skills/tessent-dft-assistant/references/tessent/commands.md`
- Create: `harness/skills/tessent-dft-assistant/references/tessent/versions.md`
- Create: `harness/skills/tessent-dft-assistant/references/tessent/shell-basics.md`
- Create: `harness/skills/tessent-dft-assistant/references/tessent/common-errors.md`
- Create: `harness/skills/tessent-dft-assistant/references/methodology/scan.md`
- Create: `harness/skills/tessent-dft-assistant/references/methodology/atpg.md`
- Create: `harness/skills/tessent-dft-assistant/references/methodology/occ.md`
- Create: `harness/skills/tessent-dft-assistant/references/methodology/edt.md`
- Create: `harness/skills/tessent-dft-assistant/references/methodology/mbist.md`
- Create: `harness/skills/tessent-dft-assistant/references/methodology/ijtag.md`
- Create: `harness/skills/tessent-dft-assistant/references/methodology/ssn.md`
- Create: `harness/skills/tessent-dft-assistant/references/methodology/multi-die.md`
- Create: `harness/skills/tessent-dft-assistant/references/debug/drc.md`
- Create: `harness/skills/tessent-dft-assistant/references/debug/waveform-x.md`
- Create: `harness/skills/tessent-dft-assistant/references/debug/first-miscompare.md`
- Create: `harness/skills/tessent-dft-assistant/references/debug/coverage.md`
- Create: `harness/skills/tessent-dft-assistant/references/debug/chain-debug.md`
- Create: `harness/skills/tessent-dft-assistant/references/debug/debug-playbooks.md`
- Create: `harness/skills/tessent-dft-assistant/references/handoff/block-delivery.md`
- Create: `harness/skills/tessent-dft-assistant/references/handoff/eco-recheck.md`
- Create: `harness/skills/tessent-dft-assistant/references/handoff/signoff-checklist.md`
- Modify: `harness/build.py`
- Test: `harness/tests/architecture/test_layout.py`
- Test: `harness/tests/release/test_release.py`

**Interfaces:**
- Produces only `reviewed` authored cards, vendor locators, or clearly marked synthetic cards.
- Keeps every card compatible with `knowledge.parse_card` and the sections required by its topic.
- Adds every new reference file to the explicit build allowlist.

- [ ] **Step 1: Write packaging tests first**

Add a release test that builds the CLI package and asserts `references/index.md`, the four Tessent files, the eight methodology files, the six debug files, and the three handoff files are present. Add a layout test that rejects an unlisted reference file.

- [ ] **Step 2: Run the packaging tests and verify failure**

Run `cd harness && python3.9 -EsB -m unittest -v tests.architecture.test_layout tests.release.test_release`. Expected result is failure because the new files and allowlist entries do not exist.

- [ ] **Step 3: Write the authored knowledge cards**

Create cards for Tessent Shell basics, version-sensitive command usage, common DRC failures, Scan, ATPG, OCC, EDT, MBIST, IJTAG, SSN, multi-die access, DRC investigation, X propagation, first miscompare, coverage anomalies, chain debug, block delivery, ECO recheck, and signoff evidence. Each debug playbook must include candidate causes, ordered first checks, falsification conditions, insufficient evidence, and stop conditions. Do not include a fabricated project result or raw customer material.

- [ ] **Step 4: Add the explicit build allowlist**

Add each reference path to the `files +=` list in `harness/build.py`. Keep the list sorted within its domain and do not switch to recursive packaging.

- [ ] **Step 5: Run pack validation and release tests**

Run `cd harness && python3.9 -EsB -m unittest -v tests.architecture.test_layout tests.release.test_release` and `python3.9 -EsB agent.py knowledge check`. Expected result is the complete pack being included and all cards validating.

- [ ] **Step 6: Commit**

```bash
git add harness/skills/tessent-dft-assistant/references harness/build.py harness/tests/architecture/test_layout.py harness/tests/release/test_release.py
git commit -m "add reviewed DFT knowledge cards"
```

### Task 4: Add the knowledge CLI

**Files:**
- Create: `harness/dft_agent/cli/knowledge.py`
- Modify: `harness/dft_agent/cli/arguments.py`
- Modify: `harness/dft_agent/cli/main.py`
- Test: `harness/tests/advice/test_knowledge_cli.py`

**Interfaces:**
- `register(sub) -> None` adds `dft knowledge check`, `list`, and `search`.
- `command(args) -> dict` dispatches the three operations.
- `check` returns `ok`, `cards`, `counts`, and `errors`.
- `list` returns card metadata without card bodies.
- `search` returns `query`, `hits`, and `knowledge_gap` when no card matches.

- [ ] **Step 1: Write CLI contract tests**

Test `knowledge check`, `knowledge list`, and `knowledge search`. Test `--docs` with an explicit temporary folder, `--include-draft` visibility, no-hit `knowledge_gap`, and nonzero exit behavior for invalid packs.

```python
def test_search_returns_a_knowledge_gap_without_fabricating_a_hit(self):
    result = self.run_cli("knowledge", "search", "unknown-command-zz")
    self.assertEqual(result["hits"], [])
    self.assertTrue(result["knowledge_gap"])
```

- [ ] **Step 2: Run the CLI tests and verify failure**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_knowledge_cli`. Expected result is an unsupported action or missing parser failure.

- [ ] **Step 3: Implement the subcommand registration**

Register a `knowledge` parser with operations `check`, `list`, and `search`. Add `--docs` to all operations and `--include-draft` plus `--include-deprecated` to `list` and `search`. Keep the default output compatible with the main CLI JSON printer.

- [ ] **Step 4: Implement command dispatch**

Use `knowledge.validate_pack`, `knowledge.discover_cards`, and `reference.lookup`. Do not import project profiles or start EDA tools. Return only bounded metadata and excerpts.

- [ ] **Step 5: Run CLI and smoke tests**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_knowledge_cli tests.advice.test_agent` and `make test-smoke`. Expected result is a working offline command group with unchanged legacy `dft lookup` behavior.

- [ ] **Step 6: Commit**

```bash
git add harness/dft_agent/cli/knowledge.py harness/dft_agent/cli/arguments.py harness/dft_agent/cli/main.py harness/tests/advice/test_knowledge_cli.py
git commit -m "add knowledge pack CLI commands"
```

### Task 5: Integrate metadata into MCP and Skill guidance

**Files:**
- Modify: `harness/dft_agent/mcp/stdio.py`
- Modify: `harness/dft_agent/mcp/tools.py`
- Modify: `harness/skills/tessent-dft-assistant/SKILL.md`
- Test: `harness/tests/advice/test_agent.py`
- Test: `harness/tests/advice/test_policy.py`

**Interfaces:**
- Keep MCP tool name `dft_lookup` and argument `{ "query": string }`.
- Keep the strict authorization path unchanged.
- Expand the tool description with autonomous lookup triggers.
- Return `knowledge_gap` when the local lookup has no match.

- [ ] **Step 1: Add MCP compatibility tests**

Assert that an existing authorized `dft_lookup` call still works, new metadata is present, no-hit queries return `knowledge_gap`, and strict mode still rejects unapproved fields or tools.

- [ ] **Step 2: Run the MCP tests and verify failure**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_agent.Interfaces.test_mcp tests.advice.test_policy.Channels.test_stdio`. Expected result is failure only for the new metadata and no-hit assertions.

- [ ] **Step 3: Update the MCP description and response projection**

Describe when a model should call `dft_lookup`, preserve the bounded excerpt, and add only approved metadata fields to the existing response projection. Do not make `dft_lookup` execute a hidden model call or silently change project scope.

- [ ] **Step 4: Update Skill guidance**

Add the autonomous lookup triggers and the response distinction between knowledge-card content, project evidence, and model inference. State that failing to call the tool means the answer must not claim a local source was consulted.

- [ ] **Step 5: Run policy and full advice tests**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_agent tests.advice.test_policy` and verify all existing disclosure tests remain green.

- [ ] **Step 6: Commit**

```bash
git add harness/dft_agent/mcp/stdio.py harness/dft_agent/mcp/tools.py harness/skills/tessent-dft-assistant/SKILL.md harness/tests/advice/test_agent.py harness/tests/advice/test_policy.py
git commit -m "teach hosts when to retrieve DFT knowledge"
```

### Task 6: Show knowledge-pack status in host and doctor surfaces

**Files:**
- Modify: `harness/dft_agent/cli/host.py`
- Modify: `harness/dft_agent/cli/environment.py`
- Modify: `harness/dft_agent/cli/main.py`
- Test: `harness/tests/advice/test_host_setup.py`
- Test: `harness/tests/architecture/test_environment.py`

**Interfaces:**
- `dft host --json` gains a `knowledge` object containing pack status only.
- `dft doctor` gains a `knowledge` capability with validation status and card counts.
- The text panel reports the pack revision and reviewed-card count without printing card bodies.

- [ ] **Step 1: Add host and doctor contract tests**

Assert that a valid package reports `knowledge.ok`, a malformed card reports `knowledge.ok == false`, and the host panel never reports that a model consulted a card. Keep `runtime_verified` semantics unchanged.

- [ ] **Step 2: Run the focused tests and verify failure**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_host_setup tests.architecture.test_environment`. Expected result is missing `knowledge` fields.

- [ ] **Step 3: Add knowledge status to host inspection**

Call `knowledge.pack_status` from `host.inspect` and render a compact status row. Use only the installed pack root so the panel remains read-only.

- [ ] **Step 4: Add the doctor capability**

Add a `knowledge` capability that validates the built-in pack without contacting a model or EDA tool. Add `knowledge` explicitly to the doctor `--require` choices and the missing-required check. Keep the existing EDA `TOOLS` mapping focused on executable discovery.

- [ ] **Step 5: Run host, doctor, and release tests**

Run `cd harness && python3.9 -EsB -m unittest -v tests.advice.test_host_setup tests.architecture.test_environment tests.release.test_release`.

- [ ] **Step 6: Commit**

```bash
git add harness/dft_agent/cli/host.py harness/dft_agent/cli/environment.py harness/dft_agent/cli/main.py harness/tests/advice/test_host_setup.py harness/tests/architecture/test_environment.py
git commit -m "surface knowledge pack health in host tools"
```

### Task 7: Update public documentation and contributor workflow

**Files:**
- Modify: `README.md`
- Modify: `README.zh-CN.md`
- Modify: `CONTRIBUTING.md`
- Modify: `harness/HOSTS.md`
- Modify: `harness/QUICKSTART.md`
- Test: `harness/tests/architecture/test_maintenance.py`

**Interfaces:**
- Document `dft knowledge check`, `list`, and `search`.
- Document the model-driven lookup behavior and its explicit trigger list.
- Document how to author an experience card without packaging a complete manual or customer case.

- [ ] **Step 1: Add documentation-link tests**

Add assertions that every new command and knowledge workflow link points to an existing section or file. Keep the existing rule that generated documentation contains no hidden development-only paths.

- [ ] **Step 2: Update user documentation**

Explain that the model may call `dft_lookup` when it needs practical DFT knowledge. Show a safe search example and a no-hit response. State that knowledge cards are advisory and project evidence remains authoritative.

- [ ] **Step 3: Update contributor documentation**

Document the card header, required experience sections, source classes, review states, validation command, and the rule that real material must be anonymized.

- [ ] **Step 4: Run maintenance and documentation tests**

Run `cd harness && python3.9 -EsB -m unittest -v tests.architecture.test_maintenance` and `make check`.

- [ ] **Step 5: Commit**

```bash
git add README.md README.zh-CN.md CONTRIBUTING.md harness/HOSTS.md harness/QUICKSTART.md harness/tests/architecture/test_maintenance.py
git commit -m "document offline DFT knowledge workflow"
```

### Task 8: Build, package, and perform final verification

**Files:**
- Test: all existing tests under `harness/tests/`
- Verify: generated `build/console-knowledge/`

**Interfaces:**
- The source launcher and CLI-only console must expose the same knowledge commands.
- The packaged Skill and references must match the source tree.

- [ ] **Step 1: Run architecture and smoke checks**

Run `make check` and `make test-smoke`. Expected result is no dependency-cycle, manifest, or smoke regression.

- [ ] **Step 2: Run the complete Python suite**

Run `make test`. Expected result is all tests passing, with only the environment-dependent skips already accepted by the repository.

- [ ] **Step 3: Build the CLI-only console**

Run:

```bash
export RUSTUP_HOME=/projects/.dft-rust/rustup
export CARGO_HOME=/projects/.dft-rust/cargo
export TMPDIR=/projects/.dft-rust/tmp
export PATH=/projects/.dft-rust/cargo/bin:$PATH
make build-console CONSOLE=build/console-knowledge
```

Expected result is a successful `dft doctor`, a SHA256-verified package, and the new reference files in the zipapp.

- [ ] **Step 4: Run package smoke checks**

Run `build/console-knowledge/dft knowledge check`, `build/console-knowledge/dft knowledge search "C4 clock load"`, and `build/console-knowledge/dft doctor --require knowledge`. The first two must return valid JSON and the last must exit zero.

- [ ] **Step 5: Review final diff and commit**

Run `git diff --check`, `git status --short`, and `git log --oneline -12`. Confirm no customer paths, credentials, generated caches, or unlisted files entered the package.

```bash
git add .
git commit -m "complete offline DFT knowledge pack"
```

## Self-review checklist

- The spec's Markdown layout is implemented by Tasks 1 and 3.
- Deterministic search and metadata are implemented by Task 2.
- Model-selected lookup behavior is implemented by Task 5.
- Source governance and experience-card validation are implemented by Task 1.
- CLI, MCP, Skill, host, doctor, and packaging interfaces are covered by Tasks 4 through 7.
- Release and Python compatibility verification is covered by Task 8.
- No task adds an execution path or a model call.
- No unresolved placeholders or undefined interfaces remain in this plan.
