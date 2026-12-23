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
`POSTGRES_PASSWORD`, and a `DATABASE_URL` of the form
`postgresql://sync:<password>@db:5432/sync`. The image holds `flows.yaml` and `mappings/`, so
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
