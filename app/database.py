"""Database connection and session."""
import logging
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base

from app.settings_manager import settings
import os

# use TEST_DATABASE_URL during testing, otherwise fall back to configured URL
# in settings.  The application expects a PostgreSQL compatible URI; old
# SQLite logic has been removed as this project now starts fresh with
# Postgres only.
db_url = os.getenv("TEST_DATABASE_URL", settings.database_url)

# Railway (and some other platforms) provide DATABASE_URL as plain
# "postgresql://" or "postgres://".  SQLAlchemy's async engine requires the
# asyncpg dialect, so rewrite the scheme when it is missing.
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql+asyncpg://", 1)
elif db_url.startswith("postgresql://"):
    db_url = db_url.replace("postgresql://", "postgresql+asyncpg://", 1)

# If the database URL refers to SQLite we need the StaticPool/"
# check_same_thread" combination so that an in-memory database survives
# across multiple connections.  This is primarily for the test suite when
# ``TEST_DATABASE_URL`` is set to a memory URL; production (Postgres) is
# unaffected.
engine_kwargs: dict = {"echo": False}
if db_url.startswith("sqlite"):
    from sqlalchemy.pool import StaticPool

    # treat URL as URI (needed when using query params like cache=shared)
    engine_kwargs.update(
        {
            "connect_args": {"check_same_thread": False, "uri": True},
            "poolclass": StaticPool,
        }
    )
else:
    from app.db_pool import async_engine_kwargs

    engine_kwargs.update(async_engine_kwargs(db_url))

engine = create_async_engine(
    db_url,
    **engine_kwargs,
)
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)
Base = declarative_base()


async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# SQLite-specific migration helpers removed: starting fresh with PostgreSQL.
# A clean database will be created by init_db() using SQLAlchemy metadata.


EMAIL_LOG_STEP_UNIQUE_INDEX = "uq_email_log_campaign_lead_step"


async def ensure_email_log_step_unique_index(conn) -> bool:
    """DB backstop: one email_log row per (campaign_id, lead_id, sequence_index).

    Production already contains duplicates from the follow-up resend bug, so a
    plain UNIQUE index would fail and abort startup.  Instead the index is made
    *partial*: it covers every row with ``id`` greater than the newest existing
    duplicate.  Old duplicates stay untouched (audit trail), every row written
    from now on is unique among the new rows; against old rows the send job's
    pre-send dedupe check applies.  Without duplicates the index is a plain
    full UNIQUE index.  Idempotent; returns True when the index was created.
    Works on PostgreSQL and SQLite (both support partial indexes).
    """
    from sqlalchemy import text

    if conn.dialect.name == "postgresql":
        exists_sql = "SELECT 1 FROM pg_indexes WHERE indexname = :n"
    else:
        exists_sql = "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = :n"
    if (await conn.execute(text(exists_sql), {"n": EMAIL_LOG_STEP_UNIQUE_INDEX})).first():
        return False

    dup_max = (
        await conn.execute(
            text(
                """
                SELECT MAX(e.id) FROM email_log AS e
                WHERE EXISTS (
                    SELECT 1 FROM email_log AS d
                    WHERE d.campaign_id = e.campaign_id
                      AND d.lead_id = e.lead_id
                      AND d.sequence_index = e.sequence_index
                      AND d.id <> e.id
                )
                """
            )
        )
    ).scalar()
    ddl = (
        f"CREATE UNIQUE INDEX IF NOT EXISTS {EMAIL_LOG_STEP_UNIQUE_INDEX} "
        "ON email_log (campaign_id, lead_id, sequence_index)"
    )
    if dup_max is not None:
        ddl += f" WHERE id > {int(dup_max)}"
        logging.getLogger("quickly.db").warning(
            "email_log has duplicate (campaign_id, lead_id, sequence_index) rows up to id=%s; "
            "creating partial unique index for id > %s", dup_max, dup_max,
        )
    await conn.execute(text(ddl))
    return True


