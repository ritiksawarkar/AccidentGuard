-- LOCAL PREPARATION ONLY. Apply sequentially in a reviewed maintenance window after backup.
-- Verify schema, existing index definitions, and drain old writers before deployment.
-- Stop on any error; do not run from installer.
-- Add replacement unique index before dropping the old single-column unique index.
-- Check index name and definitions before dropping. No automatic rollback after multiple sessions exist.
SELECT accident_id, COUNT(*) FROM emergency_call_sessions GROUP BY accident_id HAVING COUNT(*) > 1;
SHOW INDEX FROM emergency_call_sessions;
ALTER TABLE emergency_call_sessions ADD COLUMN IF NOT EXISTS workflow_slot VARCHAR(80) NOT NULL DEFAULT 'emergency:1';
ALTER TABLE emergency_call_sessions ADD COLUMN IF NOT EXISTS callback_target_id INT NULL;
ALTER TABLE emergency_call_sessions ADD COLUMN IF NOT EXISTS callback_origin_id INT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_call_accident_workflow ON emergency_call_sessions (accident_id, workflow_slot);
CREATE INDEX IF NOT EXISTS ix_call_callback_rate ON emergency_call_sessions (victim_user_id, callback_target_id, created_at);
DROP INDEX IF EXISTS ix_emergency_call_sessions_accident_id ON emergency_call_sessions;
SHOW INDEX FROM emergency_call_sessions;
SELECT accident_id, workflow_slot, COUNT(*) FROM emergency_call_sessions
 GROUP BY accident_id, workflow_slot HAVING COUNT(*) > 1;
