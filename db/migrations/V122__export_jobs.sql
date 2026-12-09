-- V122 — the export of everything: its job, and the one-use link to its archive.
--
-- An administrator can ask the server to write every layer, table and attachment into one archive
-- of files that open without Talus. The work runs in the background, one export at a time, the way
-- the import jobs of V089 do: a row here holds the job's state and counts, and a worker in the api
-- does the reading and writing.
--
-- What is NOT stored here, on purpose:
--   * no path. The archive's folder is named from the job's id by the server, so nothing a person
--     typed, and nothing in this table, can say where a file is read from.
--   * no link. A download link is a random ticket that works once, for a short time. Only its
--     SHA-256 is kept, so reading this table gives nobody a way to fetch an archive.
--   * no token, password or key of any kind.
--
-- Creates two tables and three indexes. Alters nothing and drops nothing.

CREATE TABLE platform.export_jobs (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    -- 'everything' is the only scope written today. 'layer' and layer_id are here so that a later
    -- export of one whole layer can use this table as it stands.
    scope              text NOT NULL DEFAULT 'everything' CHECK (scope IN ('everything', 'layer')),
    layer_id           text REFERENCES platform.layers(layer_id) ON DELETE CASCADE,
    status             text NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending', 'running', 'completed', 'failed', 'canceled', 'removed')),
    include_rasters    boolean NOT NULL DEFAULT false,
    cancel_requested   boolean NOT NULL DEFAULT false,   -- the worker stops at its next batch
    estimate_bytes     bigint,                           -- what the disk check expected
    layers_total       integer,
    layers_done        integer NOT NULL DEFAULT 0,
    rows_written       bigint  NOT NULL DEFAULT 0,
    files_written      integer NOT NULL DEFAULT 0,       -- attachments and rasters copied
    archive_name       text,                             -- the download's file name; never a path
    archive_bytes      bigint,
    archive_sha256     text,
    warnings           jsonb NOT NULL DEFAULT '[]'::jsonb,  -- a short list; the worker bounds it
    error              text,                             -- why a failed job failed, one line
    created_by         uuid NOT NULL REFERENCES platform.users(id),
    created_at         timestamptz NOT NULL DEFAULT now(),
    started_at         timestamptz,
    finished_at        timestamptz,
    updated_at         timestamptz NOT NULL DEFAULT now(),  -- bumped as the worker goes
    expires_at         timestamptz,                      -- when housekeeping removes the archive
    removed_at         timestamptz,
    removed_because    text CHECK (removed_because IN ('expired', 'deleted', 'replaced')),
    download_count     integer NOT NULL DEFAULT 0,
    last_downloaded_at timestamptz,
    CONSTRAINT export_jobs_layer_scope CHECK ((scope = 'layer') = (layer_id IS NOT NULL)),
    CONSTRAINT export_jobs_warnings_is_array CHECK (jsonb_typeof(warnings) = 'array')
);

-- One export of everything at a time. Held by the database itself, so two requests arriving
-- together cannot both start one whatever the code above them does.
CREATE UNIQUE INDEX export_jobs_one_running ON platform.export_jobs (scope)
    WHERE scope = 'everything' AND status IN ('pending', 'running');

CREATE INDEX export_jobs_created_idx ON platform.export_jobs (created_at DESC);

COMMENT ON TABLE platform.export_jobs IS
    'Background export jobs. State and counts only: no path, no link and no secret is stored. '
    'The archive''s folder is derived from the job id.';

CREATE TABLE platform.export_download_tickets (
    ticket_hash  bytea PRIMARY KEY,                      -- SHA-256 of the ticket, never the ticket
    job_id       uuid NOT NULL REFERENCES platform.export_jobs(id) ON DELETE CASCADE,
    minted_by    uuid NOT NULL REFERENCES platform.users(id),
    minted_at    timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    used_at      timestamptz,                            -- set by the one request that redeems it
    CONSTRAINT export_download_tickets_hash_len CHECK (octet_length(ticket_hash) = 32)
);

CREATE INDEX export_download_tickets_expiry_idx ON platform.export_download_tickets (expires_at);

COMMENT ON TABLE platform.export_download_tickets IS
    'One-use, short-lived links to an export archive. Holds the SHA-256 of each ticket only.';
