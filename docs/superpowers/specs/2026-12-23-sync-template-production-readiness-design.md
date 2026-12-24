# Sync project template — production readiness (lot 1b) design

> Superseded on 2026-12-23 by the simple design: `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md`.

Date: 2026-12-23. Status: approved by the owner on 2026-12-23, with the four decisions at the end.
Base design: `docs/superpowers/specs/2026-12-23-sync-project-template-design.md`.
Lot 1 plan and its amendments: `docs/superpowers/plans/2026-12-23-sync-template-lot1-kit-and-skeleton.md`.
Template root, called T below: `claude/skill-sources/sync-new-project/template`.

## Intent

Lot 1 delivered a kit that scaffolds a project, validates contracts and runs flows in dry-run and
apply mode. Its final reviews left defects and limits that make an unattended apply run unsafe or
hard to operate. This lot closes them, so that a project started from the template can move
`SYNC_WRITE_MODE` to apply with a written list of what is guaranteed and what an operator does
when something is refused.

## Goals

1. No silent wrong value: a run that reports `success` leaves the target with the values of the
   newest export it accepted.
2. No silent duplicate: a creation whose outcome is unknown is never sent twice blindly.
3. An operator handles every refusal with a command and a runbook entry, never by moving files.
4. A configuration fault stops the start, not the first tick.
5. The HubSpot behaviours the kit assumes can be checked against a sandbox portal by one command.
6. The base design says what the code does.

## Non-goals

- Lots 2, 3 and 4 of the base design (HubSpot app and scopes, the documentation tree other than
  the runbook, skills and agent instructions).
- Alerting and monitoring. A flow that stops receiving files still reports `success` with
  `read=0`; this lot documents it in the runbook and adds no alert.
- A connection pool, a new table for file marks, SOAP or SQL transports.
- Correcting a manual edit on the non-owner side while the owner's values do not change. The
  base design is corrected to say so.

## Anti-goals

- A fix that reopens a replay rule settled in lot 1. Every task that touches the runner or the
  state store reruns the seeded sequence tests and the integration tests.
- A guarantee written in the README or the runbook that no test pins.
- Any output that prints a record value, a token, a URL or a reconciliation key.

## Constraints

- Python 3.13, uv, Pydantic v2, psycopg 3, pytest, ruff, mypy strict; no new dependency.
- A source file under `kit/` or `src/` stays at or under 300 lines (`tests/test-sync-template.py`
  enforces it). `kit/runner/run.py` (287) and `kit/state/postgres.py` (282) are split first.
- State-store changes come as numbered migrations; both stores pass the shared contract tests.
- Logs carry codes and counts only.
- The kit version moves to `0.2.0`.

## Approaches

The lot is a list of corrections; three of them had a real choice.

**Stale hash after a lost answer.** (a) Delete the hashes of a batch durably before it is sent
and store one again only on a confirmed success. (b) Add an "in doubt" state to the hash table.
(c) Restore the old hash after a refusal. Chosen: (a). It needs no migration and no third state;
its cost is at most one extra idempotent write per doubtful or refused row. (c) is wrong because a
`no_result` answer is itself ambiguous.

**Creation whose answer is lost.** (a) Record the attempt before the first send; resend only
under the same idempotency key while the target honours it; otherwise hold the record with a
`creation_in_doubt` letter that only a person settles. (b) Derive a key from flow and record
reference. (c) Leave it documented. Chosen: (a), with a random key stored with the attempt. (b)
silently returns the old order when a person clears an id on purpose. Cost of (a): with a target
that has no idempotency key, each lost answer on a creation waits for a person.

**Dismissing a dead letter.** (a) A command that closes the letter and never touches a file, a
mark or a hash. (b) Keep moving archives by hand and enforce "oldest first". Chosen: (a). Once
archives stay in place their marks keep protecting the target, so the global order is no longer
needed; one rule remains: the newest pending letter of a key is not dismissed alone.

## Decisions

Each rule below is testable. Signatures are the ones later tasks consume.

### D1. A stored hash exists only for a value the target confirmed

- Before a batch is sent, the hashes of all its identities are deleted durably; a failing delete
  stops the run before any write. Only a success outcome stores a hash again.
