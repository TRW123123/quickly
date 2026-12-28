-- Idempotent migration: allow 'stripe' as source in cockpit.revenue_events
-- Does NOT drop tables or touch quickly.* / content_studio.* schemas.
DO $$
DECLARE
    con_name text;
BEGIN
    SELECT c.conname INTO con_name
    FROM pg_constraint c
    JOIN pg_class t ON c.conrelid = t.oid
    JOIN pg_namespace n ON t.relnamespace = n.oid
    WHERE n.nspname = 'cockpit'
      AND t.relname = 'revenue_events'
      AND c.contype = 'c'
      AND pg_get_constraintdef(c.oid) LIKE '%profilfoto_v2%';

    IF con_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE cockpit.revenue_events DROP CONSTRAINT %I', con_name);
    END IF;

    ALTER TABLE cockpit.revenue_events
        ADD CONSTRAINT revenue_events_source_check
        CHECK (source IN ('profilfoto_v2', 'angebot', 'appstore', 'kikarte', 'stripe', 'sonstige'));
END $$;
