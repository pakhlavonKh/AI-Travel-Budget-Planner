-- =============================================================================
-- AI Travel Planner - Migration 003: Admin role flag on users
-- File: src/database/migrations/003_user_is_admin.sql
-- =============================================================================

BEGIN;

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS is_admin BOOLEAN NOT NULL DEFAULT FALSE;

COMMIT;
