# client-sync

Synchronization between HubSpot and an external system (CSV/SFTP out of the box; adaptable to an
API, SQL database or data warehouse). One flow is one Python file and one mapping is one JSON file,
each in the folder of its direction: `to_hubspot/` or `from_hubspot/`.

| Path | What it holds |
|---|---|
| `flows/to_hubspot/companies.py` | ERP file in `incoming/` to HubSpot companies |
| `flows/from_hubspot/deals.py` | HubSpot deals to an ERP file in `outgoing/` |
| `mappings/<direction>/*.json` | ERP column on the left, HubSpot property on the right |
| `scheduler.py` | One line per flow with its cron expression |
| `lib/` | HubSpot, files (local or SFTP), CSV, mapping, settings, cursor |

## A flow file

Read `run()` in `flows/to_hubspot/companies.py` from top to bottom: pick the oldest file, read and check it,
map each row, and in apply mode check the HubSpot account, upsert by key, move the file to
`processed/`. Then report the refused rows and log one line. Conversions (dates, numbers) are plain
functions of the flow file.

## Add a flow

1. Copy the closest file of its direction in `flows/`; rename `FLOW`, `MAPPING`, the converters
   (and `PREFIX` for a `from_hubspot` flow). Name the file after the business flow (often the
   HubSpot object, or e.g. `clients.py` / `fournisseurs.py` when two flows write to `companies`).
2. Write its mapping in the same direction folder of `mappings/`.
3. Add its `add_job` line in `scheduler.py`. Write days of the week as names (`mon-fri`): the
   scheduler counts day 0 as Monday, not Sunday.

## Adapting to an API, database or data warehouse

- **Client module**: add one small module next to `lib/hubspot.py` (`lib/<system>.py` for
  REST/SOAP/GraphQL, `lib/db.py` for SQL with parameterized queries, or `lib/warehouse.py` for
  BigQuery/Snowflake/Redshift) with explicit timeouts, retries, and pagination.
- **Incremental polling**: reuse `lib/state.py` (`read_cursor` / `write_cursor`) in
  `flows/to_hubspot/` just like `flows/from_hubspot/deals.py`, and flatten nested records into
  `dict[str, str]` before calling `to_hubspot()`.
- **Remove unused SFTP**: if no flow exchanges files, delete `lib/files.py`, remove `paramiko` and
  `types-paramiko` from `pyproject.toml`, and run `uv lock`; keep `lib/csvfile.py` for
  `write_rejects`.
- **Real-time webhooks / concurrency**: `scheduler.py` (single worker) and JSON cursors cover
  scheduled polling. If concurrent webhooks or multiple workers are required, add an HTTP receiver
  and move cursors, locks, and event deduplication to Postgres.

## Run one flow on a laptop

```bash
uv sync
cp .env.example .env               # fill HUBSPOT_TOKEN and HUBSPOT_PORTAL_ID
mkdir -p var/incoming
cp my_export.csv var/incoming/companies.csv
make run FLOW=to_hubspot.companies
make run FLOW=from_hubspot.deals ARGS="--since 2026-01-01T00:00:00Z"
make check                         # lint, format, types, tests
```

Source files are CSV in UTF-8, separated by `;` or `,`, at most 50 MB, with a header line.

## Dry run and apply

Nothing is written unless `SYNC_WRITE_MODE=apply`. In a dry run the companies flow sends nothing,
moves nothing and writes no file: it logs the counts and the first ten refused rows. It does not
need a HubSpot token. The deals flow reads HubSpot (token needed), writes no file, keeps its
cursor, and logs the first ten refused records.

## A refused row

A row without its key, with a value that cannot be converted, or refused by HubSpot is listed in
`var/rejects/<flow>-<date>.csv` as `ref,reason` (line number or record id). The other rows are sent.
A HubSpot reason gives the category and, when HubSpot names them, the error code and the property:
`HubSpot refused the row: VALIDATION_ERROR (INVALID_INTEGER) on property "annualrevenue"`.
Nothing replays it: correct the data at the source and the next export writes it.

## When it fails

A command ends with one line, `ERROR <flow>: <message>`, and exit code 1. A traceback means a bug.

