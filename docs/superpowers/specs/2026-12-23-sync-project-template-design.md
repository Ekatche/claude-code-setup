# Reusable project template for HubSpot ↔ ERP synchronizations — design

> Superseded on 2026-12-23 by the simple design: `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md`.

Date: 2026-12-23. Status: approved by the owner (2026-12-23).

## 1. Intent and why

When a client signs a synchronization project between HubSpot and an ERP or
another business application, the project must start in hours, not days, and
the first flow must be developed on rails that already exist.

Today each project starts from a copy of the previous one or from nothing. A
read-only review of the agency's existing synchronization projects (about
twenty, in Python and TypeScript) showed the cost of that:

- The HubSpot client was rewritten in almost every project, with rate limits
  and retries handled differently each time.
- No project has one versioned file that declares its flows and their
  frequencies. Schedules live in a hosting dashboard, an orchestrator UI, a
  server crontab or the code.
- Field mappings exist in four forms: spreadsheet, YAML, tables in code, and a
  declarative schema with a per-field owner. Hand-copied mapping documents
  drift from the code.
- A shared framework was tried before. Its copies diverged between clients,
  its mapping transforms were evaluated as code, its schedules were not
  versioned, and real client cases ended in long custom blocks.
- The good bricks exist but are scattered: a Docker stack with health checks,
  a HubSpot project app with sandbox and production profiles, an idempotent
  property-setup script, a file transport with a local adapter, a watermark
  written only after success.
- The setup repository already has skills and agents for synchronization work
  (`sync-new-usecase`, `sync-new-port`, `sync-audit`, `sync-ship`,
  `sync-debug`, `sync-new-specialist`, `cartographie`, the `sync-*` agents and
  the ERP specialists). They all assume a project that is already structured.
  Nothing creates the project.

This design adds what is missing: a project template, the contracts it rests
on, a copied Python kit, a Docker stack, a HubSpot app template, a
documentation tree, agent instructions, and the skills that drive all of it.

## 2. Goals, non-goals, anti-goals

Goals:

1. One command of a skill creates a runnable project: `docker compose up`
   starts it, its tests pass, an example flow runs in dry-run against local
   simulators, with no client system reachable.
2. Flows, frequencies and mappings are declared in versioned files, validated
   by schema, and are the single source for generated documentation.
3. The transports seen in past projects are covered by ports with adapters:
   SFTP and files (CSV, XML), REST, SOAP, SQL. A new transport is one adapter
   behind an existing port.
4. The HubSpot app (scopes, webhooks, sandbox and production accounts) is
   versioned in the project and checked against what the flows need.
5. An agent that opens the project finds short instructions, the rules that
   recur in past projects, and skills for the recurring jobs: kick-off, new
   flow, mapping change, HubSpot app.
6. The template is tested in the setup repository's CI, so it cannot rot
   silently.
7. An agent working in the project stays on the synchronization. Historical
   catch-up and data cleaning belong to another team of the agency: they are
   handed over, never coded in the project.

Non-goals:

- No shared Python package and no shared engine image. The kit is copied.
- No deployment automation. The stack is a Docker image and a compose file;
  where it runs (container platform, VM) is decided per project.
- No TypeScript kit. The contracts are language-neutral, so one can be added
  later.
- No migration of existing client projects.
- No public (OAuth, marketplace) HubSpot app.
- No automatic merge of kit upgrades into a project.
- No user interface.

Anti-goals (the result fails if any of these is true, even if it works):

- A mapping file needs `eval`, or grows into a programming language.
- A schedule exists outside git.
- Documentation of mappings or frequencies is copied by hand.
- The template only passes on its author's machine.
- A client name, client data, a portal id or a hostname appears in the setup
  repository (it is public).
- The kit swallows an error, logs a payload or a header, or writes to HubSpot
  without an explicit apply.
- A script that repairs, deduplicates or backfills data lands in a
  synchronization project.

## 3. Constraints

- The setup repository is public and checked by `scrub-check.sh`. Every file
  of the template is generic. Examples use a fictitious ERP.
