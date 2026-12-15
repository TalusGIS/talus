"""V128 restates one long trigger function whole: it must differ from V127's only where intended.

PostgreSQL replaces a function whole, so V128 carries `assets.fn_apply_calculations` (last in V127) in full, though
only the lookup's read changes. A slip in the copy would break every calculated save without a test noticing until
then. This reads the two files and checks that putting the intended change into the old body gives exactly the new
one. `assets.fn_validate_layer_props` is not restated: V127's stands.
"""
from pathlib import Path

_MIGRATIONS = Path(__file__).resolve().parents[2] / "db" / "migrations"


def _body(file: str, start: str) -> str:
    text = (_MIGRATIONS / file).read_text(encoding="utf-8")
    assert text.count(start) == 1, f"{file} defines {start!r} once"
    i = text.index(start)
    end = "$$ LANGUAGE plpgsql;"
    return text[i:text.index(end, i) + len(end)]


_LOOKUP_BEFORE = """                    EXECUTE format('SELECT props -> %L FROM assets.%I WHERE assets.calc_key(props -> %L) = $1 '
                                   'ORDER BY objectid LIMIT 1',
                                   f.calc ->> 'take', v_src, f.calc ->> 'layerKey')
                        INTO v_cur USING v_t;
"""
_LOOKUP_AFTER = """                    -- V128: asked by the md5 of the key, which is what the index holds (with objectid after it,
                    -- so the first match in objectid order is the first entry read); then by the key itself, for
                    -- two keys that share an md5.
                    EXECUTE format('SELECT props -> %L FROM assets.%I WHERE md5(assets.calc_key(props -> %L)) = md5($1) '
                                   'AND assets.calc_key(props -> %L) = $1 ORDER BY objectid LIMIT 1',
                                   f.calc ->> 'take', v_src, f.calc ->> 'layerKey', f.calc ->> 'layerKey')
                        INTO v_cur USING v_t;
"""


def test_the_calculations_differ_from_v127_only_in_the_lookups_read():
    start = "CREATE OR REPLACE FUNCTION assets.fn_apply_calculations("
    old = _body("V127__calc_edges.sql", start)
    new = _body("V128__lookup_index_used.sql", start)
    assert old.count(_LOOKUP_BEFORE) == 1
    assert new == old.replace(_LOOKUP_BEFORE, _LOOKUP_AFTER)


def test_v128_does_not_restate_the_validation():
    text = (_MIGRATIONS / "V128__lookup_index_used.sql").read_text(encoding="utf-8")
    assert "FUNCTION assets.fn_validate_layer_props()" not in text


def test_the_index_and_the_lookup_ask_in_the_same_words():
    """The index is only used if its expression is the one the lookup asks by."""
    text = (_MIGRATIONS / "V128__lookup_index_used.sql").read_text(encoding="utf-8")
    assert "((md5(assets.calc_key(props -> %L))), objectid)" in text
    assert "WHERE md5(assets.calc_key(props -> %L)) = md5($1)" in text


def test_no_later_migration_replaces_either_function_again():
    """If a later migration restates one, this file's comparison is with the wrong version: say so."""
    later = sorted(p.name for p in _MIGRATIONS.glob("V*.sql")
                   if int(p.name[1:p.name.index("__")]) > 128
                   and ("fn_apply_calculations(" in p.read_text(encoding="utf-8")
                        or "fn_validate_layer_props()" in p.read_text(encoding="utf-8")))
    assert later == [], f"compare those with V128 (the calculations) or V127 (the validation) instead: {later}"
