# Offline DFT knowledge pack design

## Status

Proposed design approved in conversation. This document is ready for user review before implementation planning.

## Context

DFT Harness currently ships a Skill, a small set of reference cards, and the read-only `dft_lookup` path. The host model may be an intranet model with weaker DFT knowledge. The Harness therefore needs a local knowledge layer that can supply dependable terminology, commands, methods, diagnostic steps, and source metadata while preserving the existing project and disclosure boundaries.

The selected approach is a Markdown knowledge pack with deterministic keyword search. The model remains responsible for deciding when it needs a knowledge lookup. The Harness reports whether a lookup happened and never presents a model recollection as a retrieved source.

## Goals

- Supply offline Tessent, DFT methodology, debug, and handoff knowledge.
- Make the knowledge readable and editable in ordinary Markdown.
- Keep Python 3.9, 3.10, and 3.11 support without a new runtime dependency.
- Return stable search results with source, version, scope, and evidence metadata.
- Preserve senior DFT investigation experience as ordered, falsifiable playbooks.
- Give Codex, Claude Code, Pi, CLI, and MCP the same search behavior.
- Preserve project disclosure, read-only MCP, and signoff boundaries.
- Make knowledge contributions reviewable through deterministic checks.

## Non-goals

- Building a vector database or embedding service in the first release.
- Bundling complete copyrighted Tessent manuals.
- Automatically learning from conversations or promoting model output into the pack.
- Executing Tessent, Questa, synthesis, simulation, or repair commands from knowledge search.
- Inferring project facts from a knowledge card.

## Knowledge pack layout

The built-in pack lives under `harness/skills/tessent-dft-assistant/references/`.

```text
references/
├── index.md
├── tessent/
│   ├── commands.md
│   ├── versions.md
│   ├── shell-basics.md
│   └── common-errors.md
├── methodology/
│   ├── scan.md
│   ├── atpg.md
│   ├── occ.md
│   ├── edt.md
│   ├── mbist.md
│   ├── ijtag.md
│   ├── ssn.md
│   └── multi-die.md
├── debug/
│   ├── drc.md
│   ├── waveform-x.md
│   ├── first-miscompare.md
│   ├── coverage.md
│   ├── chain-debug.md
│   └── debug-playbooks.md
└── handoff/
    ├── block-delivery.md
    ├── eco-recheck.md
    └── signoff-checklist.md
```

Each file contains one or more knowledge cards. Every card has a small metadata header and a human-readable body.

```markdown
---
id: tessent.drc.clock-load
title: C4 clock load check
domain: tessent
topic: drc
versions: 2025.4
design_types: flat,2.5d,3d
evidence: reviewed-engineering-note
status: reviewed
last_reviewed: 2026-12-19
---

# C4 clock load check

## Applicable context

## Check steps

## Expected observations

## Falsification conditions

## Common mistakes

## Source and review record
```

The first release uses comma-separated metadata values. A standard-library parser handles the header without adding a YAML dependency. `status` controls default visibility. `evidence` identifies the source class.

## Experience cards

The pack must capture practical DFT judgment, not just command syntax. Experience cards use the same Markdown format and add a decision sequence.

```markdown
---
id: debug.x.first-unknown
title: First unknown during scan capture
domain: debug
topic: waveform-x
versions: 2025.4
design_types: flat,2.5d,3d
evidence: site-reviewed
status: reviewed
---

# First unknown during scan capture

## Symptom

## Candidate causes

## First checks

## Expected observations

## How to falsify each candidate

## Evidence that remains insufficient

## Recheck and stop conditions
```

An experience card records the order of investigation, the reason for that order, common misleading observations, and the evidence needed to close a candidate. It does not convert a symptom into a guaranteed root cause. A real case must be anonymized and marked with its evidence class. A synthetic case remains explicitly synthetic.

## Source classes and status

Allowed source classes are `authored-engineering-note`, `vendor-locator`, `site-reviewed`, `synthetic-example`, and `user-local-document`.

Allowed card states are `draft`, `reviewed`, `deprecated`, and `conflict`.

