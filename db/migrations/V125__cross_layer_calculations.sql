-- V125 — calculations the server alone can make (decision-forms-ft4-cross-layer-calculations.md §4, §9).
-- Tier-2, backup-gated. ft2's calculated fields read only the record being saved; these read ANOTHER layer or
-- table, or the record as it was before the save. Still one named operation per field, nothing parsed:
--
--   lookup      the value of field `take` in the record of layer `layer` whose `layerKey` equals this record's `key`
--               (compared as text); several matches, the lowest objectid
--   in_polygon  the value of field `take` of the polygon of `layer` the record sits in (a line's or polygon's point
--               on its surface); overlaps, the lowest objectid; outside every polygon, empty
--   nearest     the value of field `take` of the nearest feature of `layer` within `within` metres on the ground
--   number      a running number: `prefix`, `start`, `width` (HYD-00042); kept once filled, filled when empty
--   stamp       the time `field` became `value`, in a date-and-time field; kept otherwise
--
--   1. platform.layer_fields: the calculation check gains the five names, and a calculation naming another layer
--      must name it by a layer table's id (the api checks it exists and that the author owns both layers).
--   2. platform.layer_field_counters: each running number's next value.
--   3. platform.ensure_props_key_index: the index a lookup reads its source by, made when a lookup is set up
--      (by the owner role only, as provisioning is).
--   4. assets.fn_apply_calculations restated WHOLE with the record as it was (p_old) and the five branches; the
--      four-argument version it replaces is dropped after —
--   5. assets.fn_validate_layer_props restated WHOLE from V124 (the house rule for trigger bodies), changed in two
--      places only: the location is read for in_polygon and nearest too, and the old record is passed on.
--
-- No data is changed: no field uses the new operations yet.

ALTER TABLE platform.layer_fields DROP CONSTRAINT layer_fields_calc_shape;
ALTER TABLE platform.layer_fields
    ADD CONSTRAINT layer_fields_calc_shape CHECK (
        calc IS NULL OR (
            jsonb_typeof(calc) = 'object'
            AND (calc ->> 'op') IN ('copy', 'join', 'value_map', 'range', 'sum', 'difference', 'product',
                                    'times', 'round', 'point_x', 'point_y', 'days_between', 'add_days',
                                    'lookup', 'in_polygon', 'nearest', 'number', 'stamp')
            AND (NOT (calc ? 'layer') OR (calc ->> 'layer') ~ '^tal_[0-9a-f]{8}$')
        )
    );

CREATE TABLE platform.layer_field_counters (
    layer_id   text   NOT NULL REFERENCES platform.layers(layer_id) ON DELETE CASCADE,
    field_key  text   NOT NULL,
    next_value bigint NOT NULL,
    PRIMARY KEY (layer_id, field_key)
);

-- The index a lookup reads its source by: (props ->> key). Made once, when a lookup is set up; a no-op when it
-- exists. Table DDL, so it is the owner role's (the api calls it through its owner pool, as it provisions).
CREATE OR REPLACE FUNCTION platform.ensure_props_key_index(p_layer text, p_key text) RETURNS void AS $$
BEGIN
    IF p_layer !~ '^tal_[0-9a-f]{8}$' OR p_key !~ '^[a-z][a-z0-9_]{0,62}$' THEN
        RAISE EXCEPTION 'ensure_props_key_index: not a layer and field key' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON assets.%I ((props ->> %L))',
                   p_layer || '_k_' || substr(md5(p_key), 1, 8), p_layer, p_key);
END;
$$ LANGUAGE plpgsql;
REVOKE EXECUTE ON FUNCTION platform.ensure_props_key_index(text, text) FROM PUBLIC, talus_app;

-- The other layer a calculation reads, by id: returned only when it is the id of a layer table that exists,
-- so the caller can quote it as an identifier; NULL otherwise (the calculation then gives empty).
CREATE OR REPLACE FUNCTION assets.calc_source(p_layer text) RETURNS text AS $$
    SELECT CASE
        WHEN p_layer ~ '^tal_[0-9a-f]{8}$'
             AND EXISTS (SELECT 1 FROM platform.layers WHERE layer_id = p_layer)
             AND to_regclass('assets.' || p_layer) IS NOT NULL
        THEN p_layer
        ELSE NULL
    END
$$ LANGUAGE sql STABLE;

