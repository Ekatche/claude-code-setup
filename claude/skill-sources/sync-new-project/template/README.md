# client-sync

Synchronization between HubSpot and an ERP. Generic building blocks live in `kit/`, project code in
`src/client_sync/` (domain, application, infrastructure, entrypoints).

The default write mode is `dry_run`: nothing is written to HubSpot or to the ERP unless
`SYNC_WRITE_MODE=apply`. Copy `.env.example` to `.env` to configure a run.

## Make targets

| Target | Does |
|---|---|
| `make check` | lint, type check and tests |
| `make test` | tests that need no running service |
| `make integration` | tests that need a running service |
| `make validate` | validate the flow and mapping contracts |
| `make up` / `make dev` / `make down` | Docker stack (not available yet) |
