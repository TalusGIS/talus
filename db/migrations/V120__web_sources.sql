-- V120 — scheduled web sources: a layer that is kept up to date from a public web address.
--
-- A publisher gives the address of an ArcGIS feature layer or a GeoJSON document. Talus makes a layer
-- from it and, on a schedule, fetches the address again and brings the layer up to date. Nobody edits
-- that layer in Talus while the source is attached. This is the web-address sibling of the database
-- pull (V110–V113) and its tables mirror those.
--
-- The server fetching an address a person typed needs rules of its own, and three of them live here
-- so that no code path can step around them:
--
--   * an address inside the organization's network is fetched only when an administrator has approved
--     that host and port (web_source_hosts). Public addresses need no approval;
--   * a schedule is never tighter than 60 minutes (a CHECK, not only the form);
--   * a layer with a source attached cannot have editing turned on (a trigger on platform.layers).
--
-- Five tables:
--
--   web_source_settings  one row: the administrator's switch for the whole feature. On by default;
--                        while off, no source is accepted and no run fires.
--   web_source_hosts     the inside hosts an administrator has approved, each a host AND a port, with
--                        who approved it and when. `allow_http` permits an unencrypted address for
--                        that host only; `ca_pem` is one more certificate authority to trust for it
--                        (an organization's own). Verification is never switched off.
--   web_sources          one row per refreshed layer: where it comes from, how its rows are matched
--                        between runs, its schedule, and whether it is stale. `owner_id` is the person
--                        whose identity each run writes under; it follows the layer when the layer
--                        changes hands. No credential is stored: a source is public.
--   web_source_runs      every run: what started it, who, when, what changed, how much was fetched,
--                        and one bounded line on failure. At most one run per source is live.
--   web_source_rows      the comparison state: for each row copied, the key it had at the source, the
--                        row it became here, and a hash of its content, so a run writes only what
--                        changed and the audit trail records real change only.
--
-- Tier-2, backup-gated.

-- ---------------------------------------------------------------------------------------------
-- The switch. One row, addressed as id = true; every write is an UPDATE.
-- ---------------------------------------------------------------------------------------------
CREATE TABLE platform.web_source_settings (
    id          boolean PRIMARY KEY DEFAULT true CHECK (id),
    enabled     boolean NOT NULL DEFAULT true,
    updated_by  uuid REFERENCES platform.users(id),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
INSERT INTO platform.web_source_settings (id) VALUES (true);
COMMENT ON TABLE platform.web_source_settings IS
    'One row. The administrator''s switch for scheduled web sources: while off, no source is accepted and no run fires.';

-- ---------------------------------------------------------------------------------------------
-- Approved inside hosts. Only an administrator writes here.
-- ---------------------------------------------------------------------------------------------
CREATE TABLE platform.web_source_hosts (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    host         text NOT NULL CHECK (length(host) BETWEEN 1 AND 253 AND host = lower(host) AND host !~ '[[:space:]]'),
    port         integer NOT NULL CHECK (port BETWEEN 1 AND 65535),
    allow_http   boolean NOT NULL DEFAULT false,
    ca_pem       text CHECK (ca_pem IS NULL OR length(ca_pem) <= 65536),
    note         text CHECK (note IS NULL OR length(note) <= 200),
    approved_by  uuid NOT NULL REFERENCES platform.users(id),
    approved_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (host, port)
);
COMMENT ON TABLE platform.web_source_hosts IS
    'Inside-network hosts an administrator has approved as web sources, each a host and a port. Public addresses need none.';

-- ---------------------------------------------------------------------------------------------
-- Sources.
-- ---------------------------------------------------------------------------------------------
CREATE TABLE platform.web_sources (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    target_layer_id  text NOT NULL UNIQUE REFERENCES platform.layers(layer_id) ON DELETE CASCADE,
    kind             text NOT NULL CHECK (kind IN ('arcgis-feature', 'geojson')),
    url              text NOT NULL CHECK (length(url) BETWEEN 1 AND 2048),
    host             text NOT NULL CHECK (length(host) BETWEEN 1 AND 253),     -- for the overview and the logs; the url is the authority
    port             integer NOT NULL CHECK (port BETWEEN 1 AND 65535),

    -- The plan: which source fields are copied and what each becomes here.
    fields           jsonb NOT NULL CHECK (jsonb_typeof(fields) = 'array'),
    -- How a row is recognised from one run to the next: a field of the source, or its content.
    key_kind         text NOT NULL DEFAULT 'content' CHECK (key_kind IN ('globalid', 'objectid', 'field', 'content')),
    key_field        text CHECK (key_field IS NULL OR length(key_field) BETWEEN 1 AND 128),
    -- An empty answer is a failed run unless the owner says this source really can be empty.
    can_be_empty     boolean NOT NULL DEFAULT false,

    timezone         text NOT NULL DEFAULT 'UTC' CHECK (length(timezone) BETWEEN 1 AND 64),   -- for "nightly at an hour"
    schedule_kind    text NOT NULL DEFAULT 'manual' CHECK (schedule_kind IN ('manual', 'nightly', 'interval')),
    schedule_hour    smallint CHECK (schedule_hour IS NULL OR schedule_hour BETWEEN 0 AND 23),
    schedule_minutes integer CHECK (schedule_minutes IS NULL OR schedule_minutes >= 60),
    next_run_at      timestamptz,
    stale_since      timestamptz,
    last_success_at  timestamptz,
    last_error       text CHECK (last_error IS NULL OR length(last_error) <= 300),

    owner_id         uuid NOT NULL REFERENCES platform.users(id),
    created_by       uuid NOT NULL REFERENCES platform.users(id),
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT web_sources_key_shape CHECK ((key_kind = 'content') = (key_field IS NULL)),
    CONSTRAINT web_sources_schedule_shape CHECK (
        (schedule_kind = 'manual'   AND schedule_hour IS NULL AND schedule_minutes IS NULL) OR
        (schedule_kind = 'nightly'  AND schedule_hour IS NOT NULL AND schedule_minutes IS NULL) OR
        (schedule_kind = 'interval' AND schedule_hour IS NULL AND schedule_minutes IS NOT NULL)
    )
);
CREATE INDEX web_sources_owner_idx ON platform.web_sources (owner_id);
CREATE INDEX web_sources_due_idx ON platform.web_sources (next_run_at) WHERE schedule_kind <> 'manual';
COMMENT ON TABLE platform.web_sources IS
    'One public web address (ArcGIS feature layer or GeoJSON) kept as one layer, refreshed on a schedule of 60 minutes or more. Holds no credential.';

-- ---------------------------------------------------------------------------------------------
-- Runs.
-- ---------------------------------------------------------------------------------------------
CREATE TABLE platform.web_source_runs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id       uuid NOT NULL REFERENCES platform.web_sources(id) ON DELETE CASCADE,
    status          text NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'running', 'completed', 'failed', 'canceled')),
    trigger         text NOT NULL DEFAULT 'manual' CHECK (trigger IN ('manual', 'schedule')),
    total_rows      integer,
    processed_rows  integer NOT NULL DEFAULT 0,
    inserted_rows   integer NOT NULL DEFAULT 0,
    updated_rows    integer NOT NULL DEFAULT 0,
    deleted_rows    integer NOT NULL DEFAULT 0,
    unchanged_rows  integer NOT NULL DEFAULT 0,
    failed_rows     integer NOT NULL DEFAULT 0,
    error_sample    jsonb NOT NULL DEFAULT '[]'::jsonb,
    error           text CHECK (error IS NULL OR length(error) <= 300),
    bytes_fetched   bigint NOT NULL DEFAULT 0,
    pages_fetched   integer NOT NULL DEFAULT 0,
    created_by      uuid NOT NULL REFERENCES platform.users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    finished_at     timestamptz,
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX web_source_runs_queue_idx ON platform.web_source_runs (status, created_at);
CREATE INDEX web_source_runs_source_idx ON platform.web_source_runs (source_id, created_at DESC);
-- At most one run per source is waiting or running, whatever asked for it.
CREATE UNIQUE INDEX web_source_runs_one_live ON platform.web_source_runs (source_id)
    WHERE status IN ('pending', 'running');
