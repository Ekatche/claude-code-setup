# Sync Project Template — Lot 1 (contracts, kit core, skeleton, Docker) Implementation Plan

> Superseded on 2026-12-23 by the simple design: `docs/superpowers/specs/2026-12-23-sync-template-simple-design.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A template in the setup repository from which `scaffold.py` creates a runnable HubSpot ↔ ERP synchronization project: validated contracts, a Python kit, an example flow that runs in dry-run with no client system, and a Docker stack.

**Architecture:** Language-neutral contracts (`flows.yaml`, one mapping file per flow, JSON Schemas generated from the Pydantic models) drive a generic runner. The kit is a top-level `kit/` package copied into each project; every I/O sits behind a port (state, files, HubSpot, record source and target) with an in-memory or local adapter, so the whole test suite runs with no service. Client code lives in `src/client_sync/` in hexagonal layers.

**Tech Stack:** Python 3.13, uv, Pydantic v2, PyYAML, httpx, paramiko, psycopg 3, APScheduler, pytest, ruff, mypy, Docker Compose, Postgres.

**Spec:** `docs/superpowers/specs/2026-12-23-sync-project-template-design.md` (approved 2026-12-23). Read it before any task. This plan covers its section 6, lot 1.

## Global Constraints

- All code is written from scratch. Nothing is copied or ported from any existing project (spec §9).
- The setup repository is public: no client name, client data, portal id or hostname. Examples use the fictitious ERP "Acme ERP". `./scrub-check.sh <files>` must exit 0 on every file of this plan.
- Source file ≤ 300 lines (hard cap 500). Function ≤ 50 lines, at most 3 indentation levels. Typed code, `mypy --strict` clean.
- Three layers: declarative models with no I/O; pure logic; I/O adapters behind ports. No bare `dict[str, Any]` in pure logic beyond the record boundary types defined in Task 2.
- Fail closed: no `except Exception: pass`, no silent return on error. Errors are the typed ones of `kit/errors.py`.
- Never log a payload, a header or a secret. Never `eval` or `exec`.
- No write to HubSpot or to an ERP unless the write mode is `apply` (Task 8). Default is `dry_run`.
- The default test suite needs no running service and no network. Tests that need Postgres or SFTP carry `@pytest.mark.integration` and are deselected by default.
- Code, comments and identifiers in English.
- No file under `kit/` names the project package (`client_sync`): the scaffold renames that package everywhere outside `kit/` and keeps `kit/` byte-identical. The kit finds the package through `[tool.kit] project_package` in `pyproject.toml`.
- Before using a library API, read its current documentation (Context7, or the official site) — versions are resolved by `uv add` at execution time and pinned by `uv.lock`.
- Verification commands in this plan are bare (`uv run pytest`), never wrapped.
- Commits: decided by the owner on 2026-12-23 — one commit per task, on the dedicated branch, nothing pushed. Stage only the files of the task by path (`git add <paths>`), never `git add -A` or `git add .`: the working tree holds two modified files that do not belong to this work (`claude/agents/hubspot-specialist.md`, `claude/freshness.json`) and must not be committed or reverted.
- Work on the branch `feat/sync-project-template`, created from the tip of `feat/automation-skills-freshness-router` (not from `main`: `main` lacks the tests, the CI steps and the `cartographie` skill that Task 12 builds on).

Paths: `T` = `claude/skill-sources/sync-new-project/template`. All `kit/`, `src/`, `tests/` paths below are under `T` unless they start with `tests/test-sync-template.py`, `.github/`, `README.md` or `.gitignore` (setup repository root).

Deliberate deviations from the sketches of spec §5.3 and §5.4 (the spec says the schema is the reference): window durations are integers in seconds (`overlap_seconds`, `max_seconds`), not strings like `5m`; a flow has no `target` block, the target follows from `direction`; `associations` is not in the mapping schema of this lot and arrives with the HubSpot lot.

Spec alignment (2026-12-23). The spec on disk was revised after this plan was drafted; where the two differ the spec wins. The tasks below were amended for what the spec puts in lot 1 (§6, §8): cross-flow validation and write-back feasibility (Task 2), a key assigned by the target (Tasks 3, 8, 9), SQL migrations, lease locks, object-scoped hashes and the `expired` dead-letter state (Task 4), batch failure isolation and merge detection (Task 7), the abort threshold (Tasks 2, 8), the two modes of `after` (Tasks 2, 10), the account check before any HubSpot write (Task 9).

Files NOT touched: everything outside `claude/skill-sources/sync-new-project/`, `tests/test-sync-template.py`, `.github/workflows/ci.yml`, `README.md`, `.gitignore`. No `SKILL.md` is written in this lot (lot 4), so `bootstrap.sh` and the skill tests are unchanged. Symbols replaced: none (new code only). ADR invariants: none — this repository has no `docs/adrs/`; the spec holds the decisions.

## Review Focus

Inputs the spec implies and that will bite a user first. Each has a test in the task named.

1. A CSV file exported by an ERP in `latin-1` with `;` and a BOM-less header → decoded with the flow's `source.encoding` and `source.delimiter`; a file that does not decode is moved to `failed/` whole, with one dead letter, and the run continues with the next file (Task 5).
2. A file still being uploaded → a file whose name ends in `.tmp` or `.part`, or modified less than `source.min_age_seconds` ago, is not read in this run (Task 5).
3. The same reconciliation key twice in one batch → the later row is rejected with reason `duplicate_key_in_batch`; the batch is still sent (Task 8).
4. HubSpot answers `207` with some rows in error → those rows become dead letters, the others count as written, the run is `partial`, the cursor still advances (Task 7, Task 8).
5. A run that crashes mid-way → the cursor is not advanced, the lock is released, and running again writes nothing twice (Task 8).

---

### Task 1: Project skeleton, errors, logging

**Files:**
- Create: `T/pyproject.toml`, `T/Makefile`, `T/.gitignore`, `T/.env.example`, `T/README.md`
- Create: `T/kit/__init__.py`, `T/kit/errors.py`, `T/kit/observability/__init__.py`, `T/kit/observability/log.py`
- Create: `T/src/client_sync/__init__.py` and empty packages `domain/`, `application/ports/`, `application/use_cases/`, `infrastructure/`, `entrypoints/`
- Test: `T/tests/kit/test_log.py`
- Modify: `.gitignore` (setup repository)

**Interfaces:**
- Produces: `kit.errors` — `KitError(Exception)`; `ContractError(KitError)` with `.problems: list[str]`; `RowRejected(KitError)` with `.reason: str` (a snake_case code) and `.detail: str`; `TransportError(KitError)`; `HubSpotError(KitError)` with `.status: int` and `.category: str`; `WriteNotAllowed(KitError)`; `RunAborted(KitError)` with `.reason: str`.
- Produces: `kit.observability.log.get_logger(name: str) -> logging.Logger` (JSON lines on stdout) and `redact(fields: Mapping[str, object]) -> dict[str, object]`.

- [ ] **Step 1: Create the skeleton.** `pyproject.toml`: project name `client-sync`, `requires-python = ">=3.13"`, runtime dependencies added with `uv add pydantic pyyaml httpx paramiko "psycopg[binary]" apscheduler`, dev group `uv add --dev pytest ruff mypy types-pyyaml types-paramiko`. Pytest config: `pythonpath = [".", "src"]`, `testpaths = ["tests"]`, `markers = ["integration: needs a running service"]`, `addopts = "-m 'not integration'"`. Ruff line length 100. Mypy `strict = true`, packages `kit` and `client_sync`. A `[tool.kit]` table with `project_package = "client_sync"` (Task 10 reads it).
- [ ] **Step 2: Makefile targets**, each one line: `check` (`uv run ruff check . && uv run mypy && uv run pytest`), `test`, `integration` (`uv run pytest -m integration`), `validate` (`uv run python -m kit validate`), `up`, `dev`, `down` (Task 11 fills the compose commands).
- [ ] **Step 3: `.env.example`** with every variable name of Task 8's `Settings` and an empty or harmless value. `.gitignore`: `.env`, `.venv/`, `__pycache__/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`, `var/`, `hubspot-app/src/hsprofile.*.json`.
- [ ] **Step 4: Setup repository `.gitignore`** — add `claude/skill-sources/sync-new-project/template/.venv/` and the three cache folders under that path. `uv.lock` of the template IS committed.
- [ ] **Step 5: Write the failing test** `tests/kit/test_log.py`:

```python
def test_redact_masks_sensitive_keys_and_drops_payloads():
    out = redact({"flow": "f1", "authorization": "Bearer abc", "token": "abc",
                  "password": "p", "payload": {"email": "a@b.c"}, "rows": 3})
    assert out == {"flow": "f1", "authorization": "***", "token": "***",
                   "password": "***", "payload": "***", "rows": 3}

def test_logger_emits_one_json_object_per_line(capsys):
    get_logger("t").info("run_done", extra={"fields": {"flow": "f1", "token": "x"}})
    line = json.loads(capsys.readouterr().out.strip())
    assert line["event"] == "run_done" and line["flow"] == "f1" and line["token"] == "***"
