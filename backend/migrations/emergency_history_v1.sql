-- One-time additive migration for the owner history APIs. Apply before updating the backend.
-- All existing rows retain NULL provenance. Roll back the application first and retain the columns.
ALTER TABLE accidents
    ADD COLUMN event_type VARCHAR(32) NULL,
    ADD COLUMN reported_cause VARCHAR(32) NULL,
    ADD COLUMN cancelled_at DATETIME NULL;