| Message about | What it means | What to do | Where to look |
|---|---|---|---|
| `environment variable ... is not set` | A setting is missing | Add it to `.env` | `.env.example` |
| `mappings/...json` | The mapping file is wrong | Fix the named fault | the mapping file |
| `another account than HUBSPOT_PORTAL_ID` | Token and account id differ | Fix one of them | `.env` |
| `HubSpot refused the token (401 or 403)` | Token or scopes | Check the private app | HubSpot settings |
| `HubSpot ... five times` | HubSpot or network outage | Wait: the next run tries again | `docker compose logs` |
| `SFTP ...` | Connection, login or host key | Check the `SFTP_` variables | `known_hosts` file |
| `column "..." is missing from the header` | The export changed | Fix the export or the mapping, put the file back in `incoming/` | `var/failed/` |
| `every row of ... was refused` | A fault of the export, the mapping or a HubSpot property, not of one row | Read the reasons, fix the cause, put the file back in `incoming/` | `var/rejects/`, `var/failed/` |
| `line N has more (or fewer) fields than the header` | A separator or a line break inside a value is not quoted, or the upload was cut | Export it again | `var/failed/` |
| `the file changed during the run` | The ERP replaced the file while it was being sent | Nothing: the next run takes it again | logs |
| `does not list column "..."` | A column was renamed in the mapping only | Use the same name in `CONVERT` of the flow file | the flow file |
| `cannot be written in ...` | Disk full or folder rights | Check `REJECTS_DIR`, `STATE_DIR` and the disk | `var/` |
| `the file is not UTF-8` / `not valid CSV` | The export is broken | Export it again | `var/failed/` |
| `no cursor yet` | First run of a HubSpot to file flow | Run once with `--since` | `var/state/` |
| `line N refused: ...` / `record ID refused: ...` | One row or record was not written | Correct it at the source | `var/rejects/` |

A file moved to `failed/` ends the command with exit code 1. The scheduler logs the same `ERROR`
line and goes on with the next run. With SFTP, `failed/` and `processed/` are on the SFTP server.
Put a file back in `incoming/` only if no newer export was processed since: an old file overwrites
newer values.

The mappings and the flows are copied into the image: after changing one, run `make up`, which
builds it again.

In Docker: `docker compose -f docker/compose.yaml logs -f scheduler`, and
`docker compose -f docker/compose.yaml exec scheduler ls var/rejects var/failed`.

## Go live

1. In HubSpot, create a private app with the read and write scopes of companies and deals
   (`crm.objects.companies.read`, `.write`, and the same for `deals`). Create the unique property
   named by the key of each mapping (`erp_id` on companies).
2. Fill `.env` on the server: token, account id, SFTP settings. Keep `SYNC_WRITE_MODE=dry_run`.
3. SFTP only: put the server host key in a `known_hosts` file, after checking its fingerprint with
   the server owner. Copy it (and the private key, if any) into the volume:
   `docker compose -f docker/compose.yaml run --rm -T scheduler sh -c 'cat > var/known_hosts' < known_hosts`
   The server folders `incoming/` and `outgoing/` must exist.
4. Dry run on a real file, and read the refused rows:
   `docker compose -f docker/compose.yaml run --build --rm scheduler python -m flows.to_hubspot.companies`.
   Without SFTP, copy the file first:
   `docker compose -f docker/compose.yaml cp export.csv scheduler:/app/var/incoming/companies.csv`
   (after `make up`, still in dry run).
5. Set `SYNC_WRITE_MODE=apply`, then run the deals flow once with its start date:
   `docker compose -f docker/compose.yaml run --rm scheduler python -m flows.from_hubspot.deals --since 2026-01-01T00:00:00Z`
6. `make up`. Flows run at the times set in `scheduler.py` (UTC).

Agree with the sender of the files: one new file name per export (a date in the name), uploaded
under another name then renamed; numbers written as `1 200,50`; every line with the fields of the
header. The reader of the exported files takes `*.csv` only, never `*.csv.tmp`.

Before a manual run in apply mode on the server, stop the scheduler
(`docker compose -f docker/compose.yaml stop scheduler`), then `make up`: only the scheduler
keeps two flows from running together.

## Known limits

- A row refused by HubSpot stays wrong until the source data is corrected.
- A write whose answer is lost is sent again by the next run; an upsert by key makes it harmless.
- The scheduler runs one flow at a time: a long flow delays the next one. A manual run is not
  protected (see "Go live").
- Nothing warns when a flow stops receiving files.
- A file is taken as soon as it appears: the sender must upload under another name, then rename.
- A value emptied in the ERP is not emptied in HubSpot: an empty cell is left out of the write.
- A fault of the mapping makes HubSpot refuse a large file row by row: one call per row, once.
- The deals flow goes back five minutes on each run, so the ERP may receive a deal twice.
- In an exported file, a text cell that starts with `=`, `+`, `-` or `@` gets a leading `'`, so that
  a spreadsheet does not run it as a formula. Numbers are left as they are.
- SFTP paths (`incoming/`, `outgoing/`, `processed/`, `failed/`) are relative to the login folder.