-- A value read from another layer, as the field it is written to holds it: text as text (a number or yes/no as
-- written), anything else as it is; empty as NULL.
CREATE OR REPLACE FUNCTION assets.calc_as_target(v jsonb, p_type text) RETURNS jsonb AS $$
    SELECT CASE
        WHEN v IS NULL OR jsonb_typeof(v) = 'null' THEN NULL
        WHEN p_type = 'text' THEN CASE WHEN assets.calc_text(v) IS NULL THEN NULL ELSE to_jsonb(assets.calc_text(v)) END
        ELSE v
    END
$$ LANGUAGE sql STABLE;

CREATE OR REPLACE FUNCTION assets.fn_apply_calculations(p_layer text, p_props jsonb, p_op text, p_geom geometry,
                                                        p_old jsonb)
RETURNS jsonb AS $$
DECLARE
    f       record;
    v_props jsonb := p_props;
    v_cur   jsonb;
    v_res   jsonb;
    v_t     text;
    v_n     numeric;
    v_m     numeric;
    v_any   boolean;
    v_parts text[];
    v_key   text;
    v_r     jsonb;
    v_g     geometry;
    v_srid  integer;
    v_d     date;
    v_e     date;
    v_big   bigint;
    v_w     integer;
    v_src   text;
BEGIN
    FOR f IN
        SELECT field_key, data_type, calc, calc_mode
        FROM platform.layer_fields
        WHERE layer_id = p_layer AND active AND calc IS NOT NULL
        ORDER BY calc_rank, field_key
    LOOP
        -- V125: a running number is kept once the record has one (whatever a client sends) and filled whenever the
        -- field is empty, on any save, so Recalculate numbers the records that have none. One counter per field,
        -- in platform.layer_field_counters, moved on in the same transaction (a failed save takes its number back
        -- with it); a number is never reused after a delete.
        IF (f.calc ->> 'op') = 'number' THEN
            v_cur := p_old -> f.field_key;
            v_t := assets.calc_text(v_cur);
            IF v_t IS NOT NULL AND v_t <> '' THEN
                v_props := v_props || jsonb_build_object(f.field_key, v_cur);
            ELSE
                INSERT INTO platform.layer_field_counters AS c (layer_id, field_key, next_value)
                VALUES (p_layer, f.field_key, GREATEST(COALESCE((f.calc ->> 'start')::bigint, 1), 0) + 1)
                ON CONFLICT (layer_id, field_key) DO UPDATE
                    SET next_value = GREATEST(c.next_value, COALESCE((f.calc ->> 'start')::bigint, 1)) + 1
                RETURNING c.next_value - 1 INTO v_big;
                v_t := v_big::text;
                v_w := COALESCE((f.calc ->> 'width')::int, 0);
                IF char_length(v_t) < v_w THEN v_t := lpad(v_t, v_w, '0'); END IF;
                v_props := v_props || jsonb_build_object(f.field_key, COALESCE(f.calc ->> 'prefix', '') || v_t);
            END IF;
            CONTINUE;
        END IF;

        -- V125: a completion stamp, the time field X became value V: set on a new record that has it, or on an
        -- edit that changes X to V; otherwise the stamp the record had is kept, whatever a client sends.
        IF (f.calc ->> 'op') = 'stamp' THEN
            v_t := assets.calc_text(v_props -> (f.calc ->> 'field'));
            IF v_t IS NOT NULL AND v_t = (f.calc ->> 'value')
               AND (p_op = 'INSERT' OR assets.calc_text(p_old -> (f.calc ->> 'field')) IS DISTINCT FROM v_t) THEN
                v_props := v_props || jsonb_build_object(f.field_key,
                    to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'));
            ELSIF p_op <> 'INSERT' AND p_old IS NOT NULL AND (p_old ? f.field_key) THEN
                v_props := v_props || jsonb_build_object(f.field_key, p_old -> f.field_key);
            ELSE
                v_props := v_props - f.field_key;
            END IF;
            CONTINUE;
        END IF;

        IF f.calc_mode = 'on_create' THEN
            -- filled once, when the record is created and the field is still empty; an ordinary field after
            IF p_op <> 'INSERT' THEN CONTINUE; END IF;
            v_cur := v_props -> f.field_key;
            IF v_cur IS NOT NULL AND jsonb_typeof(v_cur) <> 'null'
               AND NOT (jsonb_typeof(v_cur) = 'string' AND (v_cur #>> '{}') = '') THEN
                CONTINUE;
            END IF;
        END IF;

        v_res := NULL;
        CASE f.calc ->> 'op'
        WHEN 'copy' THEN
            v_cur := v_props -> (f.calc ->> 'field');
            IF f.data_type = 'text' THEN
                v_t := assets.calc_text(v_cur);
                v_res := CASE WHEN v_t IS NULL THEN NULL ELSE to_jsonb(v_t) END;
            ELSIF v_cur IS NOT NULL AND jsonb_typeof(v_cur) <> 'null' THEN
                v_res := v_cur;
            END IF;
        WHEN 'join' THEN
            v_parts := ARRAY[]::text[];
            FOR v_key IN SELECT jsonb_array_elements_text(f.calc -> 'fields') LOOP
                v_t := assets.calc_text(v_props -> v_key);
                IF v_t IS NOT NULL AND v_t <> '' THEN v_parts := v_parts || v_t; END IF;
            END LOOP;
            IF cardinality(v_parts) > 0 THEN
                v_res := to_jsonb(array_to_string(v_parts, COALESCE(f.calc ->> 'sep', '')));
            END IF;
        WHEN 'value_map' THEN
            v_t := assets.calc_text(v_props -> (f.calc ->> 'field'));
            IF v_t IS NOT NULL AND v_t <> '' THEN
                IF jsonb_typeof(f.calc -> 'map') = 'object' AND (f.calc -> 'map') ? v_t THEN
                    v_res := f.calc -> 'map' -> v_t;
                ELSE
                    v_res := f.calc -> 'otherwise';
                END IF;
            END IF;
        WHEN 'range' THEN
            v_n := assets.calc_num(v_props -> (f.calc ->> 'field'));
            IF v_n IS NOT NULL THEN
                FOR v_r IN SELECT jsonb_array_elements(f.calc -> 'ranges') LOOP
                    IF v_n <= (v_r ->> 'upTo')::numeric THEN
                        v_res := v_r -> 'value';
                        EXIT;
                    END IF;
                END LOOP;
                IF v_res IS NULL THEN v_res := f.calc -> 'otherwise'; END IF;
            END IF;
        WHEN 'sum' THEN
            v_any := false;
            v_n := 0;
            FOR v_key IN SELECT jsonb_array_elements_text(f.calc -> 'fields') LOOP
                v_m := assets.calc_num(v_props -> v_key);
                IF v_m IS NOT NULL THEN v_n := v_n + v_m; v_any := true; END IF;
            END LOOP;
            IF v_any THEN v_res := assets.calc_number_out(v_n); END IF;
        WHEN 'difference' THEN
            v_n := assets.calc_num(v_props -> (f.calc -> 'fields' ->> 0));
            v_m := assets.calc_num(v_props -> (f.calc -> 'fields' ->> 1));
            v_res := assets.calc_number_out(v_n - v_m);
        WHEN 'product' THEN
            v_n := assets.calc_num(v_props -> (f.calc -> 'fields' ->> 0));
            v_m := assets.calc_num(v_props -> (f.calc -> 'fields' ->> 1));
            v_res := assets.calc_number_out(v_n * v_m);
        WHEN 'times' THEN
            v_n := assets.calc_num(v_props -> (f.calc ->> 'field'));
            v_res := assets.calc_number_out(v_n * (f.calc ->> 'by')::numeric);
        WHEN 'round' THEN
            v_n := assets.calc_num(v_props -> (f.calc ->> 'field'));
            v_res := assets.calc_number_out(round(v_n, COALESCE((f.calc ->> 'places')::int, 0)));
        WHEN 'point_x', 'point_y' THEN
            -- the record's own location, as stored (its SRID kept); NULL for a record without one
            BEGIN
                v_g := p_geom;
                IF v_g IS NOT NULL AND GeometryType(v_g) = 'POINT' THEN
                    IF (f.calc ->> 'crs') = 'layer' THEN
                        SELECT working_srid INTO v_srid FROM platform.layers WHERE layer_id = p_layer;
                        v_g := ST_Transform(v_g, COALESCE(v_srid, 4326));
                    ELSE
                        v_g := ST_Transform(v_g, 4326);
                    END IF;
                    v_res := assets.calc_number_out(
                        CASE WHEN (f.calc ->> 'op') = 'point_x' THEN ST_X(v_g) ELSE ST_Y(v_g) END::numeric);
                END IF;
            EXCEPTION WHEN others THEN
                v_res := NULL;
            END;
        WHEN 'days_between' THEN
            v_d := assets.calc_day(v_props -> (f.calc -> 'fields' ->> 0));
            v_e := assets.calc_day(v_props -> (f.calc -> 'fields' ->> 1));
            IF v_d IS NOT NULL AND v_e IS NOT NULL THEN v_res := to_jsonb(v_e - v_d); END IF;
        WHEN 'add_days' THEN
            v_d := assets.calc_day(v_props -> (f.calc ->> 'field'));
            IF v_d IS NOT NULL THEN
                v_res := to_jsonb(to_char(v_d + (f.calc ->> 'days')::int, 'YYYY-MM-DD'));
            END IF;
        -- V125: values read from another layer or table, as of this save. The other layer is named by its id,
        -- which assets.calc_source checks before it is quoted as an identifier; field keys are literals. Anything
        -- unexpected (the other layer gone, a bad shape) gives an empty value rather than blocking the save.
        WHEN 'lookup' THEN
            v_t := assets.calc_text(v_props -> (f.calc ->> 'key'));
            v_src := assets.calc_source(f.calc ->> 'layer');
            IF v_t IS NOT NULL AND v_t <> '' AND v_src IS NOT NULL THEN
                BEGIN
                    EXECUTE format('SELECT props -> %L FROM assets.%I WHERE (props ->> %L) = $1 ORDER BY objectid LIMIT 1',
                                   f.calc ->> 'take', v_src, f.calc ->> 'layerKey')
                        INTO v_cur USING v_t;
                EXCEPTION WHEN others THEN
                    v_cur := NULL;
                END;
                v_res := assets.calc_as_target(v_cur, f.data_type);
            END IF;
        WHEN 'in_polygon' THEN
            v_src := assets.calc_source(f.calc ->> 'layer');
            IF p_geom IS NOT NULL AND v_src IS NOT NULL THEN
                BEGIN
                    v_srid := Find_SRID('assets', v_src, 'geom');
                    v_g := CASE WHEN GeometryType(p_geom) = 'POINT' THEN p_geom ELSE ST_PointOnSurface(p_geom) END;
                    EXECUTE format('SELECT props -> %L FROM assets.%I WHERE ST_Intersects(geom, $1) ORDER BY objectid LIMIT 1',
                                   f.calc ->> 'take', v_src)
                        INTO v_cur USING ST_Transform(v_g, v_srid);
                EXCEPTION WHEN others THEN
                    v_cur := NULL;
                END;
                v_res := assets.calc_as_target(v_cur, f.data_type);
            END IF;
        WHEN 'nearest' THEN
            -- the eight nearest by the index, then the nearest of those measured on the ground, within the reach
            v_src := assets.calc_source(f.calc ->> 'layer');
            IF p_geom IS NOT NULL AND v_src IS NOT NULL THEN
                BEGIN
                    v_srid := Find_SRID('assets', v_src, 'geom');
                    EXECUTE format(
                        'SELECT v FROM (SELECT props -> %L AS v, objectid, '
                        || 'ST_Distance(ST_Transform(geom, 4326)::geography, ST_Transform($1, 4326)::geography) AS d '
                        || 'FROM assets.%I ORDER BY geom <-> $1 LIMIT 8) c WHERE d <= $2 ORDER BY d, objectid LIMIT 1',
                        f.calc ->> 'take', v_src)
                        INTO v_cur USING ST_Transform(p_geom, v_srid), (f.calc ->> 'within')::float8;
                EXCEPTION WHEN others THEN
                    v_cur := NULL;
                END;
                v_res := assets.calc_as_target(v_cur, f.data_type);
            END IF;
        ELSE
            v_res := NULL;
        END CASE;

        IF v_res IS NULL OR jsonb_typeof(v_res) = 'null' THEN
            v_props := v_props - f.field_key;
        ELSE
            v_props := v_props || jsonb_build_object(f.field_key, v_res);
        END IF;
    END LOOP;
    RETURN v_props;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION assets.fn_validate_layer_props() RETURNS trigger AS $$
DECLARE
    v_layer text  := TG_TABLE_NAME;
    v_props jsonb := COALESCE(NEW.props, '{}'::jsonb);
    v_old   jsonb := CASE WHEN TG_OP = 'UPDATE' THEN COALESCE(OLD.props, '{}'::jsonb) ELSE NULL END;
    f       record;
    v_val   jsonb;
    v_txt   text;
    v_num   numeric;
    v_key   text;
    v_known text[];
    v_par   jsonb;
    v_allowed jsonb;
    v_form  jsonb;
    v_rule  jsonb;
    v_cond  jsonb;
    v_cf    text;
    v_hold  boolean;
    v_actor text;
    v_ts    timestamptz;
    v_geom  geometry;
BEGIN
    -- V104: the two new default tokens. `now` = ISO-8601 UTC timestamp (text fields; V123: and date-and-time
    -- fields, in the same spelling the datetime branch below accepts); `current_user` =
    -- the acting user's display name, resolved from the audit GUC every product write already sets
    -- (app.current_user_id). A write with no actor GUC (psql, a bulk job) simply leaves the key absent —
    -- a token never invents an identity.
    v_actor := NULL;
    BEGIN
        IF current_setting('app.current_user_id', true) IS NOT NULL AND current_setting('app.current_user_id', true) <> '' THEN
            SELECT COALESCE(display_name, username, email) INTO v_actor
            FROM platform.users WHERE id = current_setting('app.current_user_id', true)::uuid;
        END IF;
    EXCEPTION WHEN others THEN
        v_actor := NULL;
    END;
    FOR f IN
        SELECT field_key, default_value, default_kind
        FROM platform.layer_fields
        WHERE layer_id = v_layer AND active
    LOOP
        -- defaults (absent key only): 'today' token resolves to CURRENT_DATE; else the literal constant.
        -- V124: a pass of its own, before the calculations, so a calculation can read a defaulted value.
        IF NOT (v_props ? f.field_key) THEN
            IF f.default_kind = 'today' THEN
                v_props := v_props || jsonb_build_object(f.field_key, to_char(CURRENT_DATE, 'YYYY-MM-DD'));
            ELSIF f.default_kind = 'now' THEN
                v_props := v_props || jsonb_build_object(f.field_key, to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'));
            ELSIF f.default_kind = 'current_user' THEN
                IF v_actor IS NOT NULL THEN
                    v_props := v_props || jsonb_build_object(f.field_key, v_actor);
                END IF;
            ELSIF f.default_value IS NOT NULL THEN
                v_props := v_props || jsonb_build_object(f.field_key, f.default_value);
            END IF;
        END IF;
    END LOOP;

    -- V124: calculated fields, after the defaults and before every check, so the checks (type, constraints,
    -- contingency, requiredIf) see the computed values. Skipped entirely on a layer with no calculation.
    -- V125: the record as it was is passed too (a completion stamp needs it), and the location is read for the
    -- calculations that look at another layer from it.
    IF EXISTS (SELECT 1 FROM platform.layer_fields WHERE layer_id = v_layer AND active AND calc IS NOT NULL) THEN
        -- the record's location, read only when a calculation needs it; a table has no geom column at all
        IF EXISTS (SELECT 1 FROM platform.layer_fields WHERE layer_id = v_layer AND active
                   AND calc ->> 'op' IN ('point_x', 'point_y', 'in_polygon', 'nearest')) THEN
            BEGIN
                EXECUTE 'SELECT ($1).geom' INTO v_geom USING NEW;
            EXCEPTION WHEN others THEN
                v_geom := NULL;
            END;
        END IF;
        v_props := assets.fn_apply_calculations(v_layer, v_props, TG_OP, v_geom, v_old);
    END IF;

    FOR f IN
        SELECT field_key, data_type, required, default_value, default_kind, domain_id, constraints, numeric_subtype
        FROM platform.layer_fields
        WHERE layer_id = v_layer AND active
    LOOP
        v_val := v_props -> f.field_key;

        IF f.required AND (v_val IS NULL OR jsonb_typeof(v_val) = 'null') THEN
            RAISE EXCEPTION 'layer_fields: field "%" is required', f.field_key
                USING ERRCODE = 'check_violation';
        END IF;

        IF v_val IS NOT NULL AND jsonb_typeof(v_val) <> 'null' THEN
            IF f.data_type = 'text' AND jsonb_typeof(v_val) <> 'string' THEN
                RAISE EXCEPTION 'layer_fields: field "%" must be text', f.field_key USING ERRCODE = 'check_violation';
            ELSIF f.data_type = 'number' AND jsonb_typeof(v_val) <> 'number' THEN
                RAISE EXCEPTION 'layer_fields: field "%" must be a number', f.field_key USING ERRCODE = 'check_violation';
            ELSIF f.data_type = 'boolean' AND jsonb_typeof(v_val) <> 'boolean' THEN
                RAISE EXCEPTION 'layer_fields: field "%" must be true or false', f.field_key USING ERRCODE = 'check_violation';
            ELSIF f.data_type = 'date' THEN
                IF jsonb_typeof(v_val) <> 'string' OR (v_val #>> '{}') !~ '^\d{4}-\d{2}-\d{2}$' THEN
                    RAISE EXCEPTION 'layer_fields: field "%" must be a date (YYYY-MM-DD)', f.field_key USING ERRCODE = 'check_violation';
                END IF;
                BEGIN
                    PERFORM (v_val #>> '{}')::date;
                EXCEPTION WHEN others THEN
                    RAISE EXCEPTION 'layer_fields: field "%" must be a valid date (YYYY-MM-DD)', f.field_key
                        USING ERRCODE = 'check_violation';
                END;
            ELSIF f.data_type = 'datetime' THEN
                -- V123: a date and time is stored in ONE spelling, UTC to the second. The app converts
                -- every other spelling before the write; this branch never rewrites a value, it only
                -- refuses one that is not already in that spelling or is not a real instant. Reading the
                -- value back through the cast and comparing it with what was written catches what the
                -- cast alone would quietly roll over (24:00:00, a leap second 23:59:60).
                IF jsonb_typeof(v_val) <> 'string'
                   OR (v_val #>> '{}') !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$' THEN
                    RAISE EXCEPTION 'layer_fields: field "%" must be a date and time (YYYY-MM-DDTHH:MM:SSZ)', f.field_key USING ERRCODE = 'check_violation';
                END IF;
                BEGIN
                    v_ts := (v_val #>> '{}')::timestamptz;
                EXCEPTION WHEN others THEN
                    v_ts := NULL;
                END;
                IF v_ts IS NULL
                   OR to_char(v_ts AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') <> (v_val #>> '{}') THEN
                    RAISE EXCEPTION 'layer_fields: field "%" must be a valid date and time (YYYY-MM-DDTHH:MM:SSZ)', f.field_key
                        USING ERRCODE = 'check_violation';
                END IF;
            ELSIF f.data_type = 'coded' THEN
                IF jsonb_typeof(v_val) <> 'string' THEN
                    RAISE EXCEPTION 'layer_fields: field "%" must be a code (text)', f.field_key USING ERRCODE = 'check_violation';
                ELSIF NOT EXISTS (
                    SELECT 1 FROM platform.domain_values dv
                    WHERE dv.domain_id = f.domain_id AND dv.code = (v_val #>> '{}')
                ) THEN
                    RAISE EXCEPTION 'layer_fields: field "%" has no value "%" in its domain', f.field_key, (v_val #>> '{}')
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;

            -- numeric subtype (Short/Long integer): whole-number + bit-range. SOFT (like constraints): on
            -- INSERT, or on UPDATE only when this key's value is actually CHANGING — a subtype added later
            -- never retro-rejects a legacy row whose unrelated fields are edited. Float/Double = no check.
            IF f.data_type = 'number' AND f.numeric_subtype IN ('short_integer', 'long_integer')
               AND jsonb_typeof(v_val) = 'number'
               AND (TG_OP = 'INSERT' OR (v_old -> f.field_key) IS DISTINCT FROM v_val) THEN
                v_num := (v_val #>> '{}')::numeric;
                IF v_num <> trunc(v_num) THEN
                    RAISE EXCEPTION 'layer_fields: field "%" must be a whole number', f.field_key USING ERRCODE = 'check_violation';
                END IF;
                IF f.numeric_subtype = 'short_integer' AND (v_num < -32768 OR v_num > 32767) THEN
                    RAISE EXCEPTION 'layer_fields: field "%" is out of range for a short integer (-32768..32767)', f.field_key USING ERRCODE = 'check_violation';
                END IF;
                IF f.numeric_subtype = 'long_integer' AND (v_num < -2147483648 OR v_num > 2147483647) THEN
                    RAISE EXCEPTION 'layer_fields: field "%" is out of range for a long integer (-2147483648..2147483647)', f.field_key USING ERRCODE = 'check_violation';
                END IF;
            END IF;

            -- declarative constraints (range/length/pattern). SOFT (fork 7): enforced on INSERT, and on
            -- UPDATE only when this key's value is actually CHANGING — so a new/tightened constraint never
            -- retro-rejects a legacy row whose unrelated fields are edited.
            IF f.constraints IS NOT NULL
               AND (TG_OP = 'INSERT' OR (v_old -> f.field_key) IS DISTINCT FROM v_val) THEN
                IF f.data_type = 'number' THEN
                    IF f.constraints ? 'min' AND (v_val #>> '{}')::numeric < (f.constraints ->> 'min')::numeric THEN
                        RAISE EXCEPTION 'layer_fields: field "%" must be at least %', f.field_key, (f.constraints ->> 'min') USING ERRCODE = 'check_violation';
                    END IF;
                    IF f.constraints ? 'max' AND (v_val #>> '{}')::numeric > (f.constraints ->> 'max')::numeric THEN
                        RAISE EXCEPTION 'layer_fields: field "%" must be at most %', f.field_key, (f.constraints ->> 'max') USING ERRCODE = 'check_violation';
                    END IF;
                ELSIF f.data_type = 'date' THEN
                    IF f.constraints ? 'min' AND (v_val #>> '{}')::date < (f.constraints ->> 'min')::date THEN
                        RAISE EXCEPTION 'layer_fields: field "%" must be on or after %', f.field_key, (f.constraints ->> 'min') USING ERRCODE = 'check_violation';
                    END IF;
                    IF f.constraints ? 'max' AND (v_val #>> '{}')::date > (f.constraints ->> 'max')::date THEN
                        RAISE EXCEPTION 'layer_fields: field "%" must be on or before %', f.field_key, (f.constraints ->> 'max') USING ERRCODE = 'check_violation';
                    END IF;
                ELSIF f.data_type = 'datetime' THEN
                    IF f.constraints ? 'min' AND (v_val #>> '{}')::timestamptz < (f.constraints ->> 'min')::timestamptz THEN
                        RAISE EXCEPTION 'layer_fields: field "%" must be at or after %', f.field_key, (f.constraints ->> 'min') USING ERRCODE = 'check_violation';
                    END IF;
                    IF f.constraints ? 'max' AND (v_val #>> '{}')::timestamptz > (f.constraints ->> 'max')::timestamptz THEN
                        RAISE EXCEPTION 'layer_fields: field "%" must be at or before %', f.field_key, (f.constraints ->> 'max') USING ERRCODE = 'check_violation';
                    END IF;
                ELSIF f.data_type = 'text' THEN
                    v_txt := v_val #>> '{}';
                    IF f.constraints ? 'minLength' AND char_length(v_txt) < (f.constraints ->> 'minLength')::int THEN
                        RAISE EXCEPTION 'layer_fields: field "%" must be at least % characters', f.field_key, (f.constraints ->> 'minLength') USING ERRCODE = 'check_violation';
                    END IF;
                    IF f.constraints ? 'maxLength' AND char_length(v_txt) > (f.constraints ->> 'maxLength')::int THEN
                        RAISE EXCEPTION 'layer_fields: field "%" must be at most % characters', f.field_key, (f.constraints ->> 'maxLength') USING ERRCODE = 'check_violation';
                    END IF;
                    IF f.constraints ? 'pattern' AND v_txt !~ (f.constraints ->> 'pattern') THEN
                        RAISE EXCEPTION 'layer_fields: field "%" does not match the required format', f.field_key USING ERRCODE = 'check_violation';
                    END IF;
                END IF;
            END IF;
        END IF;
    END LOOP;

    -- contingent values (V077): SECOND pass, after every field's default has resolved, so a defaulted
    -- parent constrains too. The check binds only when BOTH sides are set, the mapping HAS an entry for
    -- the parent's value (fork 3: absent parent / unmapped parent value = permissive), and — SOFT, fork
    -- 3½ — the row is an INSERT or EITHER side of the pair is actually changing. Non-string values and a
    -- non-array mapping entry fail OPEN here (permissive): shape errors are the earlier branches' /
    -- author-time validation's job; a feature write must never crash on incoherent config.
    FOR f IN
        SELECT field_key, parent_field_key, contingent_values
        FROM platform.layer_fields
        WHERE layer_id = v_layer AND active AND parent_field_key IS NOT NULL AND contingent_values IS NOT NULL
    LOOP
        v_val := v_props -> f.field_key;
        v_par := v_props -> f.parent_field_key;
        IF v_val IS NOT NULL AND jsonb_typeof(v_val) = 'string'
           AND v_par IS NOT NULL AND jsonb_typeof(v_par) = 'string'
           AND (TG_OP = 'INSERT'
                OR (v_old -> f.field_key) IS DISTINCT FROM v_val
                OR (v_old -> f.parent_field_key) IS DISTINCT FROM v_par) THEN
            v_allowed := f.contingent_values -> (v_par #>> '{}');
            IF v_allowed IS NOT NULL AND jsonb_typeof(v_allowed) = 'array'
               AND NOT (v_allowed ? (v_val #>> '{}')) THEN
                RAISE EXCEPTION 'layer_fields: field "%" value "%" is not allowed when "%" is "%"',
                    f.field_key, (v_val #>> '{}'), f.parent_field_key, (v_par #>> '{}')
                    USING ERRCODE = 'check_violation';
            END IF;
        END IF;
    END LOOP;

    -- requiredIf (V104, decision-talus-field-f2.md §4.3): a field the form config makes conditionally
    -- required must be present when its condition holds. Evaluated AFTER defaults + the other passes so a
    -- defaulted condition field counts. SOFT like constraints/contingency: on INSERT, or on UPDATE only when
    -- the target OR the condition field is actually changing — a legacy row never blocks a notes-only edit.
    -- The closed condition vocabulary (eq / in / isEmpty / notEmpty) is evaluated here and nowhere else in
    -- SQL; an incoherent rule fails OPEN (author-time validation is the form door's job).
    SELECT form_config INTO v_form FROM platform.layers WHERE layer_id = v_layer;
    IF v_form IS NOT NULL AND jsonb_typeof(v_form -> 'fields') = 'object' THEN
        FOR v_key, v_rule IN SELECT key, value FROM jsonb_each(v_form -> 'fields')
        LOOP
            v_cond := v_rule -> 'requiredIf';
            IF v_cond IS NULL OR jsonb_typeof(v_cond) <> 'object' THEN CONTINUE; END IF;
            v_cf := v_cond ->> 'field';
            IF v_cf IS NULL THEN CONTINUE; END IF;
            v_val := v_props -> v_key;
            v_par := v_props -> v_cf;
            v_hold := false;
            IF v_cond ? 'eq' THEN
                v_hold := v_par IS NOT NULL AND jsonb_typeof(v_par) <> 'null' AND (v_par #>> '{}') = (v_cond ->> 'eq');
            ELSIF v_cond ? 'in' AND jsonb_typeof(v_cond -> 'in') = 'array' THEN
                v_hold := v_par IS NOT NULL AND jsonb_typeof(v_par) = 'string' AND (v_cond -> 'in') ? (v_par #>> '{}');
            ELSIF v_cond ? 'isEmpty' THEN
                v_hold := v_par IS NULL OR jsonb_typeof(v_par) = 'null' OR (jsonb_typeof(v_par) = 'string' AND (v_par #>> '{}') = '');
            ELSIF v_cond ? 'notEmpty' THEN
                v_hold := NOT (v_par IS NULL OR jsonb_typeof(v_par) = 'null' OR (jsonb_typeof(v_par) = 'string' AND (v_par #>> '{}') = ''));
            END IF;
            IF v_hold
               AND (v_val IS NULL OR jsonb_typeof(v_val) = 'null' OR (jsonb_typeof(v_val) = 'string' AND (v_val #>> '{}') = ''))
               AND (TG_OP = 'INSERT'
                    OR (v_old -> v_key) IS DISTINCT FROM v_val
                    OR (v_old -> v_cf) IS DISTINCT FROM v_par) THEN
                RAISE EXCEPTION 'layer_fields: field "%" is required when "%" is "%"',
                    v_key, v_cf, COALESCE(v_par #>> '{}', '')
                    USING ERRCODE = 'check_violation';
            END IF;
        END LOOP;
    END IF;

    SELECT array_agg(field_key) INTO v_known
    FROM platform.layer_fields WHERE layer_id = v_layer;

    FOR v_key IN SELECT jsonb_object_keys(v_props)
    LOOP
        IF v_known IS NULL OR NOT (v_key = ANY (v_known)) THEN
            RAISE EXCEPTION 'layer_fields: unknown field "%" for layer %', v_key, v_layer
                USING ERRCODE = 'check_violation';
        END IF;
    END LOOP;

    NEW.props := v_props;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP FUNCTION assets.fn_apply_calculations(text, jsonb, text, geometry);
