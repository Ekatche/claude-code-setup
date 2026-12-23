-- A dead letter closed because a newer value of its key exists.
ALTER TABLE sync_dead_letter DROP CONSTRAINT sync_dead_letter_status_check;
ALTER TABLE sync_dead_letter ADD CONSTRAINT sync_dead_letter_status_check
    CHECK (status IN ('pending', 'replayed', 'expired', 'superseded'));
