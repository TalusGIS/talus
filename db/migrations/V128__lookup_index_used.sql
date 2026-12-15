-- V128 — the index a lookup reads its source by: one the lookup actually uses.
-- Tier-2, backup-gated. Nothing in a row is changed; one kind of index is made again.
--
-- The lookup asks for "the first record in objectid order whose key equals this one". The planner knows nothing
-- about an expression index until its table is analysed, guesses that one row in 200 matches, and so preferred
-- walking the source in objectid order to using the index: the whole source on a miss (401 ms a lookup on 330,645
-- rows, measured with V127's hash index in place). Automatic analysis does not help: it runs after an import,
-- before the lookup exists, and a source that seldom changes is not analysed again.
--
--   1. The index is a B-tree on (md5 of the key, objectid), and the lookup asks by the md5 first. The index then
--      hands over the first match in objectid order as the first entry it reads, which the planner prices below
--      the walk at any table size when it knows nothing of the index, and when it knows the keys are mostly
--      distinct. (Told by statistics that the key asked for is held by a good share of the rows, it may walk
--      again; a match is then near the start of the walk unless those rows all sit late in objectid order.)
--   2. An md5 is 32 characters whatever the key's length, so a long key is indexed as V127 intended (a B-tree entry
--      holds at most about 2,700 bytes of the key itself).
--   3. Blank keys cost nothing special. An import stores an empty cell as "", and V127's hash index put every such
--      row in one bucket, each one added walking the chain (11.8 s to build over 300,815 blanks, measured).
--   4. Every lookup index of an earlier kind is dropped, also one that no lookup names any more: a lookup removed
--      or pointed at another field left its index behind. V127 builds no index, so this is also where every lookup
--      already set up gets the one it reads by.
--
--   platform.ensure_props_key_index restated whole (index kind and name); assets.fn_apply_calculations restated
--   WHOLE from V127 (the house rule for trigger bodies), changed only where marked "V128".
--   api/tests/test_v128_function_bodies.py holds it to that. assets.fn_validate_layer_props is not touched.

CREATE OR REPLACE FUNCTION platform.ensure_props_key_index(p_layer text, p_key text) RETURNS void AS $$
BEGIN
    IF p_layer !~ '^tal_[0-9a-f]{8}$' OR p_key !~ '^[a-z][a-z0-9_]{0,62}$' THEN
        RAISE EXCEPTION 'ensure_props_key_index: not a layer and field key' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    -- V128: (md5 of the key, objectid). The lookup in assets.fn_apply_calculations asks in the same words.
    EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON assets.%I ((md5(assets.calc_key(props -> %L))), objectid)',
                   p_layer || '_m_' || substr(md5(p_key), 1, 8), p_layer, p_key);
    -- the indexes V127, V126 and V125 made for the same key, which no lookup reads any more
    EXECUTE format('DROP INDEX IF EXISTS assets.%I', p_layer || '_h_' || substr(md5(p_key), 1, 8));
    EXECUTE format('DROP INDEX IF EXISTS assets.%I', p_layer || '_q_' || substr(md5(p_key), 1, 8));
    EXECUTE format('DROP INDEX IF EXISTS assets.%I', p_layer || '_k_' || substr(md5(p_key), 1, 8));
END;
$$ LANGUAGE plpgsql;
REVOKE EXECUTE ON FUNCTION platform.ensure_props_key_index(text, text) FROM PUBLIC, talus_app;

DO $$
DECLARE
    r record;
BEGIN
    -- every lookup index of an earlier kind, also one left behind by a lookup since removed. Only
    -- ensure_props_key_index has ever made an index with such a name.
    FOR r IN
        SELECT indexname
        FROM pg_indexes
        WHERE schemaname = 'assets'
          AND indexname ~ '^tal_[0-9a-f]{8}_[hqk]_[0-9a-f]{8}$'
          AND tablename = substr(indexname, 1, 12)
    LOOP
        EXECUTE format('DROP INDEX assets.%I', r.indexname);
    END LOOP;
    -- then one for each lookup that is set up now
    FOR r IN
        SELECT DISTINCT calc ->> 'layer' AS layer, calc ->> 'layerKey' AS layer_key
        FROM platform.layer_fields
        WHERE calc ->> 'op' = 'lookup'
    LOOP
        IF assets.calc_source(r.layer) IS NOT NULL AND r.layer_key ~ '^[a-z][a-z0-9_]{0,62}$' THEN
            PERFORM platform.ensure_props_key_index(r.layer, r.layer_key);
        END IF;
    END LOOP;
END;
$$;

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
                -- V127: a day outside 0001-01-01 .. 9999-12-31 has no YYYY-MM-DD spelling (to_char writes 10000-01-01,
                -- or a year before 1 without its era), so the result is empty rather than a value the date check
                -- refuses or a wrong day.
                v_e := v_d + (f.calc ->> 'days')::int;
                IF v_e BETWEEN date '0001-01-01' AND date '9999-12-31' THEN
                    v_res := to_jsonb(to_char(v_e, 'YYYY-MM-DD'));
                END IF;
            END IF;
        -- V126: a lookup compares the two keys by assets.calc_key, which spells a number one way (62 and 62.0 match).
        -- V125: values read from another layer or table, as of this save. The other layer is named by its id,
        -- which assets.calc_source checks before it is quoted as an identifier; field keys are literals. Anything
        -- unexpected (the other layer gone, a bad shape) gives an empty value rather than blocking the save.
        WHEN 'lookup' THEN
            v_t := assets.calc_key(v_props -> (f.calc ->> 'key'));
            v_src := assets.calc_source(f.calc ->> 'layer');
            IF v_t IS NOT NULL AND v_t <> '' AND v_src IS NOT NULL THEN
                BEGIN
                    -- V128: asked by the md5 of the key, which is what the index holds (with objectid after it,
                    -- so the first match in objectid order is the first entry read); then by the key itself, for
                    -- two keys that share an md5.
                    EXECUTE format('SELECT props -> %L FROM assets.%I WHERE md5(assets.calc_key(props -> %L)) = md5($1) '
                                   'AND assets.calc_key(props -> %L) = $1 ORDER BY objectid LIMIT 1',
                                   f.calc ->> 'take', v_src, f.calc ->> 'layerKey', f.calc ->> 'layerKey')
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
