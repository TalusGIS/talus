"""V127 restates two long trigger functions whole: they must differ from the versions they replace only where intended.

PostgreSQL replaces a function whole, so V127 carries `assets.fn_apply_calculations` (last in V126) and
`assets.fn_validate_layer_props` (last in V125) in full, though only a few lines change. A slip in the copy would break
every calculated save, or every save, without a test noticing until then. This reads the three files and checks that
putting the intended changes into the old bodies gives exactly the new ones.
"""
import re
from pathlib import Path

_MIGRATIONS = Path(__file__).resolve().parents[2] / "db" / "migrations"


def _body(file: str, start: str) -> str:
    text = (_MIGRATIONS / file).read_text(encoding="utf-8")
    assert text.count(start) == 1, f"{file} defines {start!r} once"
    i = text.index(start)
    end = "$$ LANGUAGE plpgsql;"
    return text[i:text.index(end, i) + len(end)]


_ADD_DAYS_BEFORE = """        WHEN 'add_days' THEN
            v_d := assets.calc_day(v_props -> (f.calc ->> 'field'));
            IF v_d IS NOT NULL THEN
                v_res := to_jsonb(to_char(v_d + (f.calc ->> 'days')::int, 'YYYY-MM-DD'));
            END IF;
"""
_ADD_DAYS_AFTER = """        WHEN 'add_days' THEN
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
"""
_REQUIRED_IF_BEFORE = """            v_cf := v_cond ->> 'field';
            IF v_cf IS NULL THEN CONTINUE; END IF;
"""
_REQUIRED_IF_AFTER = """            v_cf := v_cond ->> 'field';
            IF v_cf IS NULL THEN CONTINUE; END IF;
            -- V127: a rule on a field the layer no longer has (retired or deleted), or conditioned on one, is not
            -- applied: nobody can see or fill that field, and the form editor and the form door ignore it already.
            IF NOT EXISTS (SELECT 1 FROM platform.layer_fields WHERE layer_id = v_layer AND active AND field_key = v_key)
               OR NOT EXISTS (SELECT 1 FROM platform.layer_fields WHERE layer_id = v_layer AND active AND field_key = v_cf) THEN
                CONTINUE;
            END IF;
"""


def test_the_calculations_differ_from_v126_only_in_add_days():
    start = "CREATE OR REPLACE FUNCTION assets.fn_apply_calculations("
    old = _body("V126__lookup_key_spelling.sql", start)
    new = _body("V127__calc_edges.sql", start)
    assert old.count(_ADD_DAYS_BEFORE) == 1
    assert new == old.replace(_ADD_DAYS_BEFORE, _ADD_DAYS_AFTER)


def test_the_validation_differs_from_v125_only_in_the_required_when_loop():
    start = "CREATE OR REPLACE FUNCTION assets.fn_validate_layer_props()"
    old = _body("V125__cross_layer_calculations.sql", start)
    new = _body("V127__calc_edges.sql", start)
    assert old.count(_REQUIRED_IF_BEFORE) == 1
    assert new == old.replace(_REQUIRED_IF_BEFORE, _REQUIRED_IF_AFTER)


def test_v127_builds_no_index_itself():
    """V127 changes what the index function makes and leaves the indexes of lookups already set up alone: V128 runs
    straight after it, drops every earlier index and builds its own. A hash index built here first, to be dropped
    there, took nearly four minutes where 540,000 records held the same blank key (5.7 s at 270,000), with the
    server stopped for the upgrade."""
    text = (_MIGRATIONS / "V127__calc_edges.sql").read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))
    # the index function is named twice and no more: where it is defined and where its use is revoked. A third
    # mention would be a call, however it is written (PERFORM in a DO block, a plain SELECT, another dollar tag).
    assert len(re.findall(r"ensure_props_key_index\s*\(", code)) == 2
    # the one CREATE INDEX is the function's own, run only when a lookup is set up
    assert code.count("CREATE INDEX") == 1
    assert code.index("CREATE INDEX") < code.index("$$ LANGUAGE plpgsql;")
    # and V128 is where each lookup already set up gets its index
    v128 = (_MIGRATIONS / "V128__lookup_index_used.sql").read_text(encoding="utf-8")
    assert "PERFORM platform.ensure_props_key_index(r.layer, r.layer_key);" in v128


def test_only_v128_restates_either_function_after_this():
    """V128 restates the calculations; test_v128_function_bodies.py compares it with this file's V127 and watches for
    anything later. If another migration restates one, a comparison is missing: say so."""
    later = sorted(p.name for p in _MIGRATIONS.glob("V*.sql")
                   if int(p.name[1:p.name.index("__")]) > 127
                   and ("fn_apply_calculations(" in p.read_text(encoding="utf-8")
                        or "fn_validate_layer_props()" in p.read_text(encoding="utf-8")))
    assert [n for n in later if not n.startswith("V128__")] == [], f"no comparison for: {later}"