- Repository rules apply to the template code: source file ≤ 300 lines
  (hard cap 500), function ≤ 50 lines, three layers (declarative schemas, pure
  logic, I/O adapters), validation at the boundaries, fail closed, no dead
  code, typed code.
- Skills live in `claude/skill-sources/<name>/` and serve both Claude Code and
  Antigravity. New skills and agents are wired into the existing tests,
  `claude/freshness.json`, `claude/CONTEXT.md` and `README.md`.
- A skill is created or changed with the repository's skill loop: a failing
  baseline first, then evals. This has a token cost per skill.
- HubSpot facts below were read in the official documentation on 2026-12-23.
  They go into the freshness register with their source URLs.

HubSpot facts the design depends on:

| Fact | Source |
|---|---|
| Legacy private apps can no longer be created (2026-09-28 for accounts created from that date, 2026-10-26 for all). Existing ones keep working. | developers.hubspot.com/changelog/legacy-private-app-creation-sunset |
| Two static-token options remain: a service key (REST only, no webhooks) and a project app with `distribution: private` and `auth.type: static`. | docs/apps/developer-platform/build-apps/authentication |
| A static-auth app declares `requiredScopes` only. A scope change needs a reinstall. The token is read in the app's Distribution tab. | docs/apps/developer-platform/build-apps/app-configuration |
| Project layout: `hsproject.json`, `src/app/app-hsmeta.json`, `src/app/webhooks/*-hsmeta.json`; profiles in `src/hsprofile.<name>.json`. Current `platformVersion`: `2026.09`. | docs/developer-tooling/platform/versioning |
| Webhook signature v3: HMAC-SHA256 of method + URI + body + timestamp with the client secret; reject after 5 minutes. | docs/apps/developer-platform/build-apps/authentication/request-validation |
| Limits for a private app: 100 requests per 10 s (Free, Starter) or 190 (Professional, Enterprise); Search 5 requests per second; object batches of 100. | docs/developer-tooling/platform/usage-guidelines |
| Batch upsert takes a unique-value `idProperty`. Result order is not documented: match results by key value. | docs/api-reference/latest/crm/using-object-apis |

## 4. Approaches

Three ways to make project start fast were considered.

1. **Contracts, template and a copied kit (chosen).** The setup repository
   fixes language-neutral contracts and ships a template. The generic Python
   code (the kit) is copied into each project with a version file. The project
   owns its code. Trade-off: a kit fix does not propagate by itself; a drift
   command shows the gap.
2. **Shared versioned Python package.** A fix reaches every project and the
   HubSpot client is written once. Trade-off: a private registry, release
   discipline, and every unusual client case needs a package change before
   delivery. Judged premature: the first projects will reshape the kit.
3. **Engine as a Docker image, projects as configuration.** Fastest start once
   mature. Trade-off: a product to maintain, and the path the earlier internal
   framework took before client cases outgrew its mapping language.

The owner chose approach 1, with Python as the language of the kit. Because
the kit stays in its own folder, moving to approach 2 later does not require
restructuring a project.

## 5. Design

### 5.1 What the setup repository gains

```
claude/skill-sources/
  sync-new-project/       SKILL.md, scripts/scaffold.py, scripts/kit_diff.py, template/, evals/
  sync-kickoff/           SKILL.md, references/ (document templates), evals/
  sync-new-flow/          SKILL.md, evals/
  sync-mapping-change/    SKILL.md, evals/
  sync-hubspot-app/       SKILL.md, references/, evals/
tests/test-sync-template.py
```

Existing `claude/agents/sync-code-reviewer.md` is updated (instead of adding a
third read-only sync agent) to cover contract and mapping compliance, ADRs,
and the scope boundary of 5.10.

Existing `sync-new-usecase`, `sync-new-port`, `sync-audit`, `sync-ship` and
`sync-debug` are updated to the paths of the template (such as
`docs/exploitation/RUNBOOK.md` and `src/<package>/application/use_cases/`).
`cartographie` (including `scripts/check_map.py`) is updated too: see 5.8.

