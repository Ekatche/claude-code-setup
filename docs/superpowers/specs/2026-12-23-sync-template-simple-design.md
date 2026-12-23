# Sync project template — simple version, design

Date: 2026-12-23. Status: approved by the owner on 2026-12-23; the section "Errors a person can
read" was added the same day on the owner's request.
Supersedes `2026-12-23-sync-project-template-design.md` and
`2026-12-23-sync-template-production-readiness-design.md`.

## Intent

The first template grew into a generic engine: 6,100 lines of kit for 300 lines of project code,
driven by `flows.yaml` and YAML mappings, with dead letters, replay and a Postgres state store.
The owner wants the opposite: simple, readable, easy to debug. A person opens one file and reads
what a sync does, from top to bottom.

## Goals

- One flow is one Python file that reads top to bottom: read, map, send, report.
- One mapping is one JSON file of correspondences, nothing else.
- A small library of plain helpers that a flow calls; no engine that calls the flow.
- Debugging is running one flow on one file on a laptop.
- Tests at the strict minimum, on what matters most.

## Non-goals

- Replay of refused rows, dead letters in a database, file marks, a state database.
- `flows.yaml`, JSON Schemas, a transform registry, a generic runner.
- SOAP, SQL or REST clients for an ERP: a project adds its own module next to `lib/hubspot.py`.
- The documentation tree, skills and agent instructions of the earlier lots.

## Anti-goals

- A helper that hides the order of operations of a flow.
- A configuration file that another configuration file depends on.
- Code added for a case no project has met. Simplify first; add when a project needs it.

## Approaches

1. A small library and one Python file per flow, mapping in JSON. **Chosen.**
2. Keep `flows.yaml` and YAML mappings, remove replay and dead letters: still a generic engine.
3. Freeze the existing kit: nothing lost, still heavy.

## The shape

```
flows/to_hubspot/companies.py    ERP file -> HubSpot companies
flows/from_hubspot/deals.py      HubSpot deals -> ERP file
mappings/to_hubspot/companies.json, mappings/from_hubspot/deals.json
lib/hubspot.py         batch upsert, search, retry, portal guard
lib/files.py           newest, read, write, move; local folder or SFTP
lib/csvfile.py         read rows, write rows, write rejects
lib/mapping.py         load a mapping, apply it to one row
lib/config.py          environment variables, logging
lib/state.py           the cursor of a HubSpot -> ERP flow, one small JSON file
scheduler.py           one line per flow and its frequency
tests/                 twenty tests
docker/                one container, one volume
```

### Mapping

```json
{
  "object": "companies",
  "key": { "erp": "code_client", "hubspot": "erp_id" },
  "fields": { "raison_sociale": "name", "ville": "city", "ca_annuel": "annualrevenue" }
}
```

ERP column on the left, HubSpot property on the right. Conversions (dates, numbers) are plain
functions named in the flow file, where the reader sees them.

### Rules

- Flows and mappings sit in one folder per direction, named from HubSpot's side. The name of a
  flow carries its direction (`to_hubspot.companies`): in logs, errors, rejects and cursor files.
- Dry run by default. A flow writes only when `SYNC_WRITE_MODE=apply`.
- Before the first write, the HubSpot account id must equal `HUBSPOT_PORTAL_ID`.
- File to HubSpot: one file per run, the oldest first. All its rows are upserted by key, so a
  rerun is harmless. On success the file moves to `processed/`. On an outage it stays and the next
  run takes it again. A file that cannot be read (encoding, header, over 50 MB) moves to `failed/`.
- A file of which every row is refused, by the mapping or by HubSpot, moves to `failed/` and the
  run ends in error: the fault is in the export, the mapping or a HubSpot property, not in one row.
- A file that changed while its rows were being sent is not moved: the next run takes it again.
- A line with more or fewer fields than the header makes the whole file unreadable.
- A converter named in a flow file must name a column of the mapping, or the flow stops.
- A date sent to the ERP is the day in the time zone named in the flow file.
- A refused row goes to a rejects CSV (line number and reason, no value). Nothing replays it: the
  data is corrected at the source and the next export writes it.
- HubSpot to file: records modified since the stored cursor are written to one file. The cursor
  moves only after the file is written. With no cursor the flow asks for `--since`.
- One log line per run: flow, mode, read, sent, rejected, duration. Never a value.
- One flow runs at a time.

### Errors a person can read

- An error message is one sentence that says what failed, where (flow, file, line, column,
  variable or property) and what to do next. Never a bare code, never a record value.
- An expected failure (configuration, unreadable file, wrong account, HubSpot outage) ends the run
  with one line, `ERROR <flow>: <message>`, and exit code 1, without a traceback. Only a bug shows
  a traceback.
- Examples of the expected wording:
  - `environment variable HUBSPOT_TOKEN is not set: add it to .env (see .env.example)`
  - `clients.csv: column "ville" is missing from the header, mappings/companies.json expects it;
    the file was moved to failed/`
  - `HubSpot answered 503 five times; nothing was moved, the next run takes the file again`
  - `HubSpot refused the token (401): check HUBSPOT_TOKEN and the scopes of the private app`
  - `no cursor yet for from_hubspot.deals: run once with --since 2026-01-01T00:00:00Z`
- A rejects line carries the line number and a reason in the same plain words:
  `3,the key column "code_client" is empty`,
  `7,HubSpot refused the row: VALIDATION_ERROR (INVALID_INTEGER) on property "annualrevenue"`
  (code and property only when HubSpot names them in its answer).
- The README has a table "When it fails": each message family and what to do.

### Budget, enforced by a test

- Python outside `tests/`: at most 1,150 lines, docstrings included. No file over 200 lines.
  (First set at 900. The build measured 1,041 lines, of which 731 are code; the guards asked by
  the final review brought it to about 1,100. The rest is docstrings and readable error sentences.)
- `tests/`: at most 350 lines.

### Tests

- Mapping: a row gives the expected properties; a row without its key is refused; a mapping
  with a wrong shape fails when loaded.
- HubSpot: batches of 100; a partly refused batch gives rejects with reasons; a 429 is retried
  after `Retry-After`; a batch refused as a whole is resent row by row.
- Companies flow: a dry run sends nothing and moves nothing; an apply run sends, moves the file
  and writes the rejects; an outage leaves the file in place.
- Deals flow: a run writes the file and moves the cursor; a failure leaves the cursor.
- Errors: an expected failure prints one readable line and no traceback.

## Known limits, accepted

- A row refused by HubSpot stays wrong until the source data is corrected.
- A write whose answer is lost is sent again by the next run of the same file; an upsert by key
  makes that harmless.
- Two flows never run together; a long flow delays the next one.
- No alert when a flow stops receiving files.
- A text cell of an exported file that starts like a formula gets a leading `'`.

## Left to the builder

Function names inside the modules, wording of log lines and of the README.