```

- [ ] **Step 6: Run** `uv run pytest tests/kit/test_log.py -v` → FAIL (import error).
- [ ] **Step 7: Implement `kit/errors.py` and `kit/observability/log.py`.** Sensitive keys, matched case-insensitively as substrings: `authorization`, `token`, `secret`, `password`, `key`, `cookie`, `payload`, `body`, `headers`.
- [ ] **Step 8: Run** `uv run pytest tests/kit/test_log.py -v` → PASS; `uv run ruff check . && uv run mypy` → clean.
- [ ] **Step 9: Commit** — `feat: add sync template skeleton, typed errors and redacting logger`

### Task 2: Contracts — models, loader, generated schemas, example files

**Files:**
- Create: `T/kit/contracts/__init__.py`, `models.py`, `loader.py`, `schema.py`
- Create: `T/flows.yaml`, `T/mappings/acme-companies-to-hubspot.yaml`, `T/mappings/hubspot-deals-to-acme.yaml`
- Create (generated, committed): `T/contracts/flows.schema.json`, `T/contracts/mapping.schema.json`
- Test: `T/tests/kit/test_contracts.py`

**Interfaces:**
- Produces (all Pydantic models, `frozen=True`, `extra="forbid"`):
  - `Direction = Literal["erp_to_hubspot", "hubspot_to_erp"]`, `System = Literal["erp", "hubspot"]`
  - `Trigger(type: Literal["schedule","webhook","manual"], cron: str | None, timezone: str = "Europe/Paris")` — `cron` has five fields when present. A `schedule` trigger needs a `cron` unless the flow lists `after` (a chained flow, spec §5.3); that rule is checked on `Flow`.
  - `Window(overlap_seconds: int = 300, max_seconds: int = 604800)`
  - `AbortPolicy(reject_ratio: float = 0.5, min_rows: int = 20, consecutive: int = 50)` — the systemic-failure threshold of spec §5.3.
  - `Source(transport: Literal["sftp","local","rest","hubspot"], format: Literal["csv","json"] | None, pattern: str | None, encoding: str = "utf-8", delimiter: str = ";", min_age_seconds: int = 60)`
  - `Flow(id: str, direction: Direction, mapping: str, source: Source, trigger: Trigger, window: Window, operations: frozenset[Literal["create","update"]], enabled: bool = True, lock: bool = True, after: tuple[str, ...] = (), on_row_error: Literal["dead_letter"] = "dead_letter", abort: AbortPolicy = AbortPolicy(), after_max_age_seconds: int = 86400, write_back_target: str | None = None)` — `id` matches `^[a-z][a-z0-9-]{1,60}$`.
  - `FlowsFile(version: Literal[1], flows: tuple[Flow, ...])`
  - `ObjectRef(hubspot: str, erp: str)`, `Key(hubspot: str, erp: str, transforms: tuple[str, ...] = ())` (the source key is always stripped, then goes through these transforms; no field rule may name a key property), `WriteBack(erp: str | None = None, hubspot: str | None = None)`
  - `FieldRule(hubspot: str, erp: str, owner: System, write: Literal["always","if_empty"] = "always", required: bool = False, transforms: tuple[str, ...] = (), map: dict[str, str] | None = None, on_unmapped: Literal["reject_row","skip_field","default"] = "reject_row", default: str | None = None)`
  - `MappingFile(version: Literal[1], flow: str, object: ObjectRef, key: Key, write_back: WriteBack | None, fields: tuple[FieldRule, ...])`
  - `SourceRow = Mapping[str, str | None]` and `TargetValues = dict[str, str | None]` (the only record types that cross layers).
- Produces: `load_flows(path: Path) -> FlowsFile`, `load_mapping(path: Path) -> MappingFile`, `validate_project(root: Path) -> list[str]` (empty list = valid; never raises on a contract problem), `export_schemas(dest: Path) -> None`.

- [ ] **Step 1: Write the example files.** `flows.yaml` holds two flows: `acme-companies-to-hubspot` (`erp_to_hubspot`, source `sftp` csv, pattern `incoming/companies_*.csv`, `encoding: latin-1`, schedule `*/15 8-18 * * 1-5`) and `hubspot-deals-to-acme` (`hubspot_to_erp`, source `hubspot`, schedule `0 * * * *`, `after: [acme-companies-to-hubspot]`). Mapping 1: object `companies`/`customer`, key `acme_customer_id`/`customer_code`, fields `name`←`company_name` (required, `trim`), `country`←`country_code` (map `FR`→`France`, `BE`→`Belgium`, `on_unmapped: reject_row`), `phone`←`phone` (`write: if_empty`). Mapping 2: object `deals`/`order`, key `acme_order_id`/`order_number`, `write_back: {hubspot: acme_order_id}`, fields `dealname`→`label` and `amount`→`total` (`to_number`), owner `hubspot`.
- [ ] **Step 2: Write the failing tests** `tests/kit/test_contracts.py`:

```python
ROOT = Path(__file__).resolve().parents[2]

def test_example_project_is_valid():
    assert validate_project(ROOT) == []

def test_committed_schemas_match_the_models(tmp_path):
    export_schemas(tmp_path)
    for name in ("flows.schema.json", "mapping.schema.json"):
        assert (tmp_path / name).read_text() == (ROOT / "contracts" / name).read_text()

@pytest.mark.parametrize("mutation, expected", [
    (lambda f: f["flows"][0].update(id="Bad Id"), "id"),
    (lambda f: f["flows"][0]["trigger"].pop("cron"), "cron"),
    (lambda f: f["flows"][0]["trigger"].update(cron="* * *"), "cron"),
    (lambda f: f["flows"][1].update(after=["no-such-flow"]), "no-such-flow"),
    (lambda f: f["flows"][0].update(after=["hubspot-deals-to-acme"]), "cycle"),
    (lambda f: f["flows"][0].update(mapping="mappings/missing.yaml"), "missing.yaml"),
    (lambda f: f["flows"].append(dict(f["flows"][0])), "duplicate"),
    (lambda f: f["flows"][0].update(surprise=1), "surprise"),
])
def test_invalid_flows_are_reported_not_raised(project_copy, mutation, expected):
    edit_yaml(project_copy / "flows.yaml", mutation)
    problems = validate_project(project_copy)
    assert problems and any(expected in p for p in problems)

def test_mapping_must_name_its_flow_and_known_transforms(project_copy):
    edit_yaml(project_copy / "mappings/acme-companies-to-hubspot.yaml",
              lambda m: m["fields"][0].update(transforms=["no_such_transform"]))
    assert any("no_such_transform" in p for p in validate_project(project_copy))