### 5.2 The generated project

```
<project>/
  flows.yaml                 registry of flows: direction, trigger, frequency, lock
  mappings/<flow-id>.yaml    one mapping file per flow
  contracts/                 JSON Schemas of the two formats above
  kit/                       copied generic code, KIT_VERSION, MANIFEST.json
  src/<package>/
    domain/                  pure rules and client-specific named transforms
    application/             ports/, use_cases/
    infrastructure/          adapters to the client's ERP
    entrypoints/             composition root
  hubspot-app/               hsproject.json, src/app/app-hsmeta.json, webhooks, profile examples
  docker/                    Dockerfile, compose.yaml, compose.dev.yaml
  tests/                     domain tests, in-memory fakes, contract tests
  docs/                      see 5.8
  .claude/                   project hook, agent routing block
  AGENTS.md, CLAUDE.md, Makefile, pyproject.toml, .env.example, .gitlab-ci.yml
```

The layers under `src/` are the ones the existing `sync-*` skills and agents
already assume. `kit/` holds only code that is the same in every project.
Client rules never go into `kit/`.

### 5.3 Contract: `flows.yaml`

One entry per flow. Sketch (the schema in `contracts/` is the reference):

```yaml
version: 1
flows:
  - id: erp-companies-to-hubspot
    direction: erp_to_hubspot            # or hubspot_to_erp
    mapping: mappings/erp-companies-to-hubspot.yaml
    source: {transport: sftp, format: csv, pattern: "incoming/companies_*.csv"}
    trigger: {type: schedule, cron: "*/15 8-18 * * 1-5", timezone: Europe/Paris}
    window: {overlap: 5m, max: 7d}
    operations: [create, update]         # what the flow may do on the target
    enabled: true
    lock: true
    after: []                            # flows that must have succeeded first
    on_row_error: dead_letter
```

`trigger.type` is `schedule`, `webhook` or `manual`. Every flow, whatever its
trigger, can be run by hand from the command line.

Dependencies (`after`). To keep `kit/scheduler` simple, `after` has two
explicit modes: without its own cron, the flow runs chained immediately after
its upstream flow(s) succeed; when combined with a cron, `after` acts as a
precondition that skips the scheduled tick unless each listed upstream flow's
latest run succeeded within a configured freshness window.

Write-back target. A flow may declare `write_back` in its mapping only when
its source transport supports writes or an explicit `write_back_target` is
declared in `flows.yaml`. Read-only file sources without a `write_back_target`
fail contract validation.

Row errors and abort threshold. `on_row_error: dead_letter` isolates bad
rows, guarded by a systemic-failure abort threshold (reject ratio or
consecutive-error cap). Crossing that threshold aborts the run without
advancing the cursor, so a schema change or API outage cannot dead-letter an
entire batch and advance past it.

Operations. A flow creates and updates records on its target (an upsert on the
reconciliation key), or only one of the two when `operations` says so. The
generic runner never deletes or archives: a deletion is a use case written in
the project after its ADR.

Write mode. A run writes only when the deployment's environment sets the write
mode to apply; the default is dry-run, which does everything except the write
and reports what it would have written. Production gets apply by a deliberate
change of its environment, never by a default. A manual run needs the same
environment permission plus an explicit apply switch. `enabled: false` keeps a
flow declared but never started by the scheduler.

### 5.4 Contract: mapping file

```yaml
version: 1
flow: erp-companies-to-hubspot
object: {hubspot: companies, erp: customer}
key: {hubspot: erp_customer_id, erp: customer_code}   # reconciliation key, unique in HubSpot
write_back: {erp: hubspot_id}    # optional: requires writable source or write_back_target in flows.yaml
fields:
  - hubspot: name
    erp: company_name
    owner: erp                 # the system whose value wins
    write: always              # or if_empty: never replace a value already there
    required: true
    transforms: [trim]
  - hubspot: country
    erp: country_code
    owner: erp
    map: {FR: France, BE: Belgium}
    on_unmapped: reject_row    # or skip_field, default
associations: []
```

