-- V1.7.2 Migration: Private Server-Side Session Storage with Least-Privilege Role
-- Stored in private schema `app_private` (NOT exposed by Supabase PostgREST Data API).
-- Stores SHA-256 hash of opaque session_id (never raw bearer session_id) + AES-256-GCM payload.
-- Review before executing on Supabase SQL Editor. No password is hard-coded here.

CREATE SCHEMA IF NOT EXISTS app_private;

REVOKE ALL ON SCHEMA app_private FROM PUBLIC;
REVOKE ALL ON SCHEMA app_private FROM anon;
REVOKE ALL ON SCHEMA app_private FROM authenticated;

CREATE TABLE IF NOT EXISTS app_private.server_sessions (
    session_id_hash TEXT PRIMARY KEY,
    payload_enc TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_server_sessions_expires
    ON app_private.server_sessions (expires_at);

REVOKE ALL ON TABLE app_private.server_sessions FROM PUBLIC;
REVOKE ALL ON TABLE app_private.server_sessions FROM anon;
REVOKE ALL ON TABLE app_private.server_sessions FROM authenticated;

-- Dedicated least-privilege role (set LOGIN & strong password separately in SQL Editor, never in Git)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'toeic_session_store') THEN
        CREATE ROLE toeic_session_store
            NOLOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOREPLICATION
            NOBYPASSRLS;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA app_private TO toeic_session_store;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app_private.server_sessions TO toeic_session_store;
