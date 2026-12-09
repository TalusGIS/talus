-- V121 — scheduled web sources: three guards tightened before anything uses the tables of V120.
--
--   1. Attaching a source and turning editing on, at the same instant. V120 has a guard on each
--      side: a source cannot be attached to an editable layer, and editing cannot be turned on for
--      a layer with a source. Two transactions doing one each at the same moment could both pass,
--      because neither had yet seen the other's change. The attach guard now locks the layer's row
--      first, so the two take turns and the second one sees what the first did.
--   2. One layer, one refresher. A layer that a database pull keeps up to date cannot also be given
--      a web source; two refreshers writing one layer would undo each other.
--   3. The switch is one row for good. The role that serves requests may read and update it; it
--      can no longer insert or delete it, so "no row" is not a state the portal can reach.
--
-- And two small things for the administrator's list of approved hosts: a source's host is stored in
-- lower case like an approval's, and the pair (host, port) is indexed, since the list counts the
-- sources that use each approval.
--
-- Tier-2, backup-gated.

CREATE OR REPLACE FUNCTION platform.web_source_attach_guard() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    -- Take the layer's row first. A change to its edit flags that is under way finishes before the
    -- test below, and one that starts later waits for this transaction and then sees the source.
    PERFORM 1 FROM platform.layers l WHERE l.layer_id = NEW.target_layer_id FOR UPDATE;

    IF EXISTS (SELECT 1 FROM platform.layers l WHERE l.layer_id = NEW.target_layer_id
               AND (l.editing_enabled OR l.edit_add OR l.edit_attributes OR l.edit_geometry OR l.edit_delete)) THEN
        RAISE EXCEPTION 'layer % is editable; turn editing off before attaching a web source', NEW.target_layer_id
            USING ERRCODE = 'check_violation', HINT = 'web_source_target_editable';
    END IF;
    IF EXISTS (SELECT 1 FROM platform.sql_pulls p WHERE p.target_layer_id = NEW.target_layer_id) THEN
        RAISE EXCEPTION 'layer % is kept up to date from a database pull; it cannot also have a web source', NEW.target_layer_id
            USING ERRCODE = 'check_violation', HINT = 'web_source_target_pulled';
    END IF;
    RETURN NEW;
END
$fn$;

REVOKE INSERT, DELETE, TRUNCATE ON platform.web_source_settings FROM talus_app;

ALTER TABLE platform.web_sources
    ADD CONSTRAINT web_sources_host_lower CHECK (host = lower(host));
CREATE INDEX web_sources_host_port_idx ON platform.web_sources (host, port);
