-- V119 — the release check: an administrator can let the server ask GitHub, once a day, whether a newer
-- Talus release exists, so an install on an old release learns that a fix is waiting.
--
-- It is OFF until an administrator turns it on, and a new install starts off. While off, the server makes
-- no such request. While on, the request names nothing about this installation (no version, no name, no
-- identifier) and goes to GitHub, never to Talus GIS.
--
-- One row, addressed as id = true, like platform.backup_settings: operational state read by the scheduler
-- and by administrators only.
--
--   enabled                   the administrator's switch
--   decided_at                set when an administrator turns it on or off on purpose; while it is NULL
--                             the portal asks administrators whether to turn it on
--   not_now_version           the release that was running when an administrator answered "Not now";
--                             the question returns only after an upgrade
--   attempted_at / succeeded_at   the last check, and the last one that reached GitHub and was understood
--   latest_tag / latest_published_at / latest_security   what the last good check found
--
-- latest_tag is held to the same strict shape the server accepts (vMAJOR.MINOR.PATCH), so a malformed
-- answer can never be stored and shown. Tier-2, backup-gated.

CREATE TABLE platform.release_check (
    id                   boolean PRIMARY KEY DEFAULT true CHECK (id),

    enabled              boolean NOT NULL DEFAULT false,
    decided_at           timestamptz,
    not_now_version      text CHECK (not_now_version IS NULL OR length(not_now_version) <= 64),

    attempted_at         timestamptz,
    succeeded_at         timestamptz,
    latest_tag           text CHECK (latest_tag IS NULL OR latest_tag ~ '^v[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$'),
    latest_published_at  timestamptz,
    latest_security      boolean NOT NULL DEFAULT false,

    updated_by           uuid REFERENCES platform.users(id),
    updated_at           timestamptz NOT NULL DEFAULT now()
);

-- The single row, off. Every write is an UPDATE of id = true, never an INSERT.
INSERT INTO platform.release_check (id) VALUES (true);

COMMENT ON TABLE platform.release_check IS
    'One row. The optional daily check for a newer Talus release: off until an administrator turns it on; '
    'sends nothing about the installation; asks GitHub only. Read by the scheduler and by administrators.';
