-- App-Kennzahlen aus Google Play und App Store Connect (Tab "Apps" in /m/zahlen).
-- Einmalig als Schema-Eigentuemer anwenden: die App-Rolle `quickly` darf keine Tabellen anlegen.
CREATE SCHEMA IF NOT EXISTS cockpit;

CREATE TABLE IF NOT EXISTS cockpit.store_apps (
    store           TEXT NOT NULL CHECK (store IN ('apple', 'google')),
    app_id          TEXT NOT NULL,
    name            TEXT NOT NULL,
    live_version    TEXT,
    pending_version TEXT,
    status          TEXT,
    rating_avg      NUMERIC(4, 2),
    rating_count    INTEGER,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (store, app_id)
);

CREATE TABLE IF NOT EXISTS cockpit.store_daily (
    store   TEXT NOT NULL CHECK (store IN ('apple', 'google')),
    app_id  TEXT NOT NULL,
    day     DATE NOT NULL,
    metric  TEXT NOT NULL,
    value   NUMERIC(16, 6) NOT NULL,
    PRIMARY KEY (store, app_id, day, metric)
);

CREATE TABLE IF NOT EXISTS cockpit.store_reviews (
    store       TEXT NOT NULL CHECK (store IN ('apple', 'google')),
    app_id      TEXT NOT NULL,
    review_id   TEXT NOT NULL,
    rating      INTEGER,
    title       TEXT NOT NULL DEFAULT '',
    body        TEXT NOT NULL DEFAULT '',
    author      TEXT NOT NULL DEFAULT '',
    territory   TEXT NOT NULL DEFAULT '',
    app_version TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ,
    PRIMARY KEY (store, review_id)
);

GRANT SELECT, INSERT, UPDATE, DELETE ON cockpit.store_apps, cockpit.store_daily, cockpit.store_reviews TO quickly;
