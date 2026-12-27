-- Apply once after phase1_p0_review, in a maintenance window with old writers drained.
-- Check for duplicate accident_id values and verify the unique index before rollout.
SELECT accident_id, COUNT(*) FROM emergency_call_sessions GROUP BY accident_id HAVING COUNT(*) > 1;
SHOW INDEX FROM emergency_call_sessions;
ALTER TABLE accidents ADD COLUMN request_digest VARCHAR(64) NULL;
ALTER TABLE emergency_contacts ADD COLUMN paired_at DATETIME NULL;
ALTER TABLE emergency_call_sessions ADD COLUMN accepted_at DATETIME NULL,
 ADD COLUMN last_media_at DATETIME NULL, ADD COLUMN probe_after DATETIME NULL,
 ADD COLUMN victim_login VARCHAR(64) NULL, ADD COLUMN winner_login VARCHAR(64) NULL,
 ADD COLUMN revision INT NOT NULL DEFAULT 1, ADD INDEX ix_call_status_time(status, invitation_started_at);
CREATE TABLE call_devices (
 installation VARCHAR(64) PRIMARY KEY, user_id INT NOT NULL, login VARCHAR(64) NOT NULL,
 token_digest VARCHAR(64) NOT NULL UNIQUE, token VARCHAR(2048) NOT NULL,
 expires DATETIME NOT NULL, INDEX ix_device_user(user_id), INDEX ix_device_login(login)
);
CREATE TABLE call_revocations (
 login VARCHAR(64) PRIMARY KEY, expires DATETIME NOT NULL, INDEX ix_revocation_expiry(expires)
);
CREATE TABLE contact_pairings (
 user_id INT PRIMARY KEY, digest VARCHAR(64) NOT NULL UNIQUE, expires DATETIME NOT NULL
);
CREATE TABLE call_work (
 id INT AUTO_INCREMENT PRIMARY KEY, dedup VARCHAR(160) NOT NULL UNIQUE, session_id INT NOT NULL,
 event VARCHAR(48) NOT NULL, user_id INT NULL, installation VARCHAR(64) NULL, login VARCHAR(64) NULL,
 notification_id INT NULL, revision INT NOT NULL, due DATETIME NOT NULL, expires DATETIME NOT NULL,
 attempts INT NOT NULL DEFAULT 0, state VARCHAR(20) NOT NULL DEFAULT 'queued', lease VARCHAR(32) NULL,
 completed_at DATETIME NULL, INDEX ix_work_session(session_id), INDEX ix_work_due(state, due)
);