- One `mappings/<flow-id>.yaml` per flow. When several flows share the same
  object (`object.hubspot` / `object.erp`), `kit/contracts` enforces
  cross-flow validation: reconciliation `key` must match, per-field `owner`
  cannot conflict between opposite directions, value `map` tables must stay
  consistent, and `write_back` must be valid for the flow's transports.
- `transforms` are names looked up in a registry of pure functions: generic
  ones in the kit, client ones in `src/<package>/domain/`. No expression is
  evaluated.
- What a mapping file cannot say (joins, chained calls, creating a parent
  record first) is written as a use case in `application/`, not squeezed into
  the file.
- Ownership rule. A field is written only from its owner to the other system.
  An edit made on the non-owner side is never propagated back, and is replaced
  the next time the owner's record is synchronized. `write: if_empty` is the
  one softer mode and requires a `read -> diff -> write` path in `kit/runner`
  (reading existing target properties first so populated fields are omitted,
  never sending `""` involuntarily). There is no "last write wins": it needs
  trustworthy timestamps on both sides, which past projects did not have. A
  project that needs another rule writes an ADR and a use case.
- A stored hash of the last written values stops an echo between the two
  directions: stored in `kit/state`, it is shared across opposite-direction
  flows for the same object and reconciliation key, and computed over the
  canonicalized mapped fields (never the raw payload). A change that only
  reflects the kit's own last write is skipped.
- When a flow creates a record in the ERP, the id the ERP returns is written
  back to HubSpot in the key property, and the reverse when `write_back` says
  so (and the target transport permits writes). Without it the next run would
  create a duplicate.

### 5.5 The kit

Modules, each small and typed:

| Module | Responsibility |
|---|---|
| `kit/contracts` | load and validate `flows.yaml` and mapping files against the schemas, enforce cross-flow consistency across bidirectional flows (matching key, non-conflicting owners, consistent value maps), and check `write_back` transport feasibility |
| `kit/mapping` | apply a mapping to a record: transforms, value maps, required fields, per-row errors |
| `kit/hubspot` | HTTP client: rate limiting from response headers where present plus explicit client-side throttling for Search (which returns no rate-limit headers), retry on 429 and 5xx with `Retry-After`, batches of 100 with failure isolation (split/fallback on HTTP `400`/`409` uniqueness conflicts so one bad record does not block the other 99), upsert by unique property with results matched by key, merge detection (`hs_merged_object_ids` / returned id ≠ requested id), associations, webhook signature check, and token portal-ID verification before writes (endpoint and scope requirements checked against current HubSpot docs) |
| `kit/transports` | ports and adapters: SFTP and local files (atomic write, archive, hash of processed files), REST, SOAP, SQL |
| `kit/state` | state store behind a port (Postgres alone by default; Redis optional via ADR for high-burst or multi-worker setups): cursors written after success, run journal, dead letters with replay, distributed Postgres locks with TTL/lease (safe across `scheduler`, `webhook` and manual CLI containers), shared echo hashes, SQL migrations in `kit/state/migrations/` |
| `kit/runner` | run one flow: window, read, map, `read -> diff -> write` for `write: if_empty` and diffing (never clearing fields with `""` unintentionally), write, systemic-error abort threshold before advancing cursors, record; dry-run by default |
| `kit/scheduler` | start flows from the triggers in `flows.yaml`, and drain debounced webhook events under the distributed Postgres lock (coalescing rather than dropping events when the lock is held) |
| `kit/webhook` | asynchronous HTTP receiver for HubSpot webhooks: verify signature v3, persist and deduplicate event ids in Postgres, and return `200 OK` immediately so retries do not cascade; execution happens in the background worker/scheduler after debounce |
| `kit/hubspot_app` | derive the scopes the flows need (including `read` scopes for `write: if_empty` / diff-reads on `erp_to_hubspot` flows, `write` scopes for `write_back` on `hubspot_to_erp` flows, and any scope required by the portal-ID check) and compare with `app-hsmeta.json`; create or check properties from the mapping files, idempotent, with a plan mode |
| `kit/docs` | generate the mapping and frequency tables of `docs/`; a check mode fails when they are stale |
| `kit/observability` | structured logs with redaction; no payload, no header |

