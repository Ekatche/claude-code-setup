-- Ids of created records that the source has not stored yet. No record content.
CREATE TABLE sync_write_back (
    flow_id text NOT NULL,
    ref text NOT NULL,
    target_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (flow_id, ref)
);
