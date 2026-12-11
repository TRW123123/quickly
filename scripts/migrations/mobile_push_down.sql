-- Down migration for the mobile app / Web Push feature (2026-12-11).
-- Run only if you roll back to a version WITHOUT the mobile app. Older code
-- ignores the extra columns and table, so this is optional cleanup.
--
--   docker compose exec -T db psql -U "$POSTGRES_USER" "$POSTGRES_DB" \
--     < scripts/migrations/mobile_push_down.sql
--
-- Take a pg_dump first (see docs/MOBILE_APP.md).
BEGIN;
DROP TABLE IF EXISTS push_subscription;
ALTER TABLE reply_inbox DROP COLUMN IF EXISTS push_notified_at;
ALTER TABLE reply_inbox DROP COLUMN IF EXISTS note;
DELETE FROM _app_schema_migrations WHERE id = '20261211_mobile_push_backfill';
DELETE FROM app_setting WHERE key LIKE 'mobile_push_%';
COMMIT;
