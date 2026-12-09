"""The OGC API Features door serves each owner-defined field as its own property (ogc._unpack_fields).

A desktop GIS reading this door sees each top-level property as a column. Fields kept inside one `props`
object reached it as a single JSON column, so none of them could be styled, labelled, filtered or used
as a time field. These cases pin the shape, and that nothing the shared reader left out comes back.
"""
import copy

from app.routers.ogc import _unpack_fields
from app.routers.layer_fields import _RESERVED_KEYS


def _feature(props, **system):
    properties = {"notes": None, "row_version": 3, "created_at": "2026-12-04T14:52:25Z",
                  "updated_at": "2026-12-04T14:52:25Z", **system}
    if props is not _NO_PROPS:
        properties["props"] = props
    return {"type": "Feature", "id": "f1", "geometry": None, "properties": properties}


_NO_PROPS = object()


def test_each_active_field_is_its_own_property_in_field_order():
    f = _feature({"status": "Open", "seen_at": "2026-12-05T13:00:00Z", "count": 4})
    out = _unpack_fields([f], ["seen_at", "status", "count"])[0]["properties"]
    assert "props" not in out
    assert out["seen_at"] == "2026-12-05T13:00:00Z" and out["status"] == "Open" and out["count"] == 4
    assert list(out)[-3:] == ["seen_at", "status", "count"]
    assert out["row_version"] == 3 and out["created_at"] == "2026-12-04T14:52:25Z"  # system properties kept


def test_a_missing_value_is_null():
    out = _unpack_fields([_feature({"status": "Open"})], ["status", "seen_at"])[0]["properties"]
    assert out["seen_at"] is None and "seen_at" in out


def test_a_null_props_gives_every_field_as_null():
    out = _unpack_fields([_feature(None)], ["status", "seen_at"])[0]["properties"]
    assert out == {**out, "status": None, "seen_at": None} and "props" not in out


def test_a_deactivated_field_is_not_served():
    # 'old' is still in the stored props, but is not one of the layer's active fields.
    out = _unpack_fields([_feature({"status": "Open", "old": "secret-ish"})], ["status"])[0]["properties"]
    assert "old" not in out and "secret-ish" not in repr(out)


def test_a_layer_with_no_fields_drops_props_and_adds_nothing():
    out = _unpack_fields([_feature({"stray": 1})], [])[0]["properties"]
    assert "props" not in out and "stray" not in out


def test_a_view_layer_passes_through_unchanged():
    f = _feature(_NO_PROPS, status="Open")  # a view's fields are already columns
    before = copy.deepcopy(f)
    assert _unpack_fields([f], []) == [before]


def test_the_anonymous_scrub_is_not_undone():
    # The reader leaves who-edited columns out for an anonymous caller. A field key can never be one of
    # those names (the database refuses them), so unpacking cannot bring one back.
    for name in ("created_by", "updated_by", "ai_provenance", "created_by_name", "updated_by_name"):
        assert name.removesuffix("_name") in _RESERVED_KEYS
    out = _unpack_fields([_feature({"status": "Open", "created_by": "someone"})], ["status"])[0]["properties"]
    assert "created_by" not in out and "someone" not in repr(out)


def test_feature_id_and_geometry_untouched():
    f = _feature({"status": "Open"})
    f["geometry"] = {"type": "Point", "coordinates": [-82.4, 27.1]}
    out = _unpack_fields([f], ["status"])[0]
    assert out["id"] == "f1" and out["geometry"] == {"type": "Point", "coordinates": [-82.4, 27.1]}


def test_a_field_never_replaces_a_name_the_reader_works_out():
    # Signed in: the reader adds the editors' names. A field spelled the same is not served.
    signed_in = _feature({"created_by_name": "Someone Else", "status": "Open"},
                         created_by="u1", created_by_name="Real Editor")
    out = _unpack_fields([signed_in], ["created_by_name", "status"])[0]["properties"]
    assert out["created_by_name"] == "Real Editor" and out["status"] == "Open"
    # Anonymous: the reader adds no names, and a field may not pose as one.
    anon = _feature({"updated_by_name": "Someone Else", "status": "Open"})
    out = _unpack_fields([anon], ["updated_by_name", "status"])[0]["properties"]
    assert "updated_by_name" not in out and "Someone Else" not in repr(out)


def test_a_field_never_replaces_any_property_the_reader_set():
    out = _unpack_fields([_feature({"row_version": 999})], ["row_version"])[0]["properties"]
    assert out["row_version"] == 3
