# client-sync

Synchronization between HubSpot and an ERP. Generic building blocks live in `kit/`, project code in
`src/client_sync/` (domain, application, infrastructure, entrypoints).

The default write mode is `dry_run`: nothing is written to HubSpot or to the ERP unless
`SYNC_WRITE_MODE=apply`. Copy `.env.example` to `.env` to configure a run.

## Start the Docker stack

Docker with Compose v2 is needed. All targets read `.env`, so create it first.

**Local run, with simulators.** `make dev` starts Postgres, the scheduler, an SFTP server holding
a sample file and a stub of the ERP, then waits until all are healthy. The scheduler runs in dry
run with fake credentials, whatever `.env` says, and has no network route out of the host.

```
cp .env.example .env
make dev
docker compose -f docker/compose.yaml -f docker/compose.dev.yaml \
  exec scheduler python -m kit run acme-companies-to-hubspot
make integration
make down
```

The flows that read HubSpot cannot run there: they fail, and the failure is logged.

Ports are published on `127.0.0.1` only. When one is taken, set `DEV_DB_PORT` (5432),
`DEV_SFTP_PORT` (2222) or `DEV_ERP_PORT` (8080).

**Deployment.** `make up` starts Postgres and the scheduler only, configured by `.env`: set
`SYNC_ENV` to `sandbox` or `production` (the default, `dev`, accepts plain HTTP to the ERP),
`POSTGRES_PASSWORD`, and a `DATABASE_URL` of the form
`postgresql://sync:<password>@db:5432/sync`. `SYNC_WRITE_MODE=apply` needs that `DATABASE_URL`. The image holds `flows.yaml` and `mappings/`, so
rebuild it after changing them. With `FILE_TRANSPORT=sftp`, mount your `known_hosts` file into
the scheduler and point `SFTP_KNOWN_HOSTS_PATH` to it.

With `FILE_TRANSPORT=local` and the default `FILE_ROOT`, the files are in a volume of the
scheduler. Create the three folders once, then drop the files to read into `incoming/`:

```
docker compose --env-file .env -f docker/compose.yaml \
  exec scheduler mkdir -p var/files/incoming var/files/processed var/files/failed
docker compose --env-file .env -f docker/compose.yaml \
  cp companies_today.csv scheduler:/app/var/files/incoming/
```

**First applied run.** A flow that reads HubSpot has no point to start from at first: it fails
with `cursor_missing`, reading and writing nothing, until it is run once with the instant to
start at. A dry run previews the last `window.max_seconds`.

```
docker compose --env-file .env -f docker/compose.yaml \
  exec scheduler python -m kit run hubspot-deals-to-acme --apply --since 2026-01-01T00:00:00+00:00
```

A `--since` in the future is refused. One later than the stored cursor runs but leaves the
cursor where it is, so that no record is skipped.

**Refused files.** `python -m kit replay <flow> --apply` reads again a file that was refused as
a whole, from its archive, once the cause is fixed: one such file per replay run, oldest first.
While the oldest one keeps its dead letter, the newer refused files wait for theirs. A file that
gives records is read with its own dead letters only, and closes them: those of the rows of
other files wait for the next replay. From then on it counts as processed, like a file taken by
a normal run. A file still in the inbox is left to the next run.
When the same content was processed since, its dead letter is only closed. When another file of
the flow was processed since, nothing is written and the letter shows `newer_file_processed`.
A file counts from its first write on, see "Unfinished files" below. If the old values are
wanted anyway, drop the file into the inbox again, let a run process it, then replay
to close the letter.

Dropping an old refused file again writes its old values. Dropping the newer file again
afterwards does not restore them: once a run or a replay has processed a content, it is never
read again, so only an export with different content does. To dismiss a refused file instead,
move every archived copy of it out of `failed/`, then `replay <flow> --apply` closes its letter
as expired. Dismiss the oldest file first: the archives of newer ones protect the target from it.

**Refused rows.** The same command reads again the rows refused one by one. Of several dead
letters with one key, only the newest is replayed, and a key written from a newer file closes
the older ones. A row refused before its key was known, or whose key changes with a correction
of the mapping, has no such protection: it is replayed only while no newer file of the flow was
processed, even in part, since its own. Otherwise nothing is written and its letter stays, with
`newer_file_processed`: the row is recovered by an export that holds it again. The rows of a
file that was never processed wait for that file.

**Unfinished files.** When a run fails after it started to write, its file stays in the inbox for
the next run. Until a run of that file completes, a replay writes no row and no refused file
archived before the failed run started, even a row whose key is known: the run may have written
values it could not record. Their letters stay, with `newer_file_processed`. Once the file
completes, the rows whose key is known are replayed as described above; the others stay blocked.

If the file is replaced or removed first, it never completes:

- the older letters stay blocked. One whose key is known closes when an export writes that key
  again; any of them expires once its own file is dismissed, that is once every archived copy
  of it is moved out of `failed/`, or out of `processed/` for a file whose rows were refused one
  by one. Dismiss the oldest file first: the archive of a newer file is what protects the target
  from the older letters, and moving it away first lets them be replayed;
- the pending letters of its own rows expire at the next replay: their values are lost;
- the rows the failed run never reached have no letter at all. Only a later export brings them.

So let the file complete before you replace or remove it. Two cases are not protected: the failed
run wrote a row without recording it, then the run that completes the file refuses that row
before its key is known, or gives it another key. An older letter of the first key can then be
replayed over the value. Both take a change of the mapping between the two runs.

The letters are chosen once the replay holds the lock of the flow. While another run holds it,
the replay fails with `locked` and reads nothing.

`make down` stops both stacks and keeps their volumes. They are two Compose projects,
`client-sync` and `client-sync-dev`, so they never share data.

## Make targets

| Target | Does |
|---|---|
| `make check` | lint, type check and tests |
| `make test` | tests that need no running service |
| `make integration` | tests that need a running service (after `make dev`) |
| `make validate` | validate the flow and mapping contracts |
| `make up` / `make dev` / `make down` | start the stack, with the simulators, stop it |
