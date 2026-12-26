-- REVIEW ONLY. Confirm SHOW CREATE TABLE against an authorized non-production clone first.
-- Preserve actual column types, precision, comments and indexes if they differ.
-- Deploy before starting the new API. DDL may commit independently.
ALTER TABLE accidents ADD COLUMN request_id VARCHAR(36) NULL;

ALTER TABLE accidents ADD COLUMN location_source VARCHAR(12) NULL;

ALTER TABLE accidents MODIFY COLUMN latitude FLOAT NULL DEFAULT NULL;

ALTER TABLE accidents MODIFY COLUMN longitude FLOAT NULL DEFAULT NULL;

ALTER TABLE accidents MODIFY COLUMN impact_g FLOAT NULL DEFAULT NULL;

ALTER TABLE accidents ADD UNIQUE INDEX uq_accidents_request_id (request_id);

-- Check existing nullable columns against the local historical schema before deciding
-- whether separate ALTERs are needed. No data updates are part of this proposal.
-- gps_locations.speed, vehicles.battery_level, vehicles.device_id,
-- hospital_emergency_alerts.eta_minutes, notifications.sent_at and
-- hospitals.city/latitude/longitude/total_ambulances/available_ambulances must allow NULL.
-- Verify notifications.status accepts queued, provider_accepted, failed, delivered
-- (delivered reserved for verified receipts). Legacy sent rows have unknown delivery.
-- Verify vehicles.status supports unavailable and hospital_emergency_alerts.status
-- supports ASSIGNED_ELSEWHERE. Review default values and old seeded data separately.
-- Rollback: retain new columns/index and nullable measurements during application rollback.
-- Older clients cannot safely read NULL. Restoring NOT NULL requires all rows to have
-- verified values. Dropping request_id loses retry protection and source metadata.
-- Rehearse backup/restore, DDL support, concurrent writes and rollback on a clone.