- `StateStore.forget_hashes(scope: str, keys: Collection[str]) -> None`
- `StateStore.last_hashes(scope: str, keys: Collection[str]) -> dict[str, str]` replaces
  `last_hash` (one query per batch instead of one connection per row).
- The unchanged-row skip keeps its code and now means "confirmed equal".
- Known remainder: two flows sharing one hash scope hold different locks and can interleave.

### D2. A file identical to an earlier one is read again unless it is the last one processed

Today a file whose bytes equal any file processed earlier is archived unread. A full export that
goes x, y, then back to exactly x leaves the target at y with a `success` run and no failure
involved.

- A content is a duplicate only while no other content of the flow was processed since.
- Dropping an old file again on purpose therefore writes its values, as the README already says
  for refused files.
- This rule meets the replay rules of lot 1 (started, completed, newer file). The task states the
  combined rules before coding and extends the seeded sequence test with repeated contents.

### D3. A creation is recorded before it is sent

- The attempt is stored before the first send and removed only by a definite outcome.
- A keyless record with a stored attempt is resent only under the same idempotency key, while the
  target still honours it. Otherwise it is not sent and gets a `creation_in_doubt` letter.
- `RecordTarget.creation_key_ttl: timedelta | None` — `None` means the target cannot use a key.
- `MappedRecord.creation_key: str | None`, filled by the runner with a random key.
- `NotCreated(cause)`: raised by an adapter to say nothing was done; it clears the attempt. Any
  other exception leaves the attempt in place.
- `TransportError(..., maybe_done: bool = True)`: false only when every attempt failed before a
  request could be sent, or answered 401, 403 or 429.
- State: `save_creation`, `creations`, `clear_creation`; `save_write_back` clears the attempt in
  the same transaction. Migration `0004_creation.sql`.
- `PERSON_ONLY = {missing_target_id, creation_in_doubt}` replaces the single-code tests.

### D4. A dry run marks nothing

A dry run or dry replay adds, changes and closes no dead letter. It logs each rejection as
reference and reason (event `row_would_be_rejected`). Tests that seeded letters through dry runs
seed them through the store instead.

### D5. Dead letters are handled by commands

Same conventions as `run`: preview by default, `--apply` plus `SYNC_WRITE_MODE=apply`.

| Command | Effect |
|---|---|
| `dead-letters list <flow> [--all]` | id, status, reason, reference |
| `dead-letters show <flow> <id>` | adds dates and whether the key is known; never the key |
| `dead-letters dismiss <flow> <id>... [--apply]` | closes as `dismissed`; moves no file, keeps marks and hashes |
| `dead-letters resolve <flow> <id> --target-id <id> [--apply]` | stores the id of a created record; the next run writes it back |
| `dead-letters resolve <flow> <id> --not-created [--apply]` | releases a creation in doubt; the next replay creates it |
| `dead-letters resolve <flow> <id> --abandon-id [--apply]` | drops a pending write-back whose source record is gone |

- `dismiss` refuses a row letter while another pending letter holds the same key, unless that one
  is named too; it refuses `PERSON_ONLY` letters and letters with a pending write-back.
- `dismiss` and `resolve` take the flow lock. Exit 2 for an unknown id, 1 for a refusal.
- Migration `0005_dismissed.sql` adds the status. The README stops telling operators to move
  archives.

### D6. Configuration is checked before anything runs

- `scheduler` builds the source and target of every enabled flow before the first tick. Any
  problem is printed as `<flow>: <source|target>: <problem>` and the process exits 2.
- A variable with a known prefix (`SYNC_`, `HUBSPOT_`, `SFTP_`, `ERP_`, `FILE_`) that the kit does
  not read is named as a problem.
- `check [--connect]`: offline by default; `--connect` also compares the HubSpot account id,
  lists the file pattern and opens the database. The scheduler never connects at start.
- One misconfigured flow stops the whole start; the way out is `enabled: false`.

### D7. The replay scan is bounded and keeps its lease

- File marks are read in batches: `StateStore.seen_files(flow_id, digests) -> set[str]`. The
  number of queries no longer grows with the number of archives.
