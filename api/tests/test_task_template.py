"""The task layer template (app/task_template.py): what it makes passes the same checks the doors make.

The template door writes its fields, form document and stamps directly; these tests prove each part is what the form
door and the calculation door would accept, so a template that drifts fails here rather than on a publisher's click.
"""
from app import calc_config, task_template
from app.form_config import LayerFieldFacts, validate_form_config

LISTS = {"status": {c for c, _ in task_template.STATUS}, "priority": {c for c, _ in task_template.PRIORITY},
         "people": {"alice", "bob"}}


def _facts():
    return {key: LayerFieldFacts(data_type=dtype, domain_codes=LISTS[plist] if plist else None, required=req)
            for key, _label, dtype, plist, req, _d in task_template.FIELDS}


def test_the_form_document_passes_the_form_doors_checks():
    cfg = validate_form_config(task_template.form_document(), _facts())
    assert [b.id for b in cfg.inboxes] == ["mine", "unassigned"]
    assert cfg.fields["reason"].requiredIf.eq == "declined"
    grouped = [k for g in cfg.groups for k in g.fields]
    assert sorted(grouped) == sorted(k for k, *_ in task_template.FIELDS)  # every field placed once


def test_the_stamps_pass_the_calculation_doors_checks():
    fx = {k: calc_config.FieldFacts(data_type=f.data_type, codes=f.domain_codes) for k, f in _facts().items()}
    for key, value in task_template.STAMPS.items():
        out = calc_config.validate_calc({"op": "stamp", "field": "status", "value": value}, "always", key, fx,
                                        geom_type="point")
        assert out["value"] == value


def test_the_defaults_are_codes_of_their_lists():
    for key, _label, _dtype, plist, _req, default in task_template.FIELDS:
        if plist and default is not None:
            assert default in LISTS[plist], key


def test_a_task_layer_is_known_by_its_fields_and_statuses():
    keys = {k for k, *_ in task_template.FIELDS}
    codes = LISTS["status"]
    assert task_template.is_task_layer(keys, codes)
    assert task_template.is_task_layer(keys, codes | {"on_hold"})  # an organization may add a status
    assert not task_template.is_task_layer(keys, codes - {"completed"})  # the stamp's code removed
    assert not task_template.is_task_layer(keys - {"asset_id"}, codes)
    assert not task_template.is_task_layer(keys, None)


def test_no_template_field_takes_a_built_in_columns_name():
    """Every layer has its own Notes, id, dates and so on; a field of the same key is refused by the database (V044)."""
    keys = {k for k, *_ in task_template.FIELDS}
    assert not keys & task_template.RESERVED
    assert all(k.replace("_", "").isalnum() and k[0].isalpha() and k == k.lower() for k in keys)
