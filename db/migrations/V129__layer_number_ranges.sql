-- V129 — a layer may be coloured by number range.
--
-- The style of a layer (platform.layers.renderer) has had two types since V022: one colour, and a
-- colour per value of a field. This lets a third word through the same check: `classBreaks`, a colour
-- per range of a numeric field. The shape inside is the api's job, as it is for the other two; the
-- check only stops a type nobody draws from being stored.
--
-- No row is changed. Every style already stored satisfies the wider check.

ALTER TABLE platform.layers DROP CONSTRAINT layers_renderer_type_chk;

ALTER TABLE platform.layers
    ADD CONSTRAINT layers_renderer_type_chk
    CHECK (
        renderer IS NULL
        OR (renderer->>'type') IN ('simple', 'uniqueValue', 'classBreaks')
    );