The default search includes `reviewed` cards. `deprecated` cards remain available when a user asks for historical material. `draft` cards require an explicit maintainer flag. `conflict` cards remain visible with a conflict warning and cannot be the sole basis for a confident recommendation.

Official manuals may be registered locally with a filename, release, page range, and checksum. The release package carries locator metadata and authored summaries, while the user controls the licensed manual files.

## Retrieval behavior

`dft_agent.advice.reference` remains the public search implementation. It will recursively scan approved Markdown references, parse card metadata, and use deterministic scoring.

The score gives the highest weight to an exact title or card ID match. It then considers aliases, headings, metadata, and body terms. Chinese queries continue to use the current two-character tokenization. The alias table covers common terms such as DRC and C4, ATPG, OCC, EDT, MBIST, IJTAG, SSN, X, and first miscompare.

Each result contains the card ID, title, source file, line, domain, topic, versions, design types, evidence class, status, and a bounded text excerpt. Results are stable for the same pack and query. The default limit remains five.

Built-in references are searched by default. User manuals, company procedures, and project notes enter the search only through an explicit `--docs` or a bound project context. Directory-wide scanning remains disabled.

No-hit results return a structured knowledge gap. A version mismatch keeps the result visible and adds a version warning. The response never converts a missing card into a guessed Tessent command.

## Model and host behavior

The model chooses when to call `dft_lookup`. The Skill and MCP tool descriptions provide explicit triggers for command syntax, version differences, DRC explanations, DFT mechanism questions, waveform and mismatch debug methods, coverage anomalies, and uncertain conclusions.

When the model calls the tool, the answer must distinguish the retrieved knowledge card, current project evidence, and model inference. When the model does not call the tool, the Harness must not claim that a local source was consulted.

`dft_recommend` remains the engineering evidence entry point. It does not silently imply that knowledge search occurred. `dft_lookup` remains read-only and cannot change project scope, authorize a field, execute a command, or grant signoff.

The host panel and `dft doctor` expose the knowledge pack state, card count, pack revision, and validation status. They do not expose card contents automatically.

## CLI and MCP interfaces

The first release adds a small CLI group.

```text
dft knowledge check
dft knowledge list
dft knowledge search "Tessent C4 clock load"
```

`check` validates the built-in pack and exits nonzero on invalid cards. `list` reports domains, versions, statuses, and source classes. `search` uses the same search function as MCP and supports explicit local document roots.

The existing `dft_lookup` argument shape remains compatible. Its result gains metadata fields while retaining the existing bounded hit structure. A future richer schema can be introduced with a new schema number after compatibility review.

## Validation and tests

`dft knowledge check` validates unique IDs, required metadata, allowed values, required sections, source references, safe text, and release inclusion. It also requires experience cards to state candidate causes, first checks, falsification conditions, insufficient evidence, and stop conditions. It rejects credentials, absolute project paths, and raw log payloads in built-in cards.

Tests cover metadata parsing, recursive discovery, default status filtering, alias scoring, Chinese queries, deterministic ordering, version warnings, no-hit gaps, experience-card completeness, CLI and MCP result equivalence, and Python 3.9 compatibility. Existing project disclosure, MCP policy, and release tests remain unchanged in meaning.

## Rollout

The first implementation pass adds the knowledge validator, recursive card reader, shared search metadata, CLI commands, Skill guidance, host status reporting, and tests. It then adds reviewed cards in the four domains. Each card batch is independently reviewable and can be released without changing the MCP protocol.

Embedding, prebuilt indexes, and additional retrieval services remain future options. They can consume the same card metadata and preserve the `dft_lookup` contract.

## Design decisions requiring review

- Model-driven lookup is intentional. Weak models may occasionally omit a lookup, so the Skill includes explicit triggers and the host panel makes the capability visible.
- The built-in pack contains authored summaries and locators. Licensed manuals stay under user control.
- Knowledge results are advisory evidence. Engineering facts, authorization, execution, and signoff continue to come from their existing bounded paths.