COMMENT ON TABLE platform.web_source_runs IS
    'Every run of a web source: what started it, who, when, what changed, bytes and pages fetched, and one bounded failure line.';

-- ---------------------------------------------------------------------------------------------
-- Comparison state.
-- ---------------------------------------------------------------------------------------------
CREATE TABLE platform.web_source_rows (
    source_id   uuid NOT NULL REFERENCES platform.web_sources(id) ON DELETE CASCADE,
    source_key  text NOT NULL CHECK (length(source_key) BETWEEN 1 AND 512),
    row_id      uuid NOT NULL,
    row_hash    text NOT NULL CHECK (length(row_hash) = 64),       -- sha256 hex of the row as stored
    seen_run_id uuid,
    PRIMARY KEY (source_id, source_key)
);
CREATE INDEX web_source_rows_row_idx ON platform.web_source_rows (source_id, row_id);
COMMENT ON TABLE platform.web_source_rows IS
    'Web source comparison state: the key a row had at the source, the row it became here, and a hash of its content.';

-- ---------------------------------------------------------------------------------------------
-- The edit lock. A run writes the layer directly, never through the editing doors, so the lock costs
-- the refresh nothing; an owner cannot turn editing on while the source is attached. Detaching
-- deletes the web_sources row first, and editing can be turned on after that. It stands beside the
-- database pull's own lock (V113), which is unchanged.
-- ---------------------------------------------------------------------------------------------
CREATE FUNCTION platform.web_source_lock_guard() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    IF (NEW.editing_enabled OR NEW.edit_add OR NEW.edit_attributes OR NEW.edit_geometry OR NEW.edit_delete)
       AND EXISTS (SELECT 1 FROM platform.web_sources s WHERE s.target_layer_id = NEW.layer_id) THEN
        RAISE EXCEPTION 'layer % is kept up to date from a web address; detach the source to edit it', NEW.layer_id
            USING ERRCODE = 'check_violation', HINT = 'web_source_locked';
    END IF;
    RETURN NEW;
END
$fn$;
CREATE TRIGGER web_source_lock
    BEFORE UPDATE OF editing_enabled, edit_add, edit_attributes, edit_geometry, edit_delete ON platform.layers
    FOR EACH ROW EXECUTE FUNCTION platform.web_source_lock_guard();

-- The other direction: a source cannot be attached to a layer that is editable at that moment.
CREATE FUNCTION platform.web_source_attach_guard() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    IF EXISTS (SELECT 1 FROM platform.layers l WHERE l.layer_id = NEW.target_layer_id
               AND (l.editing_enabled OR l.edit_add OR l.edit_attributes OR l.edit_geometry OR l.edit_delete)) THEN
        RAISE EXCEPTION 'layer % is editable; turn editing off before attaching a web source', NEW.target_layer_id
            USING ERRCODE = 'check_violation', HINT = 'web_source_target_editable';
    END IF;
    RETURN NEW;
END
$fn$;
CREATE TRIGGER web_source_attach
    BEFORE INSERT OR UPDATE OF target_layer_id ON platform.web_sources
    FOR EACH ROW EXECUTE FUNCTION platform.web_source_attach_guard();
