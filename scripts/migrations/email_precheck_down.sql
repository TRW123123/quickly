-- Down migration for the pre-send address check (2026-12-11).
-- Optional: older code ignores the extra nullable columns.  Run only for a clean rollback.
--
--   docker compose exec -T db psql -U "$POSTGRES_USER" "$POSTGRES_DB" \
--     < scripts/migrations/email_precheck_down.sql
--
-- Take a pg_dump first.  Leads keep email_check_status/flags (older columns).
-- Statuses "risky"/"catch_all" written by the new code are harmless to old code
-- (it only reads valid/invalid/unknown for display).
BEGIN;
ALTER TABLE lead DROP COLUMN IF EXISTS email_check_reason;
ALTER TABLE lead DROP COLUMN IF EXISTS email_check_suggestion;
DELETE FROM app_setting WHERE key = 'email_precheck_risky_policy';
-- Enrollments paused by the pre-send check are NOT un-paused here; list them with:
--   SELECT cl.id FROM campaign_lead cl JOIN lead l ON l.id = cl.lead_id
--   WHERE cl.sending_paused AND l.email_check_status IN ('invalid','risky');
COMMIT;