async def _run_migrations(conn) -> None:
    """Apply incremental schema changes to existing databases.

    DDL is idempotent (IF NOT EXISTS, etc.). One-time data backfills are
    gated via ``_app_schema_migrations`` so they do not overwrite newer state
    on every startup.
    """
    from sqlalchemy import text

    # Postgres-only: ADD COLUMN IF NOT EXISTS is not valid on SQLite builds used in CI;
    # tests use create_all() from models (schema already current).
    if conn.dialect.name != "postgresql":
        return

    pg_alters = [
        # 2026-03-24: ramp-up starting number (default 1 preserves old behaviour)
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS ramp_up_start INTEGER NOT NULL DEFAULT 1",
        # 2026-03-24: track when ramp-up was last enabled (NULL = use created_at as fallback)
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS ramp_up_started_at TIMESTAMP WITHOUT TIME ZONE NULL",
        # 2026-03-25: per-campaign enrollment status (lead.status is no longer used for this)
        "ALTER TABLE campaign_lead ADD COLUMN IF NOT EXISTS enrollment_status VARCHAR(32) NOT NULL DEFAULT 'active'",
        # 2026-03-29: Beacon standalone tracking proxy (per inbox)
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS beacon_base_url VARCHAR(512) NULL",
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS beacon_setup_token VARCHAR(128) NULL",
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS beacon_webhook_secret VARCHAR(256) NULL",
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS beacon_connected BOOLEAN NOT NULL DEFAULT FALSE",
        # 2026-05-21: one-time OAuth connect URL tokens
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS connect_token VARCHAR(256) NULL",
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS connect_token_expires_at TIMESTAMP WITHOUT TIME ZONE NULL",
        # 2026-05-21: ramp-up step size (emails added per day during warm-up)
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS ramp_up_step_size INTEGER NOT NULL DEFAULT 1",
        # 2026-05-21: track when ramp-up was paused (for freezing warm-up)
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS ramp_up_paused_at TIMESTAMP WITHOUT TIME ZONE NULL",
        # 2026-05-22: personalized sequence fallbacks
        "ALTER TABLE sequence ADD COLUMN IF NOT EXISTS fallback_subject VARCHAR(512)",
        "ALTER TABLE sequence ADD COLUMN IF NOT EXISTS fallback_body TEXT",
        # 2026-05-22: custom email override body made nullable (optional body)
        "ALTER TABLE custom_email_override ALTER COLUMN body DROP NOT NULL",
        # 2026-05-22: personalized sequence type column (standard|personalized)
        "ALTER TABLE sequence ADD COLUMN IF NOT EXISTS sequence_type VARCHAR(32) NOT NULL DEFAULT 'standard'",
        # 2026-05-23: pre-assigned A/B variant on queue slots
        "ALTER TABLE queue_slot ADD COLUMN IF NOT EXISTS variant_id INTEGER NULL REFERENCES sequence_variant(id)",
        # 2026-05-24: custom sequence mode for personalized sequences (wait_for_all | asap)
        "ALTER TABLE campaign ADD COLUMN IF NOT EXISTS custom_sequence_mode VARCHAR(32) NOT NULL DEFAULT 'wait_for_all'",
        # 2026-05-24: notification table for in-app notification center
        """
        CREATE TABLE IF NOT EXISTS notification (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
            event_type VARCHAR(64) NOT NULL,
            title VARCHAR(255) NOT NULL,
            message TEXT NOT NULL,
            data_json JSONB DEFAULT '{}',
            lead_id INTEGER REFERENCES lead(id) ON DELETE SET NULL,
            campaign_id INTEGER REFERENCES campaign(id) ON DELETE SET NULL,
            inbox_id INTEGER REFERENCES inbox(id) ON DELETE SET NULL,
            read_at TIMESTAMP WITHOUT TIME ZONE,
            created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
        )
        """,
        "CREATE INDEX IF NOT EXISTS ix_notification_user_created ON notification (user_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_notification_user_read ON notification (user_id, read_at)",
        "CREATE INDEX IF NOT EXISTS ix_notification_event ON notification (event_type)",
        # 2026-09-04: generic SMTP / IMAP provider (per-inbox credentials + mirrors)
        """
        CREATE TABLE IF NOT EXISTS smtp_account (
            id SERIAL PRIMARY KEY,
            inbox_id INTEGER NOT NULL UNIQUE REFERENCES inbox(id) ON DELETE CASCADE,
            smtp_host VARCHAR(255) NOT NULL DEFAULT '',
            smtp_port INTEGER NOT NULL DEFAULT 587,
            smtp_username VARCHAR(255) NOT NULL DEFAULT '',
            smtp_password TEXT NOT NULL DEFAULT '',
            smtp_use_tls BOOLEAN NOT NULL DEFAULT TRUE,
            smtp_use_ssl BOOLEAN NOT NULL DEFAULT FALSE,
            imap_host VARCHAR(255) NOT NULL DEFAULT '',
            imap_port INTEGER NOT NULL DEFAULT 993,
            imap_username VARCHAR(255) NOT NULL DEFAULT '',
            imap_password TEXT NOT NULL DEFAULT '',
            imap_use_ssl BOOLEAN NOT NULL DEFAULT TRUE,
            last_tested_at TIMESTAMP WITHOUT TIME ZONE,
            last_test_ok BOOLEAN NOT NULL DEFAULT FALSE,
            last_test_error TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
            updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS smtp_sync_state (
            id SERIAL PRIMARY KEY,
            inbox_id INTEGER NOT NULL UNIQUE REFERENCES inbox(id) ON DELETE CASCADE,
            uidvalidity BIGINT,
            last_uid INTEGER NOT NULL DEFAULT 0,
            last_sync_at TIMESTAMP WITHOUT TIME ZONE,
            created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
            updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS smtp_thread (
            inbox_id INTEGER NOT NULL REFERENCES inbox(id) ON DELETE CASCADE,
            thread_key VARCHAR(512) NOT NULL,
            subject TEXT NOT NULL DEFAULT '',
            last_received_at TIMESTAMP WITHOUT TIME ZONE,
            is_lead_thread BOOLEAN NOT NULL DEFAULT FALSE,
            unread_lead_reply BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
            updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
            PRIMARY KEY (inbox_id, thread_key)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS smtp_message (
            inbox_id INTEGER NOT NULL REFERENCES inbox(id) ON DELETE CASCADE,
            message_id VARCHAR(512) NOT NULL,
            thread_key VARCHAR(512) NOT NULL,
            rfc_message_id VARCHAR(512),
            in_reply_to VARCHAR(512),
            received_at TIMESTAMP WITHOUT TIME ZONE,
            subject TEXT NOT NULL DEFAULT '',
            from_address VARCHAR(255) NOT NULL DEFAULT '',
            to_addresses TEXT NOT NULL DEFAULT '',
            body_plain TEXT NOT NULL DEFAULT '',
            body_html TEXT NOT NULL DEFAULT '',
            is_read BOOLEAN NOT NULL DEFAULT FALSE,
            direction VARCHAR(16) NOT NULL DEFAULT 'received',
            created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
            updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
            PRIMARY KEY (inbox_id, message_id),
            CONSTRAINT fk_smtp_message_thread FOREIGN KEY (inbox_id, thread_key)
                REFERENCES smtp_thread(inbox_id, thread_key) ON DELETE CASCADE
        )
        """,
        "CREATE INDEX IF NOT EXISTS ix_smtp_thread_inbox_last_date ON smtp_thread (inbox_id, last_received_at)",
        "CREATE INDEX IF NOT EXISTS ix_smtp_message_inbox_thread_date ON smtp_message (inbox_id, thread_key, received_at)",
        "CREATE INDEX IF NOT EXISTS ix_smtp_message_inbox_received ON smtp_message (inbox_id, received_at)",
        "CREATE INDEX IF NOT EXISTS ix_smtp_message_rfc_id ON smtp_message (rfc_message_id)",
        # 2026-09-22: SMTP diagnose + send observability
        #   last_diagnostic_*: staged diagnostic report (Diagnose button / CLI)
        #   last_send_*:       last real send failure + timestamp (all failures,
        #                      including the previously-swallowed transient ones)
        "ALTER TABLE smtp_account ADD COLUMN IF NOT EXISTS last_diagnostic_at TIMESTAMP WITHOUT TIME ZONE NULL",
        "ALTER TABLE smtp_account ADD COLUMN IF NOT EXISTS last_diagnostic_json TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE smtp_account ADD COLUMN IF NOT EXISTS last_send_error TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE smtp_account ADD COLUMN IF NOT EXISTS last_send_at TIMESTAMP WITHOUT TIME ZONE NULL",
        # 2026-09-22: per-campaign RFC 8058 one-click unsubscribe toggle
        "ALTER TABLE campaign ADD COLUMN IF NOT EXISTS add_one_click_unsubscribe BOOLEAN NOT NULL DEFAULT TRUE",
        # 2026-09-23: exact rendered body sent on each EmailLog.  Lets the Sent
        # view and quoted follow-ups reproduce what was actually sent even when
        # the template uses {{random: ...}} (which cannot be re-derived later).
        "ALTER TABLE email_log ADD COLUMN IF NOT EXISTS body TEXT NULL",
        # 2026-11-14: free import-time address check (app/email_check.py)
        "ALTER TABLE lead ADD COLUMN IF NOT EXISTS email_check_status VARCHAR(16) NULL",
        "ALTER TABLE lead ADD COLUMN IF NOT EXISTS email_check_flags VARCHAR(64) NULL",
        "ALTER TABLE lead ADD COLUMN IF NOT EXISTS email_checked_at TIMESTAMP WITHOUT TIME ZONE NULL",
        # 2026-12-11: pre-send address check, reason + typo suggestion
        # (app/send_precheck.py).  Down migration: scripts/migrations/email_precheck_down.sql
        "ALTER TABLE lead ADD COLUMN IF NOT EXISTS email_check_reason VARCHAR(255) NULL",
        "ALTER TABLE lead ADD COLUMN IF NOT EXISTS email_check_suggestion VARCHAR(255) NULL",
        # 2026-11-14: weekly warm-up mode + deliverability auto-stop (app/warmup.py).
        # Existing rows get 'weekly', so every inbox that still ramps follows the
        # weekly schedule from its ramp_up_started_at (fallback created_at).
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS ramp_up_mode VARCHAR(16) NOT NULL DEFAULT 'weekly'",
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS auto_paused_at TIMESTAMP WITHOUT TIME ZONE NULL",
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS auto_pause_reason TEXT NULL",
        "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS auto_pause_reset_at TIMESTAMP WITHOUT TIME ZONE NULL",
        # bounce_event itself is created by create_all (app.models.BounceEvent).
    ]
    # custom_email_override table (IF NOT EXISTS — must be a separate stmt
    # because it uses raw SQL, not ALTER TABLE)
    await conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS custom_email_override (
                id SERIAL PRIMARY KEY,
                campaign_lead_id INTEGER NOT NULL REFERENCES campaign_lead(id) ON DELETE CASCADE,
                sequence_id INTEGER NOT NULL REFERENCES sequence(id) ON DELETE CASCADE,
                subject VARCHAR(512),
                body TEXT,
                is_html BOOLEAN,
                created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                UNIQUE (campaign_lead_id, sequence_id)
            )
            """
        )
    )
    await conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_custom_email_override_cl ON custom_email_override (campaign_lead_id)"
        )
    )
    for stmt in pg_alters:
        await conn.execute(text(stmt))
    await conn.execute(
        text("CREATE UNIQUE INDEX IF NOT EXISTS ix_inbox_connect_token ON inbox (connect_token)")
    )
    await conn.execute(
        text(
            "CREATE TABLE IF NOT EXISTS _app_schema_migrations (id VARCHAR(128) PRIMARY KEY)"
        )
    )

    # 2026-12-11: mobile app.  Additive and nullable, so older code ignores it.
    # Down migration: scripts/migrations/mobile_push_down.sql
    await conn.execute(
        text("ALTER TABLE reply_inbox ADD COLUMN IF NOT EXISTS push_notified_at TIMESTAMP WITHOUT TIME ZONE NULL")
    )
    await conn.execute(text("ALTER TABLE reply_inbox ADD COLUMN IF NOT EXISTS note TEXT NULL"))
    # Rows that exist before the app is deployed must never trigger a push.
    once_push = await conn.execute(
        text(
            """
            INSERT INTO _app_schema_migrations (id)
            VALUES ('20261211_mobile_push_backfill')
            ON CONFLICT (id) DO NOTHING
            RETURNING id
            """
        )
    )
    if once_push.fetchone() is not None:
        await conn.execute(
            text("UPDATE reply_inbox SET push_notified_at = created_at WHERE push_notified_at IS NULL")
        )

    # 2026-11-20: at most one email_log row per sequence step (see
    # ensure_email_log_step_unique_index).  Runs in a SAVEPOINT so an
    # unexpected failure is logged instead of aborting startup.
    try:
        async with conn.begin_nested():
            await ensure_email_log_step_unique_index(conn)
    except Exception:
        logging.getLogger("quickly.db").exception(
            "could not create %s – relying on the send job's dedupe check",
            EMAIL_LOG_STEP_UNIQUE_INDEX,
        )

    # 2026-11-14: inboxes still warming up at the old default cap of 10/day
    # get the new plateau 25 so the weekly schedule (4/9/15/25) governs.
    # One-time only: a cap set to 10 later on purpose stays untouched.
    once_cap = await conn.execute(
        text(
            """
            INSERT INTO _app_schema_migrations (id)
            VALUES ('20261114_weekly_warmup_cap_25')
            ON CONFLICT (id) DO NOTHING
            RETURNING id
            """
        )
    )
    if once_cap.fetchone() is not None:
        await conn.execute(
            text(
                "UPDATE inbox SET max_emails_per_day = 25 "
                "WHERE ramp_up_enabled = TRUE AND max_emails_per_day = 10"
            )
        )

    # Backfill enrollment from legacy lead.status + interest.
    # Sync from lead.status must run once only: enrollment is authoritative afterward; API updates cl only.
    once = await conn.execute(
        text(
            """
            INSERT INTO _app_schema_migrations (id)
            VALUES ('20260325_backfill_enrollment_from_lead_legacy_status')
            ON CONFLICT (id) DO NOTHING
            RETURNING id
            """
        )
    )
    if once.fetchone() is not None:
        await conn.execute(
            text(
                """
                UPDATE campaign_lead AS cl
                SET enrollment_status = CASE
                    WHEN l.status = 'unsubscribed' THEN 'unsubscribed'
                    WHEN l.status = 'bounced' THEN 'bounced'
                    ELSE cl.enrollment_status
                END
                FROM lead AS l
                WHERE l.id = cl.lead_id
                  AND l.status IN ('unsubscribed', 'bounced')
                """
            )
        )
    await conn.execute(
        text(
            """
            UPDATE campaign_lead
            SET enrollment_status = 'wrong_person',
                interest_status = NULL
            WHERE interest_status = 'wrong_person'
            """
        )
    )
    await conn.execute(
        text(
            """
            UPDATE campaign_lead
            SET enrollment_status = 'unsubscribed',
                interest_status = NULL
            WHERE interest_status = 'unsubscribed'
            """
        )
    )


async def init_db():
    from app import models  # noqa: F401 - so Base.metadata has all tables
    from app.settings_manager import initialize_settings

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _run_migrations(conn)

    # Load settings from database into memory
    async with AsyncSessionLocal() as session:
        await initialize_settings(session)