One command-line entry exposes: validate, run a flow, start the scheduler,
replay a dead letter, check scopes, plan or apply properties, generate or
check docs.

Reading HubSpot for a `hubspot_to_erp` flow is done by polling: a search on
the last-modified date (`lastmodifieddate` for contacts, `hs_lastmodifieddate`
for other objects) from the flow's cursor, inside the Search limits (5
requests per second throttled client-side, 10,000 results per query, so a
large window is split). The webhook receiver is the optional real-time path
for the same flows.

Dead letters hold no record content. A dead letter stores the flow, the
reconciliation key, the error and a pointer to the source (archived file name
and line, or the source record id). A replay reads the record again from the
archived file or from the source system. Archived files are kept for a
retention period set per project, so the state store never holds personal
data. When an archive passes its retention window, dead letters pointing to it
transition to an `expired` state; API or webhook records with a missing key or
a deleted/overwritten source cannot be replayed from source and remain
terminal with their reason code.

`kit/state` sits behind a port. Postgres alone is the default because HubSpot
API throughput (not state storage) is the bottleneck for standard projects; a
project with massive webhook bursts or multi-worker shared rate limiting can
add a Redis adapter behind the port via an ADR without changing the rest of
the kit.

`KIT_VERSION` and `MANIFEST.json` (a hash per kit file) are written at
scaffold time. `kit_diff.py` reports the kit files changed locally and the
ones changed in the setup repository since that version.

### 5.6 Docker stack

- `compose.yaml`: `scheduler`, `db` (Postgres, the state store), and `webhook`
  behind an optional profile. Health checks on each. The same Python version
  in the image and in CI.
- `compose.dev.yaml`: adds an SFTP server and an HTTP stub that plays the ERP,
  with fixture files, so a flow runs end to end with no client access.
- HubSpot has no local stand-in: tests use an in-memory fake of the kit's
  HubSpot port; real calls go to a sandbox or developer test account.

### 5.7 HubSpot app

- `hubspot-app/` is a developer-platform project: private distribution, static
  auth, `requiredScopes` only, `platformVersion` pinned.
- The scope check derives the needed scopes from the objects and directions in
  `flows.yaml` and the mapping files, and fails when `app-hsmeta.json` misses
  one or grants one that nothing uses.
- Profiles separate the sandbox and production accounts. Account ids stay out
  of git: the profile files are examples, the real ones are ignored.
- `docs/exploitation/hubspot-app.md` gives the procedure: upload, install,
  read the token into the secret store, reinstall after a scope change,
  rotation.
- A service key is documented as the alternative for a project with no
  webhook. The project app is the default because its scopes are versioned.

### 5.8 Documentation tree (approved by the owner)

```
docs/
  README.md          index: who reads what, in which order
  CARTOGRAPHIE.md    map of systems and flows (cartographie skill, PDF export)
  ARCHITECTURE.md    layers and ports (added: the sync skills update it)
  cadrage/           client sources (never edited), cadrage.md, a-trancher.md, plan-dev.md
  flux/              one sheet per flow: F01-<name>.md
  mapping/           field tables GENERATED from the mapping files
  adrs/              decisions
  exploitation/      RUNBOOK.md, deployment, hubspot-app.md, token rotation,
                     donnees-a-transmettre.md (handover to the data team)
  client/            what is handed to the client
  micro/             work plans
```

Generated blocks sit between markers, so a flow sheet keeps its hand-written
part. CI fails when a generated block is stale.

The `cartographie` skill writes mapping tables and synchronization rules into
`CARTOGRAPHIE.md` today. In a project that has `flows.yaml` and `mappings/`,
that would be a second hand-written copy. The skill gains a rule: in such a
project the map keeps its diagrams and its reading guide, and links to
`docs/mapping/` and to the generated frequency table for the detail.
`scripts/check_map.py` (and `tests/test-cartographie-scripts.py`) are updated
alongside `cartographie/SKILL.md` so those links pass the map check.