def test_default_is_required_when_on_unmapped_is_default(project_copy): ...
def test_empty_file_and_non_mapping_yaml_are_reported(project_copy): ...
def test_flows_on_one_object_must_agree_on_key_owner_and_maps(project_copy): ...   # a second mapping on companies/customer, three mutations
def test_write_back_to_a_file_source_needs_a_write_back_target(project_copy): ...
def test_schedule_without_cron_is_valid_only_for_a_chained_flow(project_copy): ...
```

  `project_copy` (in `tests/conftest.py`) copies `flows.yaml`, `mappings/` and `contracts/` to `tmp_path`; `edit_yaml(path, fn)` loads, mutates, dumps.
- [ ] **Step 3: Run** `uv run pytest tests/kit/test_contracts.py -v` → FAIL.
- [ ] **Step 4: Implement `models.py`, `loader.py`, `schema.py`.** YAML is read with `yaml.safe_load`. `validate_project` collects: model errors as `"<file>: <field path>: <message>"`, duplicate ids, unknown or cyclic `after`, missing mapping file, `mapping.flow` ≠ the flow that references it, unknown transform name (registry of Task 3 — until Task 3 exists, check against a module-level `KNOWN_TRANSFORMS: frozenset[str]` in `kit/contracts/loader.py` that Task 3 replaces with the registry), `default` missing when `on_unmapped == "default"`; and the cross-flow rules of spec §5.4, for mappings that share the same `object` pair: `key` must be equal; a field pair (`hubspot`, `erp`) must have the same `owner` in every mapping; its `map` must be equal between flows of the same direction and the exact inverse between opposite directions; a `write_back` that names the flow's source side is refused when the source transport is `sftp` or `local` and the flow has no `write_back_target`. `export_schemas` writes `model_json_schema()` of `FlowsFile` and `MappingFile` with `json.dumps(..., indent=2, sort_keys=True)` and a trailing newline.
- [ ] **Step 5: Generate the schemas** — `uv run python -c "from pathlib import Path; from kit.contracts.schema import export_schemas; export_schemas(Path('contracts'))"`.
- [ ] **Step 6: Run** `uv run pytest tests/kit/test_contracts.py -v` → PASS; ruff and mypy clean.
- [ ] **Step 7: Commit** — `feat: add flow and mapping contracts with generated JSON Schemas`

### Task 3: Mapping engine and transform registry

**Files:**
- Create: `T/kit/mapping/__init__.py`, `transforms.py`, `engine.py`
- Create: `T/src/client_sync/domain/transforms.py` (empty registration point with one documented example, `acme_customer_code`)
- Modify: `T/kit/contracts/loader.py` (use the registry instead of `KNOWN_TRANSFORMS`; delete that constant)
- Test: `T/tests/kit/test_mapping.py`

**Interfaces:**
- Consumes: `MappingFile`, `FieldRule`, `Direction`, `SourceRow`, `TargetValues`, `RowRejected`.
- Produces: `transforms.register(name: str) -> Callable[[Transform], Transform]`, `transforms.get(name: str) -> Transform`, `transforms.names() -> frozenset[str]`, `Transform = Callable[[str], str]`. Built-ins: `trim`, `upper`, `lower`, `collapse_spaces`, `to_number` (accepts `1 234,50` and `1234.50`, returns `1234.5`; raises `RowRejected("invalid_number", ...)`), `to_iso_date` (accepts `DD/MM/YYYY` and `YYYY-MM-DD`; raises `RowRejected("invalid_date", ...)`).
- Produces: `MappedRecord(key: str | None, values: TargetValues, if_empty: frozenset[str])` (frozen dataclass; `key` is `None` only for a record whose key the target assigns, see the rules) and `apply_mapping(mapping: MappingFile, row: SourceRow, direction: Direction) -> MappedRecord`.

Rules `apply_mapping` implements (spec §5.4): the source side is `erp` for `erp_to_hubspot`, `hubspot` otherwise. A field is written only when `rule.owner` is the source side; other fields are ignored. The key is read from the source-side key name; empty or missing → `RowRejected("missing_key")`, except when `mapping.write_back` names the source side with the same property as the source-side key: the target assigns that key on create and it is written back (spec §5.4), so the record is mapped with `key=None`. Empty source value: `required` → `RowRejected("missing_required_field", detail=<target field>)`, otherwise the target value is `None`. Transforms run in order, then `map`; a value absent from `map` follows `on_unmapped` (`reject_row` → `RowRejected("unmapped_value", detail=<target field>)`; the detail never contains the value). The key property of the target side is always included in `values`. `if_empty` lists the target fields whose rule says `write: if_empty`.

- [ ] **Step 1: Write the failing tests** `tests/kit/test_mapping.py`, one test per rule above, on the example mapping files. Core cases:

```python
def test_erp_row_becomes_hubspot_values():
    rec = apply_mapping(M1, {"customer_code": "C001", "company_name": "  Acme  ",
                             "country_code": "FR", "phone": "0102"}, "erp_to_hubspot")
    assert rec.key == "C001"
    assert rec.values == {"acme_customer_id": "C001", "name": "Acme",
                          "country": "France", "phone": "0102"}
    assert rec.if_empty == frozenset({"phone"})

def test_unmapped_value_rejects_the_row_without_leaking_it():
    with pytest.raises(RowRejected) as e:
        apply_mapping(M1, {"customer_code": "C1", "company_name": "A", "country_code": "ZZ"}, "erp_to_hubspot")
    assert e.value.reason == "unmapped_value" and "ZZ" not in e.value.detail

def test_fields_owned_by_the_target_side_are_not_written(): ...
def test_missing_key_and_blank_key_are_rejected(): ...
def test_blank_key_is_allowed_when_the_target_assigns_it(): ...   # M2, a deal with no acme_order_id -> rec.key is None
def test_to_number_accepts_french_and_plain_formats(): ...
def test_unknown_transform_name_raises_contract_error(): ...
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** `transforms.py` then `engine.py`. **Step 4: Run** `uv run pytest tests/kit -v` → PASS (Task 2 tests included); ruff, mypy clean.
- [ ] **Step 5: Commit** — `feat: add mapping engine and named transform registry`

### Task 4: State store — port, in-memory adapter, Postgres adapter

**Files:**
- Create: `T/kit/state/__init__.py`, `port.py`, `memory.py`, `postgres.py`, `migrations/0001_init.sql`
- Test: `T/tests/kit/state_contract.py` (shared assertions), `T/tests/kit/test_state_memory.py`, `T/tests/kit/test_state_postgres.py` (integration)

**Interfaces:**
- Produces, in `port.py`:
  - `RunStatus = Literal["success","partial","failed"]`
  - `DeadLetter(id: int, flow_id: str, key: str | None, reason: str, source_ref: str, status: Literal["pending","replayed","expired"], created_at: datetime, closed_at: datetime | None)` — `source_ref` is an opaque pointer built by the source adapter (file name, file digest and line, or `"<object>:<source id>"`). No record content, ever (spec §5.5).
  - `RunSummary(flow_id: str, started_at: datetime, finished_at: datetime, status: RunStatus, read: int, written: int, skipped_unchanged: int, rejected: int, dry_run: bool)`
  - `class StateStore(Protocol)`: `get_cursor(flow_id) -> datetime | None`; `set_cursor(flow_id, value: datetime) -> None`; `acquire_lock(flow_id, ttl_seconds: int) -> str | None` (a lease token; `None` when the lock is held); `release_lock(flow_id, token: str) -> None` (frees only the lease that holds this token); `renew_lock(flow_id, token: str, ttl_seconds: int) -> bool` (extends the lease that holds this token and returns `True`; returns `False`, and changes nothing, when the lease expired or another run holds the lock); `last_hash(scope: str, key: str) -> str | None`; `save_hashes(scope: str, hashes: Mapping[str, str]) -> None` (`scope` is chosen by the caller: Task 8 uses the object pair and the source side, so flows on the same object share their hashes); `add_dead_letter(flow_id, key: str | None, reason: str, source_ref: str) -> int` (idempotent: a pending dead letter with the same `flow_id` and `source_ref` is returned, not duplicated); `list_dead_letters(flow_id, *, pending_only: bool = True) -> list[DeadLetter]`; `mark_replayed(dead_letter_id: int) -> None`; `mark_expired(dead_letter_id: int) -> None`; `record_run(summary: RunSummary) -> None`; `last_run(flow_id) -> RunSummary | None` (the most recent recorded run); `seen_file(flow_id, digest: str) -> bool`; `remember_file(flow_id, digest: str, name: str) -> None` (per flow: the same bytes delivered to two flows are processed by both).
  - `InMemoryStateStore(clock: Callable[[], datetime])` and `PostgresStateStore(dsn: str)` with `ensure_schema() -> None`.

- [ ] **Step 1: Write `state_contract.py`** — functions taking a `StateStore` and asserting behaviour: cursor round-trip and `None` first; a second `acquire_lock` returns `None` until `release_lock` with the right token, and returns a new token once `ttl_seconds` has passed (a crashed run does not block forever); `release_lock` with a stale token does not free the lock a later run took; `renew_lock` with the holder's token pushes the expiry back and returns `True`, and returns `False` for a stale token or after expiry; hashes round-trip per `(scope, key)`; a dead letter is listed until `mark_replayed` or `mark_expired`; adding the same pending `(flow_id, source_ref)` twice gives one dead letter; `seen_file` is `False` then `True`, and stays `False` for another flow; `last_run` returns the latest summary, `None` first.
- [ ] **Step 2: Write** `test_state_memory.py` (calls every contract function with `InMemoryStateStore` and a fake clock) and `test_state_postgres.py` (same functions, `@pytest.mark.integration`, DSN from `DATABASE_URL`, each test in a schema it drops).
- [ ] **Step 3: Run** `uv run pytest tests/kit/test_state_memory.py -v` → FAIL. **Step 4: Implement** `port.py`, `memory.py`. **Step 5: Run** → PASS.
- [ ] **Step 6: Implement `migrations/0001_init.sql` and `postgres.py`.** `ensure_schema()` applies, in file-name order and each in its own transaction, the migrations not yet listed in the table `sync_schema_migration` (spec §5.5). Tables `sync_cursor`, `sync_lock(flow_id, token, expires_at)`, `sync_hash`, `sync_dead_letter`, `sync_run`, `sync_file`; every statement parameterized, no string-built SQL. `acquire_lock` is one `INSERT ... ON CONFLICT (flow_id) DO UPDATE ... WHERE sync_lock.expires_at < now()` and returns the new token when a row was written, `None` otherwise.
- [ ] **Step 7: Run** `uv run pytest tests/kit -v` → PASS (Postgres tests deselected); ruff, mypy clean. The Postgres tests are run in Task 11, once the stack exists.
- [ ] **Step 8: Commit** — `feat: add state store port with in-memory and Postgres adapters`

### Task 5: File transport — local adapter, CSV reader, SFTP adapter

**Files:**
- Create: `T/kit/transports/__init__.py`, `files.py`, `local.py`, `csv_reader.py`, `sftp.py`
- Test: `T/tests/kit/test_files_local.py`, `T/tests/kit/test_csv_reader.py`, `T/tests/kit/test_files_sftp.py` (integration)

