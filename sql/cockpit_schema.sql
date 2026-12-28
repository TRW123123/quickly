-- ============================================================================
-- Cockpit Analytics & Unified Data Layer Schema (PostgreSQL 17 / claw-pg)
-- Idempotent migration: safe to re-run at any time.
-- Does NOT modify or drop any existing quickly.* or content_studio.* tables.
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS cockpit;

-- ----------------------------------------------------------------------------
-- 1. Retention & Content
-- ----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cockpit.content_pieces (
    id              BIGSERIAL PRIMARY KEY,
    piece_key       TEXT NOT NULL,
    brand           TEXT NOT NULL,
    platform        TEXT NOT NULL CHECK (platform IN ('ig', 'tt', 'yt', 'fb')),
    lang            TEXT NOT NULL DEFAULT 'de',
    hook_type       TEXT,
    script_text     TEXT,
    published_at    TIMESTAMPTZ,
    external_id     TEXT,
    source_url      TEXT,
    account_handle  TEXT,
    raw_stueck      TEXT,
    source_system   TEXT,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_cockpit_content_pieces_key_plat_lang
        UNIQUE (piece_key, platform, lang)
);

CREATE INDEX IF NOT EXISTS idx_cockpit_content_pieces_piece_key
    ON cockpit.content_pieces (piece_key);
CREATE INDEX IF NOT EXISTS idx_cockpit_content_pieces_brand_platform
    ON cockpit.content_pieces (brand, platform);
CREATE INDEX IF NOT EXISTS idx_cockpit_content_pieces_published_at
    ON cockpit.content_pieces (published_at DESC);

CREATE TABLE IF NOT EXISTS cockpit.content_snapshots (
    id              BIGSERIAL PRIMARY KEY,
    piece_id        BIGINT NOT NULL
        REFERENCES cockpit.content_pieces (id) ON DELETE CASCADE,
    piece_key       TEXT NOT NULL,
    platform        TEXT NOT NULL CHECK (platform IN ('ig', 'tt', 'yt', 'fb')),
    window_label    TEXT NOT NULL CHECK (window_label IN ('24h', '72h', '7d', '28d', 'latest')),
    measured_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    views           INTEGER NOT NULL DEFAULT 0,
    likes           INTEGER NOT NULL DEFAULT 0,
    comments        INTEGER NOT NULL DEFAULT 0,
    shares          INTEGER NOT NULL DEFAULT 0,
    saves           INTEGER NOT NULL DEFAULT 0,
    avg_watch_s     NUMERIC(10, 2),
    duration_s      NUMERIC(10, 2),
    ret_3s_pct      NUMERIC(6, 2),
    ret_50_pct      NUMERIC(6, 2),
    completion_rate NUMERIC(6, 2),
    skip_rate       NUMERIC(6, 2),
    utm_clicks      INTEGER NOT NULL DEFAULT 0,
    curve_20        JSONB,
    raw_curve       JSONB,
    source_system   TEXT,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_cockpit_content_snapshots_piece_window
        UNIQUE (piece_id, window_label)
);

CREATE INDEX IF NOT EXISTS idx_cockpit_content_snapshots_piece_key
    ON cockpit.content_snapshots (piece_key, platform, window_label);
CREATE INDEX IF NOT EXISTS idx_cockpit_content_snapshots_measured_at
    ON cockpit.content_snapshots (measured_at DESC);

-- ----------------------------------------------------------------------------
-- 2. SEO & Keywords
-- ----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cockpit.seo_daily (
    domain          TEXT NOT NULL,
    day             DATE NOT NULL,
    clicks          INTEGER NOT NULL DEFAULT 0,
    impressions     INTEGER NOT NULL DEFAULT 0,
    ctr             NUMERIC(8, 5),
    avg_position    NUMERIC(8, 2),
    geo_citations   INTEGER NOT NULL DEFAULT 0,
    pages_built     INTEGER NOT NULL DEFAULT 0,
    source_system   TEXT,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (domain, day)
);

CREATE INDEX IF NOT EXISTS idx_cockpit_seo_daily_day
    ON cockpit.seo_daily (day DESC);

CREATE TABLE IF NOT EXISTS cockpit.seo_keywords (
    domain                  TEXT NOT NULL,
    keyword                 TEXT NOT NULL,
    avg_monthly_searches    INTEGER,
    search_volume_range     TEXT,
    competition             TEXT,
    competition_index       INTEGER,
    cpc_low                 NUMERIC(10, 2),
    cpc_high                NUMERIC(10, 2),
    currency                TEXT DEFAULT 'EUR',
    language                TEXT,
    geo                     TEXT,
    source                  TEXT NOT NULL DEFAULT 'google_ads_keyword_planner',
    fetched_at              TIMESTAMPTZ,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (domain, keyword, source)
);

CREATE INDEX IF NOT EXISTS idx_cockpit_seo_keywords_domain_vol
    ON cockpit.seo_keywords (domain, avg_monthly_searches DESC NULLS LAST);

CREATE TABLE IF NOT EXISTS cockpit.seo_pages (
    domain          TEXT NOT NULL,
    url             TEXT NOT NULL,
    status          TEXT,
    clicks_28d      INTEGER NOT NULL DEFAULT 0,
    impressions_28d INTEGER NOT NULL DEFAULT 0,
    position_28d    NUMERIC(8, 2),
    last_crawled    TIMESTAMPTZ,
    source_system   TEXT,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (domain, url)
);

CREATE INDEX IF NOT EXISTS idx_cockpit_seo_pages_domain_clicks
    ON cockpit.seo_pages (domain, clicks_28d DESC);

