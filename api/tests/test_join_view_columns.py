"""What a join view may take from the table it joins, and what it may call it.

- The joined table's `created_by` and `updated_by` cannot be shown by a view (they may still match or
  order it). Every door that serves a layer to a signed-out visitor withholds those two columns by their
  exact names; copied into a view as `<alias>_created_by` they passed those checks, and the editor's id
  went to anyone a public view reached. A view made before this change keeps what it shows.
- A joined column's name may not be one of the names a layer's own columns take (`created` + `by` makes
  `created_by`): the doors treat such a name as that column, so a visitor's copy was withheld for the
  wrong reason and a signed-in read tried to look it up as a person.

Pure: `_compile_join` validates and compiles without a database.
"""
import pytest

from app.layer_views import _compile_join

SOURCE_COLS = {"id": "uuid", "geom": "geometry", "objectid": "integer", "notes": "text", "asset_tag": "text"}
TABLE_COLS = {"id": "uuid", "objectid": "integer", "notes": "text", "created_at": "timestamptz",
              "created_by": "uuid", "updated_at": "timestamptz", "updated_by": "uuid",
              "asset_tag": "text", "props": "jsonb"}
TABLE_FIELDS = {"result": ("text", None, "Result"), "by": ("text", None, "By")}


def compile_(columns, alias="insp", sort_key="updated_at"):
    return _compile_join(
        table_id="tal_table",
        spec={"layer_key": "asset_tag", "table_key": "asset_tag", "alias": alias,
              "columns": columns, "sort_key": sort_key, "sort_dir": "desc"},
        source_cols=SOURCE_COLS, source_fields={}, table_cols=TABLE_COLS, table_fields=TABLE_FIELDS,
    )


def test_an_ordinary_join_still_compiles():
    _clause, names = compile_(["result", "notes", "created_at"])
    assert names == ["insp_result", "insp_notes", "insp_created_at"]


@pytest.mark.parametrize("column", ["created_by", "updated_by"])
def test_the_joined_tables_editor_columns_cannot_be_taken(column):
    with pytest.raises(ValueError, match="cannot be shown in a view"):
        compile_(["result", column])


def test_the_editor_columns_still_match_and_order_a_join():
    """A view made before this change may match or order its join on them; it keeps working."""
    _clause, names = compile_(["result"], sort_key="updated_by")
    assert names == ["insp_result"]
    spec_by_editor = _compile_join(
        table_id="tal_table",
        spec={"layer_key": "notes", "table_key": "created_by", "alias": "insp",
              "columns": ["result"], "sort_key": "updated_at", "sort_dir": "desc"},
        source_cols=SOURCE_COLS, source_fields={}, table_cols=TABLE_COLS, table_fields=TABLE_FIELDS,
    )
    assert spec_by_editor[1] == ["insp_result"]


def test_a_joined_name_may_not_be_a_layers_own_column_name():
    with pytest.raises(ValueError, match="reserved"):
        compile_(["by"], alias="created")
