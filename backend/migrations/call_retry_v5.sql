-- LOCAL PREPARATION ONLY. Apply sequentially in a reviewed maintenance window after backup.
-- Verify schema, existing index definitions, and drain old writers before deployment.
-- Stop on any error; do not run from installer.
-- Apply after V3 and V4. Historical retry timestamps stay NULL.
ALTER TABLE emergency_call_sessions ADD COLUMN IF NOT EXISTS retry_seen_at DATETIME NULL;
ALTER TABLE emergency_call_sessions ADD COLUMN IF NOT EXISTS retry_stopped_at DATETIME NULL;
CREATE INDEX IF NOT EXISTS ix_call_retry_scan ON emergency_call_sessions (workflow_slot, ended_at);