-- ----------------------------------------------------------------------------
-- 3. Outreach (Unified across Quickly, Instagram, LinkedIn, Email/DM)
-- ----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cockpit.outreach_daily (
    channel             TEXT NOT NULL CHECK (
        channel IN (
            'quickly',
            'insta_autohaus',
            'insta_kiauto',
            'li_pratik',
            'li_meltem',
            'initiativ',
            'seo_geo_dm',
            'ki_karte_dm'
        )
    ),
    campaign_key        TEXT NOT NULL DEFAULT 'default',
    day                 DATE NOT NULL,
    leads_added         INTEGER NOT NULL DEFAULT 0,
    sent                INTEGER NOT NULL DEFAULT 0,
    delivered           INTEGER NOT NULL DEFAULT 0,
    bounced             INTEGER NOT NULL DEFAULT 0,
    replied             INTEGER NOT NULL DEFAULT 0,
    positive_replies    INTEGER NOT NULL DEFAULT 0,
    crm_converted       INTEGER NOT NULL DEFAULT 0,
    deals_won           INTEGER NOT NULL DEFAULT 0,
    source_system       TEXT,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (channel, campaign_key, day)
);

CREATE INDEX IF NOT EXISTS idx_cockpit_outreach_daily_day
    ON cockpit.outreach_daily (day DESC);
CREATE INDEX IF NOT EXISTS idx_cockpit_outreach_daily_channel_day
    ON cockpit.outreach_daily (channel, day DESC);

-- ----------------------------------------------------------------------------
-- 4. CRM & Revenue (Unified across Products, Offers, App Store, Funnels)
-- ----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cockpit.revenue_events (
    id              BIGSERIAL PRIMARY KEY,
    source          TEXT NOT NULL CHECK (
        source IN ('profilfoto_v2', 'angebot', 'appstore', 'kikarte', 'stripe', 'sonstige')
    ),
    product         TEXT NOT NULL,
    day             DATE NOT NULL,
    amount_eur      NUMERIC(12, 2) NOT NULL DEFAULT 0,
    quantity        INTEGER NOT NULL DEFAULT 1,
    status          TEXT NOT NULL CHECK (status IN ('paid', 'open', 'sent', 'failed')),
    utm_source      TEXT,
    external_id     TEXT NOT NULL,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_cockpit_revenue_events_source_ext
        UNIQUE (source, external_id)
);

CREATE INDEX IF NOT EXISTS idx_cockpit_revenue_events_day
    ON cockpit.revenue_events (day DESC);
CREATE INDEX IF NOT EXISTS idx_cockpit_revenue_events_source_status
    ON cockpit.revenue_events (source, status, day DESC);

-- ----------------------------------------------------------------------------
-- 5. Data Gaps (Explicit visibility into missing / stale / broken telemetry)
-- ----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cockpit.data_gaps (
    id              BIGSERIAL PRIMARY KEY,
    area            TEXT NOT NULL,
    metric          TEXT NOT NULL,
    reason          TEXT NOT NULL,
    action          TEXT NOT NULL,
    detected_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    severity        TEXT NOT NULL DEFAULT 'medium' CHECK (
        severity IN ('low', 'medium', 'high', 'critical')
    ),
    CONSTRAINT uq_cockpit_data_gaps_area_metric
        UNIQUE (area, metric)
);

CREATE INDEX IF NOT EXISTS idx_cockpit_data_gaps_severity
    ON cockpit.data_gaps (severity, detected_at DESC);

-- ----------------------------------------------------------------------------
-- 6. Qualified Test-Starts Daily (for /m/zahlen 5-Number Cash Header)
-- ----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cockpit.test_starts_daily (
    product         TEXT NOT NULL,
    day             DATE NOT NULL,
    starts          INTEGER NOT NULL DEFAULT 0,
    source_system   TEXT NOT NULL DEFAULT 'unknown',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (product, day, source_system)
);

CREATE INDEX IF NOT EXISTS idx_cockpit_test_starts_daily_day
    ON cockpit.test_starts_daily (day DESC);

-- ----------------------------------------------------------------------------
-- 7. 1-Gehirn-System (Zeiger + Zeitstrahl statt Kopien for /m/gehirn)
-- ----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cockpit.gehirn_projekte (
    id              TEXT PRIMARY KEY,
    nr              INTEGER NOT NULL,
    name            TEXT NOT NULL,
    kategorie       TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (
        status IN ('AKTIV', 'IN_MESSUNG', 'GESPERRT', 'BEERDIGT')
    ),
    kurzstand       TEXT NOT NULL DEFAULT '',
    owner_modell    TEXT NOT NULL DEFAULT '',
    daten_anker     JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_cockpit_gehirn_projekte_status_nr
    ON cockpit.gehirn_projekte (status, nr);

CREATE TABLE IF NOT EXISTS cockpit.gehirn_timeline (
    id              BIGSERIAL PRIMARY KEY,
    projekt_id      TEXT NOT NULL
        REFERENCES cockpit.gehirn_projekte (id) ON DELETE CASCADE,
    datum           DATE NOT NULL,
    typ             TEXT NOT NULL CHECK (
        typ IN ('SWARM', 'MD', 'STRATEGIE', 'AUDIT', 'DECISION', 'RELEASE')
    ),
    titel           TEXT NOT NULL,
    zusammenfassung TEXT NOT NULL DEFAULT '',
    quelle          TEXT NOT NULL DEFAULT '',
    author_modell   TEXT NOT NULL DEFAULT 'manual',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_cockpit_gehirn_timeline_projekt_datum
    ON cockpit.gehirn_timeline (projekt_id, datum DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_cockpit_gehirn_timeline_typ
    ON cockpit.gehirn_timeline (typ, datum DESC);