`docs/adrs/` starts with seven proposed ADRs to settle at kick-off, because
past projects decided them late or never: reconciliation key, source of truth
per field, direction and scope, frequencies and windows, error handling and
dead letters, deletion and archival, initial state of the data and boundary
with the data team.

### 5.9 Agent instructions, skills, guard

- `AGENTS.md` is the single instruction file; `CLAUDE.md` imports it. Sections:
  context, commands, architecture, non-negotiable rules, documents to read
  before coding, agent routing block (written by the existing `router.py`).
- Non-negotiable rules, taken from what recurs in past projects: no write
  without an explicit apply; dry-run first; no secret, payload or personal data
  in logs or git; one decision, one ADR; cursor written after success; mapping
  changed only through its file; synchronization only, no data repair (5.10).
- Primary enforcement of the production write guard lives in the kit CLI
  itself: environment write-mode permission, an explicit apply flag, and the
  token portal-ID check against the configured environment.
- A `.claude/` project hook adds defense in depth by refusing an apply against
  the production profile started by Claude Code without the user's
  confirmation; it does not cover Antigravity (`agy`) or direct shell runs,
  which is why the CLI enforces the guard directly.

Skills, in the order a project uses them:

| Skill | When | Produces |
|---|---|---|
| `sync-kickoff` | the client signed; contract and kick-off material are at hand | `docs/cadrage/`, proposed ADRs filled with what the sources say, open questions, the split between synchronization work and data-team work |
| `sync-new-project` | the scoping is readable | the project from the template, checks green |
| `sync-hubspot-app` | accounts are known | app uploaded and installed, scopes checked, properties planned |
| `sync-new-flow` | each flow | `flows.yaml` entry, mapping file, flow sheet, then hands over to `sync-new-usecase` |
| `sync-mapping-change` | a field is added or changed | mapping file, properties plan, regenerated docs, test |

No third global read-only sync agent is created. Deterministic checks
(contract and cross-flow validation, scopes, stale docs, stray Python files)
run in the kit CLI and CI. Semantic review against the mapping files, the
owner per field, the ADRs and the scope boundary of 5.10 is added to the
existing read-only `sync-code-reviewer` agent.

### 5.10 Scope boundary: synchronization, not data repair

The agency has two services: one builds synchronizations, the other catches up
and cleans data. Past projects mixed them: one-off repair scripts piled up next
to the flows, and duplicate clean-up was the most expensive detour.

In scope for a project made from this template:

- Flows that move records from now on, in the declared directions.
- Running a flow again over a chosen window after an outage, and replaying its
  dead letters. This is operation of the synchronization.

Out of scope, owned by the data team:

- Aligning the data that existed before the synchronization: filling the
  reconciliation key on existing records, initial load, merge of duplicates.
- Correcting values in HubSpot or in the ERP: invalid options, missing
  mandatory fields, wrong formats.
- Any one-off export, repair or backfill script.

What the agent does when it meets bad data, always the same four steps:

1. The flow rejects the row to the dead letters with a reason code. It never
   repairs the value and never guesses a match.
2. The run report counts the rejects per reason.
3. The agent adds the reason, the object and the count (no record content) to
   `docs/exploitation/donnees-a-transmettre.md`, the handover to the data team.
4. The agent continues the synchronization work and tells the user what was
   handed over.

How the boundary is held, beyond a sentence in the instructions:

- `AGENTS.md` carries the two lists and the four steps.
- The template has no folder for one-off scripts. Code lives in the layers of
  `src/`, in `kit/` (including SQL migrations in `kit/state/migrations/`), or
  in `tests/`; the project CI fails on any Python file outside those
  directories.
- `sync-kickoff` writes the split in `docs/cadrage/cadrage.md` and records the
  state the data must be in before the first run as a prerequisite with its
  owner (the seventh proposed ADR).
- Each `sync-*` skill stops and hands over when the request is a repair, a
  clean-up or a catch-up.
- `sync-code-reviewer` flags a change that repairs or backfills data.

