CREATE TABLE sync_cursor (
    flow_id text PRIMARY KEY,
    value timestamptz NOT NULL
);

CREATE TABLE sync_lock (
    flow_id text PRIMARY KEY,
    token text NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE TABLE sync_hash (
    scope text NOT NULL,
    key text NOT NULL,
    hash text NOT NULL,
    PRIMARY KEY (scope, key)
);

CREATE TABLE sync_dead_letter (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    flow_id text NOT NULL,
    key text,
    reason text NOT NULL,
    source_ref text NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'replayed', 'expired')),
    created_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz
);

-- One pending dead letter per source record: a rejection seen again is not duplicated.
CREATE UNIQUE INDEX sync_dead_letter_pending
    ON sync_dead_letter (flow_id, source_ref)
    WHERE status = 'pending';

CREATE TABLE sync_run (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    flow_id text NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('success', 'partial', 'failed')),
    read integer NOT NULL,
    written integer NOT NULL,
    skipped_unchanged integer NOT NULL,
    rejected integer NOT NULL,
    dry_run boolean NOT NULL
);

CREATE INDEX sync_run_by_flow ON sync_run (flow_id, id);

CREATE TABLE sync_file (
    flow_id text NOT NULL,
    digest text NOT NULL,
    name text NOT NULL,
    remembered_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (flow_id, digest)
);
