# Sync Project Template — Simple Version Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the generic sync kit by a template where one flow is one readable Python file, one mapping is one JSON file, and a small library does the I/O.

**Architecture:** Flow files orchestrate in plain order: read, map, send, report. `lib/` holds helpers that flows call; nothing calls the flows except `scheduler.py` and the command line. Mapping files are data; `lib/mapping.py` is pure; `lib/hubspot.py` and `lib/files.py` are the only modules that do I/O with other systems.

**Tech Stack:** Python 3.13, uv, httpx, paramiko, APScheduler, pytest, ruff, mypy strict, Docker Compose. No Pydantic, no PyYAML, no psycopg, no database.

**Spec:** `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md`

Template root, called T: `claude/skill-sources/sync-new-project/template`. The kit being replaced is readable at commit `d87c5af` (`git show d87c5af:<path>`).

## Global Constraints

- Budget: Python outside `tests/` at most 1100 lines in total (900 before the build; see the spec) and 200 lines per file; `tests/` at most 350 lines. A function is at most 40 lines with 3 indentation levels.
- No class where a function does. No base class, no protocol, no registry, no plugin mechanism. A flow file imports the helpers it calls and nothing else decides what it does.
- No dependency beyond httpx, paramiko, APScheduler (runtime) and pytest, ruff, mypy, types-paramiko (dev).
- Code, comments, documentation and commit messages in English. Conventional Commits, imperative. One commit per task. Nothing is pushed.
- The repository is public: no personal path, no key-like string, no client or private project name. `bash scrub-check.sh <changed files>` exits 0 before each commit.
- Logs, rejects files and command output never carry a record value, a token, a URL or an email.
- A flow writes only when `SYNC_WRITE_MODE=apply`.
- Readable errors (spec, "Errors a person can read"): every message a person can meet is one sentence saying what failed, where (flow, file, line, column, variable or property) and what to do next; no bare code such as `missing_key`. `lib/config.py` defines `SyncError(Exception)`; `ConfigError`, `UnreadableFile` and `Outage` subclass it. Each flow's `main()` catches `SyncError`, prints `ERROR <flow>: <message>` on stderr and exits 1 without a traceback; any other exception keeps its traceback. The scheduler logs a `SyncError` as one line and any other exception with its traceback. The wording follows the examples in the spec.
- Never open a `.env` file other than `.env.example`. No script in the system temporary folder.
- Files NOT touched: `claude/agents/hubspot-specialist.md`, `claude/freshness.json`, `docs/superpowers/plans/2026-12-23-sync-template-lot1b-production-readiness.md`, and everything outside T except the paths a task names.
- HubSpot requests reuse the endpoints and payload shapes of the replaced client (`kit/hubspot/client.py` and `kit/hubspot/wire.py` at `d87c5af`). Do not introduce an endpoint or a field that code does not already use.
- Verification, from T, all exit 0 before each commit: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`. From the repository root after Task 3: `python3 tests/test-sync-template.py`.

## Review Focus

1. A file whose header lacks a mapped column: the run must stop before sending anything and move the file to `failed/`. Test in Task 2.
2. A HubSpot outage in the middle of a file: the file must stay in the inbox. Test in Task 2.
3. `SYNC_WRITE_MODE` unset: nothing is written anywhere, including file moves. Test in Task 2.
4. A row without its key: refused with its line number, the other rows sent. Test in Task 1.
5. A project name that breaks the generated project: refused by the scaffold. Test in Task 3.

---

### Task 1: Library

**Files:**
- Delete: everything under T (`git rm -r`), after reading at `d87c5af` what the constraints tell you to reuse.
- Create: `pyproject.toml`, `uv.lock` (generated), `.gitignore`, `.env.example`, `VERSION` (`0.1.0`), `lib/__init__.py`, `lib/config.py`, `lib/mapping.py`, `lib/csvfile.py`, `lib/files.py`, `lib/state.py`, `lib/hubspot.py`, `mappings/companies.json`, `mappings/deals.json`, `tests/__init__.py`, `tests/test_mapping.py`, `tests/test_hubspot.py`

**Interfaces (Produces):**
- `lib/config.py`: `env(name: str, default: str | None = None) -> str` (raises `ConfigError` naming the variable and what to do, never its value); `apply_mode() -> bool` (true only when `SYNC_WRITE_MODE` is exactly `apply`); `setup_logging() -> None`.
- `lib/mapping.py`: `Mapping` (a frozen dataclass: `object: str`, `key_source: str`, `key_hubspot: str`, `fields: dict[str, str]`); `load_mapping(path: str) -> Mapping` (raises `ConfigError` naming the file and the fault on any other shape, on an empty `fields`, on a duplicate target property); `to_hubspot(row: dict[str, str], mapping: Mapping, convert: dict[str, Callable[[str], str]] | None = None) -> dict[str, str]` (returns the properties including the key property; raises `ValueError('the key column "<name>" is empty')` when the key is empty, `ValueError('column "<name>" is missing')` when a mapped column is absent; an empty source value is omitted); `to_source(properties: dict[str, str | None], mapping: Mapping) -> dict[str, str]` (the reverse, for HubSpot to file).
- `lib/csvfile.py`: `read_rows(data: bytes, required: Collection[str]) -> Iterator[tuple[int, dict[str, str]]]` (line numbers start at 2; UTF-8 with or without BOM; `;` or `,` detected on the header; raises `UnreadableFile` with a readable sentence when the file is not UTF-8, has no header, or lacks a required column, naming the column); `write_rows(columns: Sequence[str], rows: Iterable[dict[str, str]]) -> bytes`; `write_rejects(folder: str, flow: str, rejects: Sequence[tuple[int | str, str]]) -> str | None` (file `<flow>-<YYYYMMDD-HHMMSS>.csv`, columns `ref,reason`; `None` when empty).
- `lib/files.py`: `oldest(pattern: str) -> str | None`; `read(path: str) -> bytes` (raises `UnreadableFile` naming the file and the 50 MB limit); `write(path: str, data: bytes) -> None` (temporary name then rename); `move(path: str, folder: str) -> None` (a name already taken gets a timestamp suffix). Local folder under `FILE_ROOT` when `SFTP_HOST` is empty, otherwise SFTP with host key checking against `SFTP_KNOWN_HOSTS_PATH` (reuse the rules of `kit/transports/sftp.py` at `d87c5af`: unknown or changed host key is an error, never auto-added).
- `lib/state.py`: `read_cursor(flow: str) -> datetime | None`; `write_cursor(flow: str, at: datetime) -> None` (file `<STATE_DIR>/<flow>.json`, written by rename).
- `lib/hubspot.py`: `Outage(SyncError)`; `check_portal(client: httpx.Client) -> None` (raises `ConfigError` when the account id differs from `HUBSPOT_PORTAL_ID`; the message prints neither id); `upsert(client: httpx.Client, object_name: str, id_property: str, records: Sequence[tuple[int, dict[str, str]]]) -> list[tuple[int, str]]` (batches of 100; returns the refused `(line, reason)`; a batch refused as a whole is resent row by row; 429 waits `Retry-After`, 5xx backs off, 5 attempts, then `Outage`; 401 and 403 raise `Outage` at once. An `Outage` message gives the status, the HubSpot category and correlation id when present, and what to check. A reject reason reads `HubSpot refused the row: <CATEGORY>`, followed by ` on property "<name>"` only when the replaced client's parsing already gives the property name; never HubSpot's free-text message, which can quote a value); `modified_since(client: httpx.Client, object_name: str, properties: Sequence[str], since: datetime) -> Iterator[dict[str, str | None]]` (search by last modified date, oldest first, paged by record id as the replaced client does); `client() -> httpx.Client` (base URL, bearer token from `HUBSPOT_TOKEN`, timeouts).

- [ ] **Step 1: failing tests** (`httpx.MockTransport`, `tmp_path`, no network)
  - `test_mapping.py`: `test_a_row_gives_the_mapped_properties` (the example mapping and a row give exactly `{"erp_id": "C001", "name": "Acme", "city": "Lyon", "annualrevenue": "1200"}` with a number converter on `ca_annuel`); `test_a_row_without_its_key_is_refused` (the message names the key column); `test_a_mapping_with_a_wrong_shape_fails_when_loaded` (missing `key`, empty `fields`, two columns to one property).
  - `test_hubspot.py`: `test_records_go_in_batches_of_100` (250 records give 3 calls of 100, 100, 50); `test_a_partly_refused_batch_gives_rejects_with_reasons` (line numbers and readable reasons with the category, no value); `test_a_429_is_retried_after_retry_after` (sleep injected, one retry, success); `test_a_batch_refused_as_a_whole_is_resent_row_by_row` (one bad row among three: two written, one reject); `test_an_outage_raises_after_five_attempts`.
- [ ] **Step 2:** Run `uv run pytest -q`. Expected: import errors.
- [ ] **Step 3:** Implement the modules above. `sleep` is a parameter with `time.sleep` as default wherever a wait happens.
- [ ] **Step 4:** Run the verification commands. Expected: 8 passed.
- [ ] **Step 5:** Commit: `feat!: replace the generic sync kit by a small library`

### Task 2: Flows, scheduler, container, README

**Files:**
- Create: `flows/__init__.py`, `flows/companies.py`, `flows/deals.py`, `scheduler.py`, `tests/test_flows.py`, `tests/fixtures/companies_sample.csv`, `docker/Dockerfile`, `docker/Dockerfile.dockerignore`, `docker/compose.yaml`, `Makefile`, `README.md`, `.gitlab-ci.yml`

**Interfaces:**
- Consumes: every function of Task 1.
- Produces: `flows.companies.run(client: httpx.Client | None = None) -> RunResult` and `flows.deals.run(since: datetime | None = None, client: httpx.Client | None = None) -> RunResult`, where `RunResult` is a named tuple `(read: int, sent: int, rejected: int)` defined in `lib/config.py`; each flow file ends with a `main()` behind `if __name__ == "__main__":` (`python -m flows.companies`, `python -m flows.deals --since 2026-01-01T00:00:00Z`).

The body of `flows/companies.py::run` reads in this order and stays under 40 lines: pick the oldest file; read and check it (unreadable: move to `failed/`, log, return); map each row, collecting rejects; in apply mode check the portal, upsert, move the file to `processed/`; write the rejects file; log one line.

- [ ] **Step 1: failing tests** in `tests/test_flows.py` (local folder under `tmp_path`, `httpx.MockTransport`)
  - `test_a_dry_run_sends_nothing_and_moves_nothing`: no HTTP call, the file still in `incoming/`, `RunResult(read=3, sent=0, rejected=1)` on the sample (one row has no key).
  - `test_an_apply_run_sends_moves_the_file_and_writes_the_rejects`: one upsert call with 2 inputs, the file in `processed/`, a rejects file with one line `3,the key column "code_client" is empty`.
  - `test_an_outage_leaves_the_file_in_place`: HubSpot answers 503 five times; `Outage` is raised, its message holds `503` and says the file stays; the file is still in `incoming/`.
  - `test_a_file_without_a_mapped_column_goes_to_failed`: no HTTP call, the file in `failed/`, the logged message names the file and the missing column.
  - `test_the_oldest_file_is_taken_first`.
  - `test_deals_writes_the_file_and_moves_the_cursor` and `test_deals_keeps_the_cursor_when_the_write_fails`.
  - `test_deals_without_a_cursor_asks_for_since`.
  - `test_an_expected_error_prints_one_line_and_no_traceback`: `main()` of the companies flow without `HUBSPOT_TOKEN` in apply mode exits 1; stderr is one line starting with `ERROR companies: environment variable HUBSPOT_TOKEN is not set`; no `Traceback`.
- [ ] **Step 2:** Run. Expected: import errors.
- [ ] **Step 3:** Implement the two flows, then `scheduler.py`: one `add_job` line per flow with its cron expression written in full, one worker so that one flow runs at a time, a failing flow is logged and the scheduler goes on, SIGTERM stops after the running flow.
- [ ] **Step 4:** Container: one image (uv, non-root user, `uv sync --frozen`), one Compose service running `python scheduler.py`, one named volume on `/app/var`, variables from `.env`. Makefile targets: `check` (ruff, mypy, pytest), `test`, `run` (`make run FLOW=companies`), `up`, `down`. `.gitlab-ci.yml`: lint, typecheck, test.
- [ ] **Step 5:** README, at most 130 lines: what a flow file looks like; how to add a flow (copy a flow file, write its mapping, add its line in `scheduler.py`); how to debug one flow on a laptop with a file in `var/incoming/`; dry run and apply; what happens to a refused row; a table "When it fails" (message family, what it means, what to do, where to look: `docker compose logs`, `var/rejects/`, `var/failed/`); a section "Go live" (private app token and scopes, `.env`, `known_hosts` for SFTP, a dry run on a real file, then `SYNC_WRITE_MODE=apply` and `make up`); the known limits of the design.
- [ ] **Step 6:** Run the verification commands. Expected: 17 passed (18 after the controller's fix commit: a file refused entirely goes to `failed/`).
- [ ] **Step 7:** Commit: `feat: add the two example flows, the scheduler and the container`

### Task 3: Scaffold, template test, repository wiring

**Files:**
- Modify: `claude/skill-sources/sync-new-project/scripts/scaffold.py`, `tests/test-sync-template.py`, `.github/workflows/ci.yml` (only if the step's command changes), `README.md` at the repository root (the lines describing the template), `docs/superpowers/specs/2026-12-23-sync-project-template-design.md`, `docs/superpowers/specs/2026-12-23-sync-template-production-readiness-design.md`, `docs/superpowers/plans/2026-12-23-sync-template-lot1-kit-and-skeleton.md` (one status line at the top of each: superseded on 2026-12-23 by the simple design)
- Delete: `claude/skill-sources/sync-new-project/scripts/kit_diff.py`
- Add to the commit as they are: `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md`, `docs/superpowers/plans/2026-12-23-sync-template-simple.md`

**Interfaces:**
- Produces: `python3 scaffold.py <project-name> <destination>` copies T, replaces `client-sync` and `client_sync` by the project name where they occur, writes nothing and exits 2 on a refused name. Name rule: `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, 2 to 41 characters. No file whose name starts with `.env` is copied except `.env.example`; `.venv`, caches and `var/` are not copied.

- [ ] **Step 1:** Rewrite `tests/test-sync-template.py` with these cases (fail first): the scaffolded project holds the expected files and no trace of the old kit (`kit/`, `flows.yaml`, `contracts/`); the project name replaces the placeholder; a bad name exits 2 and writes nothing; no environment file is copied (done on a copy of the skill folder, never in the real template); the budget holds (Python outside `tests/` at most 900 lines and 200 per file, `tests/` at most 350); the scaffolded project passes `uv run pytest -q` and `uv run ruff check .`.
- [ ] **Step 2:** Simplify `scaffold.py` to what the interface says; remove the manifest, the kit version checks and every name rule that existed only for the `kit` package.
- [ ] **Step 3:** Run `python3 tests/test-sync-template.py`, the three other repository tests under `tests/` that cover skills and agents, and `bash scrub-check.sh` on the changed files.
- [ ] **Step 4:** Commit: `feat: scaffold the simple sync template and enforce its size budget`

---

## What this leaves for later

Added only when a project needs it: an ERP reached by REST or SOAP, associations, a HubSpot private app checklist, the documentation and cartography folder, skills and agent instructions for sync projects.