### 5.11 Verification

- `tests/test-sync-template.py` scaffolds a project into a temporary folder,
  validates its contracts, runs its tests and its docs check, and checks that
  the compose files parse. It runs in the setup repository's CI with no
  network service.
- The project's own CI template runs: lint, type check, tests, contract
  validation, scope check, docs check, secret detection.

## 6. Order of work

Four lots, each with its own implementation plan:

1. Contracts (including cross-flow validation), kit core (contracts, mapping,
   state with distributed Postgres locks and SQL migrations, runner with
   `read -> diff -> write` and systemic-error abort threshold, scheduler, file
   and REST transports, HubSpot client with token portal-ID verification,
   Search throttling, batch failure isolation and merge detection), project
   skeleton, Docker stack, `scaffold.py`, `test-sync-template.py`.
2. HubSpot app template, scope check, property setup, procedure document,
   asynchronous webhook receiver.
3. Documentation tree, generators, kick-off document templates, the seven
   proposed ADRs, `AGENTS.md` and `CLAUDE.md` templates, the defense-in-depth
   `.claude/` guard hook.
4. The five skills, updating `sync-code-reviewer` with contract, ADR and
   scope-boundary checks, updating the existing `sync-*` skill paths
   (`docs/exploitation/RUNBOOK.md`, `use_cases/`) and `cartographie`
   (including `scripts/check_map.py`), routing in `CONTEXT.md`, `README.md`,
   freshness register, Antigravity mirror.

Skills come last: they describe a template that must exist first. SOAP and SQL
transports follow the first lot, when a project needs them.

## 7. Left to the builder

- Library choices (HTTP client, SFTP, scheduler, validation, SFTP server image,
  HTTP stub), each checked against current documentation before use.
- Table layout of the state store and the exact JSON Schemas.
- Names of the command-line commands and of the Makefile targets.
- The fictitious ERP used in examples and fixtures.

## 8. Approved decisions

Initially chosen by the owner: Python, the copied kit with a version, the
documentation tree, a kit written from scratch with no code taken from
existing projects, and agents that stay on the synchronization and leave
catch-up and data cleaning to the data team.

On 2026-12-23 the owner reviewed the design proposals and approved them,
explicitly confirming:

- Postgres alone as the default state store, with no Redis by default (Redis
  remains an optional adapter behind `kit/state`, added via an ADR only for
  high-burst webhooks or multi-worker shared rate limiting).
- GitLab CI as the first CI template.
- Per-flow `mappings/<flow-id>.yaml` with mandatory cross-flow validation in
  `kit/contracts` (shared key, non-conflicting field owners, consistent value
  maps, shared echo hash across opposite directions).
- Deterministic checks (contracts, scopes, stale docs, stray Python files) in
  the kit CLI and CI, and semantic checks (mappings, ADRs, scope boundary)
  integrated into `sync-code-reviewer` instead of creating a separate
  `sync-guardian` agent.
- All remaining section 5 proposals: the project app as the default over the
  service key; `ARCHITECTURE.md` at the root of `docs/` and the runbook under
  `exploitation/`; four lots in this order (with cross-flow validation,
  distributed Postgres locks, systemic-error abort threshold and portal-ID
  check in Lot 1, and SOAP/SQL transports after Lot 1); the seven proposed
  ADRs; flows create and update, never delete, with write-back when the target
  transport permits writes; write mode set by environment with dry-run by
  default and primary guard enforcement in the CLI; owner-wins with `if_empty`
  (`read -> diff -> write`) and no "last write wins"; HubSpot polling in Lot 1
  and the asynchronous webhook receiver in Lot 2; dead letters without record
  content, with `expired` state and source replay; `cartographie` linking to
  generated tables instead of rewriting them.

## 9. Provenance of the code

Decided by the owner on 2026-12-23: the kit and the template are written from
scratch. The existing projects were read only to learn which behaviour is
needed; no line of a client project is copied or ported.

On 2026-12-23 the owner explicitly confirmed publishing the generic template
and kit in this public repository.