- The lease is renewed after the replay batch is chosen, every 1,000 items while screening, and
  before the first write. A lease lost while reading stops the run before any write.

### D8. Small corrections

- `scaffold.py` copies no file whose name starts with `.env` except `.env.example`; the template
  `.gitignore` and the Docker ignore file follow the same pattern.
- A number with one separator followed by exactly three digits (`1,234`, `1.234`) is refused as
  `invalid_number` instead of being read as a decimal.
- A NUL character in a key or a value refuses the row where it is parsed.
- Tests pin three behaviours that are correct today and untested or thinly tested: a 4xx answer
  with an unreadable body refuses one row; the deals example flow is ready from Saturday to Monday
  morning; a source used for two replays reads the marks again.

### D9. HubSpot sandbox check

`tests/sandbox/hubspot_assumptions.py`, run by `make sandbox-check`.

- Reads `HUBSPOT_SANDBOX_TOKEN` and `HUBSPOT_SANDBOX_PORTAL_ID`, never the runtime variables.
  Refuses a portal whose id differs or whose account type is not a sandbox or developer test
  account.
- Creates only contacts tagged with a random run id, archives them in every exit path, and
  prints the number it could not archive.
- Reports each assumption as confirmed, refuted or inconclusive, with status, category codes and
  counts. Exit 0, 1, 3 respectively; 2 for configuration.
- Assumptions: merged ids on batch read; merged ids on search; `OBJECT_NOT_FOUND` inside a 207
  read; `hs_object_id` with GT and sort in search; trace id on a 207 upsert; one record for a
  primary and a secondary email.
- Offline tests replay one confirming and one refuting answer per assumption.
- Secondary emails: the kit compares only the `email` property, so a secondary address is
  reported absent and an `if_empty` field can be overwritten. The task confirms the property
  that lists additional emails in the official documentation, then matches on it.
- Running the check needs the owner's sandbox portal and token. Its result is not an exit
  criterion of the code tasks; it is required before a project keys contacts on email.

### D10. Runbook

`docs/exploitation/RUNBOOK.md` in the template: every run status, letter status, run failure code,
row and file refusal reason and notable event, each with where to look and what the operator
does. `tests/test_runbook.py` walks the code of `kit/` and `src/` and fails when an emitted code
is missing from the file.

### D11. Base design alignment

Sections 5.4, 5.5 and 5.10 of the base design are corrected for: associations (not in the
mapping model), `write_back_target` (reserved), the hash rule of D1, creations (D3), retry
rules, the command list, paging by record id, personal data in the state store (a key can be an
email), letter lifecycle, file rules, and the folders allowed to hold code.

## Task order

| Task | Covers | After | Model |
|---|---|---|---|
| T0 Split `run.py` and `postgres.py`, no behaviour change | — | — | standard |
| T1 Small corrections | D8 | — | standard |
| T2 Hashes | D1 | T0 | most capable |
| T3 Dry run | D4 | T2 | standard |
| T4 Repeated file content | D2 | T3 | most capable |
| T5 Scan and lease | D7 | T4, T1 | most capable |
| T6 Creations | D3 | T5 | most capable |
| T7 Letter commands | D5 | T6 | most capable |
| T8 Startup check | D6 | T7 | standard |
| T9 Sandbox check and secondary emails | D9 | — | standard |
| T10 Runbook and README | D10 | T6–T9 | standard |
| T11 Base design, plan amendments, kit version | D11 | T10 | standard |

T2 to T7 touch the state port, both stores and the contract tests: strictly in sequence. After
T2, T4, T5 and T6 the seeded sequence tests and the integration tests on the Compose stack run
again.

## Left to the builder

File layout inside the split modules, test names beyond those the plan fixes, SQL of the two
migrations, wording of command output and of runbook actions.

## Owner decisions (2026-12-23)

1. D2 is in this lot. Accepted cost: an old file dropped again by mistake writes its values.
2. D3: with a target that has no idempotency key, each lost answer on a creation waits for a
   person.
3. D4: a dry run leaves no letter, only log lines.
4. D6: one misconfigured flow keeps the whole scheduler from starting.