**Interfaces:**
- Produces, in `files.py`: `RemoteFile(name: str, size: int, modified_at: datetime)`; `class FileTransport(Protocol)`: `list(pattern: str) -> list[RemoteFile]` (sorted by `modified_at` then name); `read(name: str) -> bytes`; `write_atomic(name: str, data: bytes) -> None` (writes `<name>.tmp` then renames); `move(name: str, folder: Literal["processed","failed"]) -> str` (returns the archived name, prefixed with a UTC timestamp `YYYYMMDDTHHMMSSZ_`). A name is `[<folder>/]<file>` relative to the transport root: at most one folder segment, each segment a plain name (no `..`, no `\`, no NUL, never absolute), and a folder segment that is a symbolic link is refused. `list` takes a pattern of the same shape, with wildcards in the file segment only (`incoming/companies_*.csv`), and returns names with their folder; a pattern or name of another shape is `TransportError`, never an empty result; a file whose name `read` would refuse is not listed. `move("incoming/x.csv", "processed")` archives to `<root>/processed/` (a sibling of the inbox folder, not inside it) and returns `processed/<timestamp>_x.csv`, which `read` and `list` accept.
- Produces: `ready_files(files: list[RemoteFile], *, now: datetime, min_age_seconds: int) -> list[RemoteFile]` — drops names ending in `.tmp` or `.part` and files younger than `min_age_seconds` (Review Focus 2).
- Produces: `LocalFileTransport(root: Path)`; `SftpFileTransport(host, port, username, *, password: str | None, private_key_path: Path | None, root: str, known_hosts_path: Path)`. Host keys are verified against `known_hosts_path`; an unknown host key is refused (`TransportError`), never auto-accepted. `MAX_FILE_BYTES = 50 * 1024 * 1024`; a larger file raises `TransportError("file_too_large")`.
- Produces, in `csv_reader.py`: `ParsedRow(line: int, values: SourceRow)`, `RejectedRow(line: int, reason: str)` and `read_csv(data: bytes, *, encoding: str, delimiter: str) -> Iterator[ParsedRow | RejectedRow]` — header row required; a BOM is stripped; blank lines skipped; `line` is the 1-based line in the file; an undecodable file raises `TransportError("undecodable_file")`; a row whose cell count differs from the header's (more or fewer cells) is yielded as `RejectedRow(line, "malformed_row")` and the iteration continues with the next row: one bad row never stops a file, and a line cut by a truncated upload is never read as empty values.

- [ ] **Step 1: Write the failing tests.** `test_files_local.py` on `tmp_path`: list by glob pattern and order; `write_atomic` leaves no `.tmp`; `move` puts the file under `processed/` with the timestamp prefix and returns that name; a path that escapes the root (`../x`) raises `TransportError`; `ready_files` drops `.tmp`, `.part` and young files. `test_csv_reader.py`: a `latin-1` file with `;` and accents decodes with `encoding="latin-1"` (Review Focus 1); the same bytes with `encoding="utf-8"` raise `TransportError("undecodable_file")`; UTF-8 BOM is stripped from the first header; line numbers skip blank lines correctly; too many cells or too few cells → one `RejectedRow(line, "malformed_row")`, and the rows after it are still yielded; empty cells become `None`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** `files.py`, `local.py`, `csv_reader.py` (stdlib `csv`). **Step 4: Run** → PASS.
- [ ] **Step 5: Implement `sftp.py`** with paramiko, same contract; write `test_files_sftp.py` (integration, against the `sftp` service of `compose.dev.yaml`: list, read, atomic write, move).
- [ ] **Step 6: Run** `uv run pytest tests/kit -v` → PASS; ruff, mypy clean.
- [ ] **Step 7: Commit** — `feat: add file transport port with local and SFTP adapters and CSV reader`

### Task 6: HTTP core and REST transport

**Files:**
- Create: `T/kit/http/__init__.py`, `retry.py`; `T/kit/transports/rest.py`
- Test: `T/tests/kit/test_http_retry.py`, `T/tests/kit/test_rest.py`

**Interfaces:**
- Produces, in `retry.py`: `RetryPolicy(max_attempts: int = 5, base_delay: float = 0.5, max_delay: float = 30.0)`; `send_with_retry(client: httpx.Client, request: httpx.Request, *, policy: RetryPolicy, idempotent: bool, sleep: Callable[[float], None]) -> httpx.Response`.
- Produces, in `rest.py`: `HttpJsonClient(base_url: str, *, token: str | None, client: httpx.Client | None = None, policy: RetryPolicy = RetryPolicy(), sleep: Callable[[float], None] = time.sleep, allow_insecure_http: bool = False)` with `get_json(path, params) -> JsonValue`, `send_json(method: Literal["POST","PUT","PATCH"], path, body, *, idempotent: bool) -> JsonValue`. `JsonValue` is a recursive type alias defined here.

Retry rules: `429` is retried for every request, waiting `Retry-After` seconds when the header is present. `5xx` and connection errors are retried only when `idempotent` is true — a non-idempotent create is never replayed after an ambiguous failure. Delay otherwise is exponential from `base_delay`, capped at `max_delay`. After `max_attempts`, raise `TransportError` carrying the status: `TransportError(message, *, status: int | None = None)` in `kit/errors.py`, so a caller separates a record-level refusal (a `4xx` other than `401`, `403`, `429`) from an outage (no status, `5xx`, an exhausted `429`) and from a credential failure (`401`, `403`) without reading the message. TLS verification is never disabled; `HttpJsonClient` has no parameter to turn it off. A `base_url` must be `https://`; `http://` is accepted only with `allow_insecure_http=True` (the composition root passes it only when `SYNC_ENV` is `dev`, for the local ERP stub); any other scheme, or a URL carrying user information, is refused. A `path` is checked against an allow-list, not a deny-list: one or more segments of unreserved characters only (`A-Z a-z 0-9 . _ ~ -`), each preceded by `/`, no empty segment and no final `/` (an empty record id must not address the collection), and no segment equal to `.` or `..`. A percent sign is not allowed, so no encoding of a separator or of a dot can pass; a record id holding any other character cannot be sent in a path and is refused before any request (the caller reports it as a row error).

- [ ] **Step 1: Write the failing tests** with `httpx.MockTransport` and a recording fake `sleep`: `429` then `200` → one retry, slept the `Retry-After` value; `503` on an idempotent request → retried; `503` on a non-idempotent request → raised at once, exactly one call; five `429` in a row → `TransportError`, four sleeps; the `Authorization` header never appears in an exception message.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS; ruff, mypy clean.
- [ ] **Step 5: Commit** — `feat: add HTTP retry core and JSON REST client`

### Task 7: HubSpot — port, rate limiter, client, fake

**Files:**
- Create: `T/kit/hubspot/__init__.py`, `port.py`, `limiter.py`, `client.py`, `fake.py`
- Test: `T/tests/kit/test_hubspot_limiter.py`, `T/tests/kit/test_hubspot_client.py`, `T/tests/kit/test_hubspot_fake.py`

**Interfaces:**
- Consumes: `send_with_retry`, `RetryPolicy`, `HubSpotError`, `TargetValues`.
- Produces, in `port.py`:
  - `UpsertInput(key: str, values: TargetValues)`; `UpsertOutcome(key: str, hubspot_id: str | None, created: bool, error: str | None)` — `error` is a category code, never the API message body.
  - `HubSpotRecord(hubspot_id: str, properties: dict[str, str | None], modified_at: datetime, merged_from: tuple[str, ...] = ())` — `merged_from` holds the ids of the records merged into this one
  - `class HubSpotPort(Protocol)`: `account_id() -> int`; `batch_upsert(object_type: str, id_property: str, inputs: Sequence[UpsertInput]) -> list[UpsertOutcome]`; `batch_read_by_key(object_type: str, id_property: str | None, keys: Sequence[str], properties: Sequence[str]) -> dict[str, dict[str, str | None]]` (`id_property=None` reads by HubSpot record id; the result is keyed by the requested value even when HubSpot answers with another id after a merge); `update(object_type: str, hubspot_id: str, values: TargetValues) -> None`; `search_modified_since(object_type: str, since: datetime, until: datetime, properties: Sequence[str]) -> Iterator[HubSpotRecord]`.
- Produces: `RateLimiter(per_10s: int, search_per_second: int = 5, *, clock: Callable[[], float], sleep: Callable[[float], None])` with `acquire(kind: Literal["api","search"]) -> None` and `observe(headers: Mapping[str, str]) -> None`; `HubSpotClient(token: str, *, per_10s: int = 100, client: httpx.Client | None = None, ...)`; `FakeHubSpot(account: int = 1)` implementing `HubSpotPort` in memory, with `.records[object_type][key]` readable by tests.

Facts to honour (spec §3 table; re-read the linked pages before coding): batches of at most 100 inputs; Search at most 5 requests per second and 10,000 results per query; batch upsert takes a unique-value `idProperty`; result order is not guaranteed, so outcomes are matched by the key property returned in each result; a `207` answer carries per-row errors. The API path version is one module constant. Search paging is by record id, never by offset: each query carries the window filters plus `hs_object_id` greater than the last id seen, sorted by `hs_object_id` ascending, 200 per page, with no `after` cursor — an offset skips a record when another one leaves the window during paging, and paging by id also never meets the 10,000-result ceiling. The endpoint that returns the account id of a token must be confirmed in the documentation before use. Failure isolation (spec §5.5): a batch refused as a whole with `400` or `409` (one bad input, a uniqueness conflict) is split in two and each half is sent again, down to single inputs, so the bad record gets its own error outcome and the others are written. Merge detection (spec §5.5): reads ask for `hs_merged_object_ids`; a record read by id that comes back under another id is logged as `hubspot_record_merged` with the two ids and no value. Confirm both behaviours in the documentation before coding.

- [ ] **Step 1: Write the failing limiter tests** (fake clock, recording sleep): the 101st `api` acquire inside 10 s sleeps until the window frees; the 6th `search` acquire inside one second sleeps; `observe({"X-HubSpot-RateLimit-Remaining": "0", "X-HubSpot-RateLimit-Interval-Milliseconds": "10000"})` makes the next acquire wait.
- [ ] **Step 2: Write the failing client tests** (`httpx.MockTransport`):

```python
def test_upsert_splits_into_batches_of_100(): ...          # 250 inputs -> 3 requests of 100, 100, 50
def test_outcomes_are_matched_by_key_not_by_position():     # response rows reversed
    out = client.batch_upsert("companies", "acme_customer_id", [UpsertInput("A", {...}), UpsertInput("B", {...})])
    assert [(o.key, o.hubspot_id) for o in out] == [("A", "11"), ("B", "22")]
def test_207_marks_only_the_failed_rows():                  # Review Focus 4
    assert [o.error for o in out] == [None, "validation_error"]
def test_401_raises_hubspot_error_with_category_auth(): ...
def test_a_refused_batch_is_split_until_the_bad_input_is_isolated(): ...   # 4 inputs, 400 while the batch holds key "C" -> A, B, D written, C has an error
def test_read_by_id_reports_a_merged_record(): ...
def test_search_pages_by_record_id_and_never_by_offset(): ...          # no `after` in any request body
def test_a_record_leaving_the_window_mid_paging_skips_no_other_record(): ...
def test_token_is_sent_as_bearer_and_never_logged(capsys): ...   # kit loggers do not propagate: read stdout
```

- [ ] **Step 3: Run** → FAIL. **Step 4: Implement** `port.py`, `limiter.py`, `client.py`. Upsert requests are idempotent for retry; nothing else is assumed idempotent.
- [ ] **Step 5: Write `test_hubspot_fake.py`** (upsert creates then updates, `created` flag, `batch_read_by_key` returns only requested properties, a duplicate key inside one call raises `HubSpotError(category="duplicate_in_batch")` as the real API refuses it; `update` and reads by record id work on the same store) and **implement `fake.py`.**
- [ ] **Step 6: Run** `uv run pytest tests/kit -v` → PASS; ruff, mypy clean.
- [ ] **Step 7: Commit** — `feat: add HubSpot port, rate limiter, HTTP client and in-memory fake`

### Task 8: Runner — settings, write mode, one flow end to end

**Files:**
- Create: `T/kit/settings.py`; `T/kit/runner/__init__.py`, `ports.py`, `write_mode.py`, `run.py`, `report.py`
- Test: `T/tests/kit/test_write_mode.py`, `T/tests/kit/test_run_flow.py`, `T/tests/kit/fakes.py`

**Interfaces:**
- Consumes: `Flow`, `MappingFile`, `apply_mapping`, `MappedRecord`, `StateStore`, `RunSummary`, `RowRejected`, `WriteNotAllowed`.
- Produces, in `settings.py`: `Settings` (Pydantic, frozen) and `Settings.from_env(environ: Mapping[str, str]) -> Settings`. Variables: `SYNC_ENV` (`dev`|`sandbox`|`production`, default `dev`), `SYNC_WRITE_MODE` (`dry_run`|`apply`, default `dry_run`), `HUBSPOT_ACCESS_TOKEN`, `HUBSPOT_PORTAL_ID` (int), `HUBSPOT_LIMIT_PER_10S` (default 100), `DATABASE_URL`, `FILE_TRANSPORT` (`local`|`sftp`, default `local`), `FILE_ROOT` (default `var/files`), `SFTP_HOST`, `SFTP_PORT`, `SFTP_USERNAME`, `SFTP_PASSWORD`, `SFTP_PRIVATE_KEY_PATH`, `SFTP_KNOWN_HOSTS_PATH`, `ERP_BASE_URL`, `ERP_API_TOKEN`. An empty value is read as unset (a copied `.env.example` must load: `HUBSPOT_PORTAL_ID=` and `SFTP_PORT=` are empty there). `repr(Settings)` shows no secret value.
- Produces, in `write_mode.py`: `WriteMode = Literal["dry_run","apply"]`; `resolve_write_mode(settings: Settings, *, manual: bool, apply_flag: bool) -> WriteMode` — scheduled run: the environment's mode. Manual run: `apply` only when the environment says `apply` AND `apply_flag` is true; `apply_flag` with a `dry_run` environment raises `WriteNotAllowed`.
- Produces, in `ports.py`: `SourceItem(ref: str, row: SourceRow)`; `class RecordSource(Protocol)`: `read(since: datetime | None, until: datetime) -> Iterator[SourceItem | RejectedItem]`, `read_refs(refs: Sequence[str]) -> Iterator[SourceItem | RejectedItem]` (re-reads the records behind dead-letter references, for a replay; a reference whose file or record no longer exists gives `RejectedItem(ref, "source_gone")`), `commit(*, success: bool) -> None`, `write_back(ref: str, target_id: str) -> None` (`ref` is the `SourceItem.ref` of the record); `RejectedItem(ref: str, reason: str)`; `WriteOutcome(key: str | None, target_id: str | None, created: bool, error: str | None)`; `class RecordTarget(Protocol)`: `existing(keys: Sequence[str], fields: Sequence[str]) -> dict[str, dict[str, str | None]]`, `write(records: Sequence[MappedRecord], operations: frozenset[str]) -> list[WriteOutcome]` (one outcome per record, in the order of `records`).
- Produces, in `run.py`: `run_flow(flow: Flow, mapping: MappingFile, source: RecordSource, target: RecordTarget, state: StateStore, *, write_mode: WriteMode, now: datetime, since_override: datetime | None = None) -> RunSummary`.

Behaviour of `run_flow`, in order (spec §5.3–5.5):
1. `flow.lock` → `acquire_lock(flow.id, ttl_seconds=3600)`; no token → return a `failed` summary with zero counts and reason `locked` logged; nothing else happens. The lease is renewed with `renew_lock(flow.id, token, ttl_seconds=3600)` after each written batch and once more just before the cursor is set; `False` raises `RunAborted("lock_lost")`: no further write, the cursor is left untouched and the run is recorded as `failed`.
2. Window: `since = since_override or (cursor - overlap)`; `since` is `None` on the first run. The window end is `until = now`, except when `since` comes from the cursor and is older than `now - max_seconds`: then `until = since + max_seconds`, the event `window_capped` is logged (flow id, `since`, `until`) and the cursor is set to `until` instead of `now`, so a long outage is caught up over several runs and no record is skipped. `until` is passed to `source.read`.
3. Each `SourceItem` goes through `apply_mapping`. A `RowRejected` or a `RejectedItem` becomes one dead letter (`key` when known, `reason`, `source_ref = item.ref`; `RowRejected` carries `key: str | None = None`, set by `apply_mapping` for a rejection raised after the key was read) and the run continues.
4. The identity of a record in a run is its key, or its `item.ref` when the key is `None` (a create whose key the target assigns). An identity already seen in this run → dead letter `duplicate_key_in_batch` for the later row (Review Focus 3).
4b. Abort threshold (spec §5.3, `flow.abort`). Reading and mapping finish before any write and before any dead letter is stored. When `consecutive` rows in a row were rejected, or at least `min_rows` rows were read and more than `reject_ratio` of them were rejected, raise `RunAborted`: no dead letter is stored, nothing is written, and the exception path of step 8 applies. The ratio is checked again after the write with the target errors added; crossing it then makes the run `failed` (cursor not moved, `commit(success=False)`, no exception), and the rows that were written keep their hash.
5. Records whose values hash (SHA-256 of the sorted values) equals `state.last_hash(scope, identity)` are counted — `scope` is `"<object.hubspot>:<object.erp>:<source side>"`, so every flow of that direction on the object shares its hashes (spec §5.4) — and are `skipped_unchanged` and not written.
6. Fields in `record.if_empty` are dropped when `target.existing(...)` shows a non-empty value. A value that is `None` (empty or missing in the source) is never sent to the target, the key property of a create excepted by its adapter: an empty source value does not clear a target field (spec §5.4, §5.5 "never clearing fields unintentionally"); clearing a field is a use case written in the project. The hash is computed on the mapped values before these drops.
7. `dry_run`: no call to `target.write`, no hash saved, no cursor move, no `source.commit` call; dead letters are stored (`add_dead_letter` is idempotent, so repeated dry runs do not pile them up); counts say what would have been written. `apply`: `target.write`; a `WriteOutcome.error` becomes a dead letter; successes save their hash; when `mapping.write_back` names the source side and the outcome was a create, `source.write_back(item.ref, target_id)`. A write-back is durable: before calling `source.write_back` the runner stores `(flow.id, item.ref, target_id)` with `state.save_write_back` and clears it with `state.clear_write_back` on success. `write_back` raises `RowRejected(reason)` when the source refuses that one record: it becomes a dead letter with that reason and the entry is kept; any other exception is an outage and propagates (the run is `failed`), the stored entries survive. Every `apply` run starts, once the lock is held, by draining `state.pending_write_backs(flow.id)` through `source.write_back` under the same rule. A record with `key=None` whose `ref` still has a pending entry is never sent to `target.write` (counted as skipped, logged `write_back_pending`), so a failed write-back can never create the record twice. State store additions made by this task (port, memory and Postgres adapters, migration `0002_write_back.sql`, contract cases): `save_write_back(flow_id: str, ref: str, target_id: str) -> None` (upsert), `pending_write_backs(flow_id: str) -> dict[str, str]` (ref to target id), `clear_write_back(flow_id: str, ref: str) -> None`; table `sync_write_back(flow_id, ref, target_id, created_at)` with primary key `(flow_id, ref)`, no personal data. After an `apply` run that ends `success` or `partial`, `source.commit(success=True)`.
8. Status: `success` when nothing was rejected, `partial` when some rows were, `failed` when an exception escaped. Cursor is set to `now` only in `apply` and only for `success` or `partial`. An exception leaves the cursor untouched, calls `source.commit(success=False)`, releases the lock, records the run as `failed`, and is re-raised (Review Focus 5).
9. `state.record_run(summary)` always; lock released in a `finally`.

- [ ] **Step 1: Write `tests/kit/fakes.py`** — `FakeSource(items)` recording `commit` and `write_back` calls, `FakeTarget()` recording writes, with switchable per-key errors and an `existing` table, and an exploding variant.
- [ ] **Step 2: Write the failing tests** `test_write_mode.py` (the four combinations plus the `WriteNotAllowed` case) and `test_run_flow.py`, one test per numbered behaviour. Core cases:

```python
def test_dry_run_writes_nothing_and_moves_nothing(): ...
    assert target.writes == [] and state.get_cursor(FLOW.id) is None and summary.written == 2 and summary.dry_run

def test_apply_writes_saves_hashes_and_moves_the_cursor(): ...
def test_second_identical_run_skips_everything():
    run(apply); second = run(apply)
    assert second.written == 0 and second.skipped_unchanged == 2 and len(target.writes) == 1

def test_rejected_row_becomes_a_dead_letter_and_the_rest_is_written():
    assert summary.status == "partial" and [d.reason for d in state.list_dead_letters(FLOW.id)] == ["unmapped_value"]

def test_duplicate_key_in_one_run_rejects_the_later_row(): ...
def test_if_empty_field_is_not_overwritten(): ...
def test_target_error_on_one_row_is_a_dead_letter_not_a_crash(): ...
def test_crash_leaves_cursor_and_releases_lock():
    with pytest.raises(RuntimeError): run_flow(..., target=ExplodingTarget(), write_mode="apply", ...)
    assert state.get_cursor(FLOW.id) is None and state.acquire_lock(FLOW.id, 60) is not None
def test_locked_flow_does_not_run(): ...
def test_created_record_id_is_written_back_to_the_source(): ...
def test_record_without_key_is_created_and_written_back_by_ref(): ...
def test_too_many_rejects_abort_the_run_and_store_no_dead_letter(): ...
def test_write_errors_over_the_threshold_fail_the_run_without_moving_the_cursor(): ...
def test_repeated_dry_runs_do_not_duplicate_dead_letters(): ...
def test_two_flows_of_one_direction_on_one_object_share_hashes(): ...
def test_dead_letters_never_hold_record_values():
    assert all("Acme" not in repr(d) for d in state.list_dead_letters(FLOW.id))
```

- [ ] **Step 3: Run** → FAIL. **Step 4: Implement** `settings.py`, `write_mode.py`, `ports.py`, `report.py` (summary to one log event), `run.py` (split into small private functions; none over 50 lines). **Step 5: Run** `uv run pytest tests/kit -v` → PASS; ruff, mypy clean.
- [ ] **Step 6: Commit** — `feat: add flow runner with dry-run default, dead letters and idempotent reruns`

### Task 9: Adapters between the kit and a project — sources, targets, composition root

**Files:**
- Create: `T/kit/runner/adapters/` (generic, one module per adapter), `T/src/client_sync/infrastructure/acme_erp.py`, `T/src/client_sync/entrypoints/composition.py`
- Modify: `T/kit/errors.py` and the runner — `PartialWrite(outcomes: Sequence[WriteOutcome], cause: Exception)`: a target that writes record by record raises it when an outage interrupts a batch; the runner stores what those outcomes require (write-back ids, hashes, dead letters) exactly as for a complete batch, then re-raises `cause` (the run is `failed`), so the records already created are never created again. A `2xx` answer the adapter cannot read (no JSON, no id) is a written record with no id (`missing_target_id`), never an outage. `HubSpotSource` checks the token's account before its first `read` and `read_refs`, as it does before a write.
- Test: `T/tests/kit/test_adapters.py`, `T/tests/project/test_composition.py`, `T/tests/project/test_acme_erp.py`

**Interfaces:**
- Consumes: `FileTransport`, `ready_files`, `read_csv`, `HubSpotPort`, `HttpJsonClient`, the ports of Task 8, `Settings`.
- Produces, in `adapters.py`:
  - `CsvFileSource(transport: FileTransport, source: Source, state: StateStore, *, flow_id: str, mapping: MappingFile, now: Callable[[], datetime])` implementing `RecordSource`. `read` ignores `since` and `until`: it takes the ready files matching `source.pattern`, oldest first, and processes at most one file not yet seen per run (a backlog drains one file per run, in order, so a newer export never loses to an older one and the keys of two exports never meet in one batch; files already seen are still queued for archiving in the same run). A file larger than `MAX_FILE_BYTES` is not read: it yields one `RejectedItem(ref="<file name>@<first 12 hex of SHA-256 of name and size>:0", "file_too_large")` and is archived under `failed/`. It skips a file whose SHA-256 is already in `state.seen_file(flow_id, digest)` (such a file is still moved to `processed/` by `commit(success=True)`, so a file delivered twice does not stay in the inbox), and yields one `SourceItem(ref="<file name>@<first 12 hex of the file SHA-256>:<line>", row)` per row (the archived name is not known when a row is read; the digest is). A `RejectedRow` of `read_csv` yields `RejectedItem(ref="<file name>@<digest>:<line>", reason)`. A file that `read_csv` refuses as a whole (`TransportError` with `undecodable_file`, `missing_header`, `duplicate_header` or `malformed_csv`, the last of which can come after valid rows) yields one `RejectedItem(ref="<file name>@<digest>:0", reason=<that code>)` and none of its rows, and is archived under `failed/`: the file is validated in a first pass before any of its rows is yielded (two passes, constant memory), so one bad file never aborts a run and never leaves half its rows written. A file whose header lacks a source column the mapping reads (the source-side key and every field owned by the source side) yields one `RejectedItem(ref="<file name>@<digest>:0", reason="missing_column")` and none of its rows, and is archived under `failed/` like an undecodable file: a renamed column must never be read as empty values. `commit(success=True)` moves each decoded file to `processed/`, each undecodable one to `failed/`, and remembers their digests; `commit(success=False)` leaves the files in place. `read_refs` finds the file by name suffix and digest under `processed/`, `failed/` or the folder of `source.pattern`, and reads the named lines; a file that is gone gives `RejectedItem(ref, "source_gone")`. `write_back` raises `TransportError("write_back_unsupported")`.
  - `HubSpotTarget(port: HubSpotPort, mapping: MappingFile, *, expected_account: int)` implementing `RecordTarget`. Its first `write` checks `port.account_id() == expected_account` and raises `WriteNotAllowed` otherwise (spec §5.9). `operations` without `create` → it reads existing keys first and writes only those that exist; without `update` → only those that do not.
  - `HubSpotSource(port: HubSpotPort, mapping: MappingFile, *, expected_account: int)` implementing `RecordSource` over `search_modified_since`, with `ref="<object>:<hubspot id>"`; `read_refs` reads the records by id (`id_property=None`), a missing one gives `source_gone`; `write_back` sets the property named by `mapping.write_back.hubspot` with `port.update`, after the same account check as `HubSpotTarget` (spec §5.9: no HubSpot write before the token's account is checked). A record with `merged_from` is logged as `merged_record_seen` (ids only) and synchronized like any other: resolving a merge is data repair, out of scope (spec §5.10).
- Produces, in `acme_erp.py`: `AcmeOrderTarget(client: HttpJsonClient)` implementing `RecordTarget` against the stub of Task 11: `PUT /orders/{order_number}` for an update (idempotent), `POST /orders` for a create (not idempotent), returning the ERP id. A record with `key=None` is a create, one with a key is an update; an operation missing from `operations` gives that record the error `operation_not_allowed`.
- Produces, in `composition.py`: `build_source(flow: Flow, mapping: MappingFile, settings: Settings, state: StateStore) -> RecordSource` and `build_target(flow, mapping, settings) -> RecordTarget`, plus `build_state(settings: Settings) -> StateStore` (`InMemoryStateStore` when `DATABASE_URL` is empty and `SYNC_ENV == "dev"`, otherwise `PostgresStateStore`; an empty `DATABASE_URL` outside `dev` raises `ContractError`). Importing `composition` imports `client_sync.domain.transforms`, so the project's transforms are registered before any validation or run.

- [ ] **Step 1: Write the failing tests.** `test_adapters.py`: a CSV dropped in a `tmp_path` `incoming/` is read once, moved to `processed/` after `commit(success=True)`, and not read again when the same bytes are dropped under another name; a `.tmp` file and a too-young file are left alone; `read_refs` with the reference of line 3 returns exactly that line from the archived file, and `source_gone` once the file is deleted; an undecodable file gives one `RejectedItem` and lands in `failed/` after `commit(success=True)`; `HubSpotTarget` refuses to write to another account; `operations={"update"}` never creates. `test_acme_erp.py` with `httpx.MockTransport`. `test_composition.py`: each example flow gets the right source and target types from a `dev` `Settings`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Add an end-to-end test** `tests/project/test_example_flow.py`: the example CSV fixture (`tests/fixtures/companies_sample.csv`, `latin-1`, three rows of invented companies, one with an unmapped country) through `run_flow` with `LocalFileTransport`, `FakeHubSpot` and `InMemoryStateStore` in `apply` → two records in the fake, one dead letter `unmapped_value`, status `partial`. A second case runs `hubspot-deals-to-acme` in `apply`: one deal with no `acme_order_id` in `FakeHubSpot` → one `POST` on the mocked ERP and the returned id set on the deal; a second run writes nothing new to the ERP but an idempotent `PUT` at most once.
- [ ] **Step 5: Run** `uv run pytest -v` → PASS; ruff, mypy clean.
- [ ] **Step 6: Commit** — `feat: add CSV, HubSpot and example ERP adapters with the composition root`

### Task 10: Command line and scheduler

**Files:**
- Create: `T/kit/cli.py`, `T/kit/__main__.py`, `T/kit/scheduler/__init__.py`, `plan.py`, `service.py`
- Test: `T/tests/kit/test_cli.py`, `T/tests/kit/test_scheduler_plan.py`

**Interfaces:**
- Consumes: everything above; the composition root of the project, found through `[tool.kit] project_package` in `pyproject.toml` (value `client_sync` in the template) and imported with `importlib` — no file under `kit/` names the package (Global Constraints).
- Produces: `python -m kit <command>`: `validate` (exit 0 or 1, one problem per line; `after` entries naming an unknown flow, a flow naming itself and a cycle are problems, checked on `FlowsFile`); `run <flow-id> [--apply] [--since ISO-8601]` (exit 0 for `success` and `partial`, 1 for `failed`, 2 for an unknown flow); `dead-letters <flow-id>` (lists pending ones: id, reason, source reference); `replay <flow-id>` (runs the flow reading only the source references of its pending dead letters, then marks the ones that passed as replayed and the ones answered `source_gone` as expired; when several pending dead letters of one replay carry the same key, only the newest is replayed and the older ones are closed as `superseded`; outside a replay, a key written from another source reference closes the pending dead letters of that key as `superseded`, so a replay never writes an old row over a newer value; a dead letter whose replay ends in a new rejection stays pending with the new reason — `add_dead_letter` on a pending `(flow, source_ref)` updates its reason and key instead of adding a row); `scheduler` (blocks; a chained flow of a scheduler in `apply` mode is released only by an applied run of its predecessors, never by a dry run; a second stop signal while a flow is finishing changes nothing — resources are closed only after the running flows ended).
- Produces, in `plan.py`: `Job(flow_id: str, cron: str, timezone: str)` and `build_jobs(flows: FlowsFile) -> list[Job]` — one job per flow that is `enabled` and has a `schedule` trigger with a `cron`; `ready_to_run(flow: Flow, state: StateStore, *, now: datetime) -> bool` — false when the latest run (`state.last_run`) of a flow named in `after` is missing, `failed`, or older than `flow.after_max_age_seconds`. `chained_after(flows: FlowsFile, flow_id: str) -> list[str]` — the enabled `schedule` flows with no `cron` that list `flow_id` in `after` (spec §5.3: such a flow runs right after its upstream flows succeed).
- Produces, in `service.py`: `run_scheduler(flows: FlowsFile, settings: Settings, *, run_one: Callable[[str], RunSummary]) -> None` using APScheduler's blocking scheduler and cron triggers with the flow's timezone; a scheduled tick is skipped and logged when `ready_to_run` is false; after a run that ends `success` or `partial`, each flow of `chained_after` that is `ready_to_run` is run; one flow never overlaps itself; SIGTERM lets the running flow finish.

`replay` uses `RecordSource.read_refs` (Task 8) with the `source_ref` of each pending dead letter.

- [ ] **Step 1: Write the failing tests.** `test_scheduler_plan.py`: disabled, manual and webhook flows give no job; `ready_to_run` follows `after` and its maximum age; a flow with `after` and no `cron` gives no job and is returned by `chained_after`. `test_cli.py` (calling `main(argv, environ)` with a `tmp_path` project copy and the composition root patched to in-memory fakes): `validate` exits 1 and prints the problem on a broken `flows.yaml`; `run` without `--apply` prints a dry-run summary and exits 0; `run --apply` under `SYNC_WRITE_MODE=dry_run` exits 1 with a message naming the variable; `run nope` exits 2; `dead-letters` prints no record value.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** `plan.py`, `cli.py` (argparse, `main(argv: Sequence[str], environ: Mapping[str, str]) -> int`), `__main__.py`, `service.py`. **Step 4: Run** `uv run pytest -v` → PASS; `uv run python -m kit validate` → exit 0; ruff, mypy clean.
- [ ] **Step 5: Commit** — `feat: add kit command line and scheduler`

### Task 11: Docker stack and local simulators

**Files:**
- Create: `T/docker/Dockerfile`, `T/docker/compose.yaml`, `T/docker/compose.dev.yaml`, `T/docker/erp-stub/server.py`, `T/docker/sftp/incoming/companies_sample.csv`, `T/docker/sftp/README.md`
- Modify: `T/Makefile` (`up`, `dev`, `down`, `integration`), `T/README.md` (how to start)
- Test: `T/tests/test_compose_files.py`

**Interfaces:**
- Produces: image built from `python:3.13-slim` with uv, non-root user, `CMD ["python", "-m", "kit", "scheduler"]`. `compose.yaml`: services `db` (Postgres, health check, named volume) and `scheduler` (depends on `db` healthy, health check, `env_file: ../.env`). `compose.dev.yaml` adds `sftp` (an SFTP server image with one user from environment variables and the `incoming/`, `processed/`, `failed/` folders) and `erp-stub` (the stdlib server below), and sets `SYNC_ENV=dev`, `SYNC_WRITE_MODE=dry_run`. No secret, account id or real hostname in any file; ports published only in the dev file and only on `127.0.0.1`.
- Produces: `erp-stub/server.py`, standard library only: `POST /orders` → `201 {"id": "<n>"}`, `PUT /orders/<number>` → `200`, `GET /health` → `200`. Keeps orders in memory.

- [ ] **Step 1: Choose the SFTP server image** after reading its current documentation (maintained, supports key and password users). Record the choice and its source URL in `docker/sftp/README.md`.
- [ ] **Step 2: Write the failing test** `tests/test_compose_files.py`: both compose files parse as YAML; `compose.yaml` has exactly services `db` and `scheduler`; every service has a `healthcheck`; no value under `environment` matches a secret-looking pattern; no `ports` entry in `compose.yaml`; every `ports` entry in the dev file starts with `127.0.0.1:`.
- [ ] **Step 3: Run** → FAIL. **Step 4: Write the files.** **Step 5: Run** `uv run pytest -v` → PASS.
- [ ] **Step 6: Verify the stack for real** (needs Docker): `docker compose -f docker/compose.yaml -f docker/compose.dev.yaml config --quiet` exits 0; `make dev` then `docker compose ... ps` shows every service healthy; `docker compose ... exec scheduler python -m kit run acme-companies-to-hubspot` prints a dry-run summary with 2 would-be writes and 1 reject; `DATABASE_URL=... SFTP_...=... uv run pytest -m integration -v` → the Postgres and SFTP tests PASS; `make down`. Write the observed outputs in the task report. If Docker is not available, stop and say so — do not mark this step done.
- [ ] **Step 7: Commit** — `feat: add Docker stack with Postgres, SFTP and ERP stub for local runs`

### Task 12: Scaffold, kit manifest, template test, CI

**Files:**
- Create: `claude/skill-sources/sync-new-project/scripts/scaffold.py`, `claude/skill-sources/sync-new-project/scripts/kit_diff.py`, `T/kit/KIT_VERSION`, `T/.gitlab-ci.yml`
- Create: `tests/test-sync-template.py`
- Modify: `.github/workflows/ci.yml`, `README.md`

**Interfaces:**
- Produces: `python3 scaffold.py <dest> --name <project-name>` — `<project-name>` matches `^[a-z][a-z0-9-]{1,40}$`; `<dest>` must not exist or be empty (exit 2 otherwise, nothing written). Copies the template without `.venv`, caches and `var/`; replaces the exact tokens `client-sync` → `<project-name>` and `client_sync` → the name with `-` turned into `_`, in file contents and in the `src/` folder name, everywhere except under `kit/`; writes `kit/MANIFEST.json` (`{"kit_version": "<KIT_VERSION>", "files": {"<path>": "<sha256>"}}`, paths sorted). Standard library only. Exit 0 and one line `created <dest> (kit <version>)`.
- Produces: `python3 kit_diff.py <project>` — prints three lists: kit files changed in the project since the scaffold, kit files changed in the template since that version, files in one side only. Exit 0 when the three are empty, 1 otherwise, 2 when `<project>` has no `kit/MANIFEST.json`. Read-only.
- `KIT_VERSION` holds `0.1.0`.
- Produces: `T/.gitlab-ci.yml` for the generated project: one image with the same Python version as `docker/Dockerfile`, jobs `lint` (`uv run ruff check .`), `typecheck` (`uv run mypy`), `test` (`uv run pytest`), `validate` (`uv run python -m kit validate`) and GitLab's secret-detection template. Lot 3 adds the scope and documentation checks.

- [ ] **Step 1: Write the failing test** `tests/test-sync-template.py` in the style of the other tests of this repository (plain `python3`, standard library, `case_*` functions, a `PASS: test-sync-template (N cases)` line, non-zero exit on failure). Cases:
  - scaffold into a temp folder with `--name demo-sync` exits 0; `src/demo_sync/` exists; no file outside `kit/` contains `client_sync` or `client-sync`; `kit/` is byte-identical to the template's.
  - `kit/MANIFEST.json` lists every file under `kit/` and its hashes are right.
  - `kit_diff.py` on the fresh project exits 0; after appending a line to one kit file it exits 1 and names that file.
  - a non-empty destination and an invalid name each exit 2 and write nothing.
  - no file of the template exceeds 500 lines; none under `kit/` or `src/` exceeds 300.
  - in the scaffolded project: `uv run python -m kit validate` exits 0, `uv run pytest -q` exits 0, `uv run ruff check .` and `uv run mypy` exit 0 (skipped with a printed notice when `uv` is absent).
  - `docker compose -f docker/compose.yaml -f docker/compose.dev.yaml config --quiet` exits 0 (skipped with a printed notice when Docker is absent).
  - `.gitlab-ci.yml` of the scaffolded project parses as YAML, has the four jobs above, and its Python image tag equals the one in `docker/Dockerfile`.
- [ ] **Step 2: Run** `python3 tests/test-sync-template.py` → FAIL. **Step 3: Implement** `scaffold.py` and `kit_diff.py` (each under 150 lines) and write `T/.gitlab-ci.yml`. **Step 4: Run** → `PASS: test-sync-template (8 cases)`.
- [ ] **Step 5: Wire CI.** In `.github/workflows/ci.yml` add a step `Gabarit de synchro` running `python3 tests/test-sync-template.py`, placed after `Scripts de cartographie`, and add the new test and `claude/skill-sources/sync-new-project` to the `scrub-check` step if that folder is not already covered by `claude`. Make `uv` available to the step the same way the `Scripts de cartographie` step already gets it.
- [ ] **Step 6: README.** Add `python3 tests/test-sync-template.py` to "Tester avant un commit" and one line under "Ce que ce repo contient" describing the template and `scaffold.py`. In French, like the rest of the file.
- [ ] **Step 7: Final checks** from the repository root: `./scrub-check.sh claude/skill-sources/sync-new-project tests/test-sync-template.py README.md` exits 0; `python3 tests/test-references.py`, `python3 tests/test-skills-gemini.py`, `python3 tests/test-agents.py` still PASS; `semgrep scan --config p/python --metrics off --error claude/skill-sources/sync-new-project` exits 0 (the kit handles secrets, SQL, file paths and HTTP).
- [ ] **Step 8: Commit** — `feat: add sync project scaffold, kit manifest and template test`

---

## Amendments made during the final review

These override the task text above where they differ.

- **Task 8, step 2 (window).** With no stored cursor and no explicit `--since`, an apply run of a flow whose source reads by time window fails closed with the code `cursor_missing`, nothing read or written; a dry run in that state previews the last `max_seconds`. The cursor moves only when the window started at or before the stored cursor, or when none exists. A `since` in the future is refused.
- **Task 8, writing.** Records with no key (creations) go to the target one per `write` call, and their write-back is made durable before the next one. Records with a key keep their batches. A keyless record with a pending `missing_target_id` dead letter is never sent to the target.
- **Task 8, report.** The run report carries the rejects per reason (code and count), on an aborted run too.
- **Task 9, file source.** A file's digest is remembered only when the file was processed. A replay expands at most one whole-file dead letter per run, the oldest. A whole-file reference whose content was already processed yields no rows and closes. If a newer file of the flow was processed since, it is rejected with `newer_file_processed` and stays pending until the file is dropped again on purpose.
- **Task 9, replay (second round).** Dead letters are chosen under the flow lock, never before it. A replay batch holds one complete export: the whole-file letter, or every row letter of that file together. A file recovered by a replay counts as processed. A row letter with no key follows the same age rule as a whole file: if a newer file of the flow was processed since, it is rejected with `newer_file_processed` and stays pending. An older letter of a key closes only once the newer value is written. A seeded sequence test (400 sequences of 16 steps) pins these rules in the suite.
- **Task 9, replay (third round).** A file counts as newer from the moment an apply run, or an applied whole-file recovery, is about to send its first row to the target, whether or not the run completes. The mark is durable before the first write; a dry run sets none. A started file that did not complete is read again by the next normal run. An older whole-file letter or keyless row letter blocked by a started file is rejected with `newer_file_processed` and stays pending. The oldest whole-file letter is chosen by age, not by id.
- **Task 9, replay (fourth round).** A file is completed when its apply run commits with success. While a newer file of the flow is started and not completed, a row letter of an older file is rejected with `newer_file_processed` and stays pending, whether its key is known or not. A started file that is replaced or removed never completes, so the older letters stay blocked and visible. When the HubSpot target has written part of a batch and a later part fails, it reports the outcomes already obtained before the run fails.
- **Task 9, replay, known limits (open).**
  - Normal run path: after a write whose answer was lost, the stored hash still describes the older value. An export that returns to that value is skipped as unchanged, with no dead letter, and the target keeps the lost write's value until the field changes again.
  - After a mapping change between a failed run and its retry (the retry refuses the row before its key is known, or gives it another key), a replay can write an older value.
  - By hand: dismissing the archive that carries a started mark releases the older letters. Dismiss the oldest refused file first.
  - A replay asks the state store about every archive of the flow; the cost grows with the archive history and the flow lock is not renewed during that scan.
- **Task 9, composition.** Apply mode is refused when `DATABASE_URL` is empty.
- **Task 6, retry.** An answer whose body cannot be read keeps its status in the `TransportError`. A 408 is a transient failure.
- **Task 12, project name.** Only `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, 2 to 41 characters. Refused: `kit`, `tests`, any top-level package or folder of the template, Python keywords, standard library modules, and the packages of the lock file. A scaffolded project passes its own lint whatever its name.
- **Task 11, Compose.** The dev stack has its own project name (`client-sync-dev`); the deployed stack keeps local files in a named volume on `/app/var`.

---

## What this lot leaves for the next ones

- Lot 2: `hubspot-app/` template, scope check, property setup, procedure document, webhook receiver (`kit/webhook`).
- Lot 3: `docs/` tree, generators, kick-off templates, the seven proposed ADRs, `AGENTS.md` and `CLAUDE.md`, the guard hook, the CI check that refuses Python files outside `kit/`, `src/` and `tests/`.
- Lot 4: skills, `sync-guardian`, updates of existing skills, routing, freshness register.
- SOAP and SQL transports, when a project needs them.
