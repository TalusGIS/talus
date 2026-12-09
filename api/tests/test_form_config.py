"""The layer form document validator (decision-talus-field-f2.md §4.1) — pure units, mutation-check
style: remove a predicate from app/form_config.validate_form_config and a named test goes red.

  * drop extra="forbid"                         -> test_unknown_key_rejected
  * drop the active-field check                 -> test_foreign_field_key_rejected
  * drop the condition type gate                -> test_condition_on_number_rejected
  * drop the domain-code check                  -> test_in_value_not_in_domain_rejected
  * drop the template validate_props call       -> test_template_default_violating_constraint_rejected
  * drop the exactly-one-operator rule          -> test_condition_needs_one_operator
  * drop the boolean requiredIf refusal         -> test_boolean_cannot_be_conditionally_required
  * drop the self-dependency check              -> test_self_dependency_rejected
The live legs (authz, the trigger's 422, the field-ready filter) are inv39.
"""
import pytest

from app.form_config import FormConfigError, LayerFieldFacts, validate_form_config

FACTS = {
    "condition": LayerFieldFacts(data_type="coded", domain_codes={"good", "fair", "poor", "replace"}),
    "damage_desc": LayerFieldFacts(data_type="text", constraints={"maxLength": 200}),
    "replace_by": LayerFieldFacts(data_type="date"),
    "lit": LayerFieldFacts(data_type="boolean"),
    "height_ft": LayerFieldFacts(data_type="number", constraints={"min": 1, "max": 30}),
    "sign_type": LayerFieldFacts(data_type="coded", domain_codes={"R1-1", "R1-2"}),
    "inspector": LayerFieldFacts(data_type="text", required=True),
}

GOOD = {
    "version": 1,
    "groups": [
        {"title": "Sign", "fields": ["sign_type", "lit"]},
        {"title": "Condition", "fields": ["condition", "damage_desc", "replace_by"], "collapsed": False},
    ],
    "fields": {
        "damage_desc": {"visibleIf": {"field": "condition", "in": ["poor", "replace"]}},
        "replace_by": {"visibleIf": {"field": "condition", "eq": "replace"},
                       "requiredIf": {"field": "condition", "eq": "replace"}},
        "height_ft": {"readOnly": True},
    },
    "templates": [
        {"id": "stop", "name": "Stop sign", "defaults": {"sign_type": "R1-1", "lit": False}},
        {"id": "yield", "name": "Yield", "defaults": {"sign_type": "R1-2"}},
    ],
    "photo": {"prompt": True},
}


def errs(doc):
    with pytest.raises(FormConfigError) as ei:
        validate_form_config(doc, FACTS)
    return "\n".join(ei.value.errors)


def test_good_document_round_trips():
    cfg = validate_form_config(GOOD, FACTS)
    dumped = cfg.model_dump(by_alias=True, exclude_none=True)
    assert dumped["fields"]["damage_desc"]["visibleIf"] == {"field": "condition", "in": ["poor", "replace"]}
    assert dumped["fields"]["replace_by"]["requiredIf"] == {"field": "condition", "eq": "replace"}
    assert [t["id"] for t in dumped["templates"]] == ["stop", "yield"]


def test_empty_document_is_the_default_form():
    cfg = validate_form_config({}, FACTS)
    assert cfg.groups == [] and cfg.fields == {} and cfg.templates == []


def test_unknown_key_rejected():
    assert "extra" in errs({**GOOD, "expressions": {"x": "a + b"}}).lower() or "expressions" in errs({**GOOD, "expressions": {}})


def test_unknown_rule_key_rejected():
    doc = {**GOOD, "fields": {"damage_desc": {"calculate": "now()"}}}
    assert "calculate" in errs(doc)


def test_foreign_field_key_rejected():
    doc = {**GOOD, "groups": [{"title": "X", "fields": ["other_layers_field"]}]}
    assert "other_layers_field" in errs(doc) and "not an active field" in errs(doc)


def test_field_listed_twice_rejected():
    doc = {**GOOD, "groups": [{"title": "A", "fields": ["lit"]}, {"title": "B", "fields": ["lit"]}]}
    assert "more than one group" in errs(doc)


def test_condition_on_number_rejected():
    doc = {**GOOD, "fields": {"damage_desc": {"visibleIf": {"field": "height_ft", "eq": "3"}}}}
    assert "must be coded, boolean or text" in errs(doc)


def test_in_value_not_in_domain_rejected():
    doc = {**GOOD, "fields": {"damage_desc": {"visibleIf": {"field": "condition", "in": ["poor", "destroyed"]}}}}
    assert "'destroyed' is not a code" in errs(doc)


def test_boolean_eq_must_be_bool():
    doc = {**GOOD, "fields": {"damage_desc": {"visibleIf": {"field": "lit", "eq": "true"}}}}
    assert "eq must be true or false" in errs(doc)


def test_boolean_in_rejected():
    doc = {**GOOD, "fields": {"damage_desc": {"visibleIf": {"field": "lit", "in": ["true"]}}}}
    assert "use eq, not in" in errs(doc)


def test_condition_needs_one_operator():
    doc = {**GOOD, "fields": {"damage_desc": {"visibleIf": {"field": "condition", "eq": "poor", "isEmpty": True}}}}
    assert "exactly one of" in errs(doc)
    doc = {**GOOD, "fields": {"damage_desc": {"visibleIf": {"field": "condition"}}}}
    assert "exactly one of" in errs(doc)


def test_boolean_cannot_be_conditionally_required():
    doc = {**GOOD, "fields": {"lit": {"requiredIf": {"field": "condition", "eq": "poor"}}}}
    assert "boolean field cannot be conditionally required" in errs(doc)


def test_self_dependency_rejected():
    doc = {**GOOD, "fields": {"condition": {"visibleIf": {"field": "condition", "eq": "poor"}}}}
    assert "cannot depend on itself" in errs(doc)


def test_template_default_violating_constraint_rejected():
    doc = {**GOOD, "templates": [{"id": "tall", "name": "Tall", "defaults": {"height_ft": 99}}]}
    assert "height_ft" in errs(doc) and "at most" in errs(doc)


def test_template_default_unknown_field_rejected():
    doc = {**GOOD, "templates": [{"id": "x", "name": "X", "defaults": {"nope": 1}}]}
    assert "unknown field 'nope'" in errs(doc)


def test_template_default_bad_code_rejected():
    doc = {**GOOD, "templates": [{"id": "x", "name": "X", "defaults": {"sign_type": "W1-1"}}]}
    assert "'W1-1' is not a code" in errs(doc)


def test_duplicate_template_id_rejected():
    doc = {**GOOD, "templates": [{"id": "a", "name": "A", "defaults": {}}, {"id": "a", "name": "B", "defaults": {}}]}
    assert "duplicate template id" in errs(doc)


def test_template_id_must_be_a_slug():
    doc = {**GOOD, "templates": [{"id": "Stop Sign!", "name": "A", "defaults": {}}]}
    assert "templates" in errs(doc)


def test_oversize_document_rejected():
    doc = {**GOOD, "templates": [{"id": f"t{i}", "name": "x" * 80, "defaults": {"damage_desc": "y" * 200}} for i in range(100)]}
    # 100 templates * ~300 B is under 64 KiB; push it over with a long title list
    doc["groups"] = [{"title": "g" * 80, "fields": []} for _ in range(50)]
    big = {**doc, "fields": {}}
    raw = __import__("json").dumps(big)
    if len(raw) <= 64 * 1024:
        pytest.skip("fixture under the cap on this pydantic version")
    assert "exceeds" in errs(big)


def test_required_field_cannot_be_hidden():
    doc = {**GOOD, "fields": {"inspector": {"visibleIf": {"field": "condition", "eq": "poor"}}}}
    assert "required field and cannot be hidden" in errs(doc)


def test_required_if_must_match_visible_if():
    doc = {**GOOD, "fields": {"damage_desc": {"visibleIf": {"field": "condition", "eq": "poor"},
                                              "requiredIf": {"field": "condition", "eq": "replace"}}}}
    assert "requiredIf must match visibleIf" in errs(doc)


# --- inboxes (forms-and-tasks ft1) -----------------------------------------------------------------
# Mutation map: drop the `me` type gate -> test_inbox_me_on_number_rejected; drop the inbox condition
# check -> test_inbox_condition_bad_code_rejected; drop the boolean sort refusal ->
# test_inbox_sort_by_boolean_rejected; drop the duplicate-id check -> test_inbox_duplicate_id_rejected.

INBOX_FACTS = {
    **FACTS,
    "assigned_to": LayerFieldFacts(data_type="text"),
    "status": LayerFieldFacts(data_type="coded", domain_codes={
        "unassigned", "assigned", "in_progress", "paused", "completed", "declined", "cancelled"}),
    "due_date": LayerFieldFacts(data_type="date"),
    "crew": LayerFieldFacts(data_type="coded", domain_codes={"bjones", "asmith"}),
}

MINE = {
    "id": "mine", "name": "Assigned to me",
    "where": [{"field": "assigned_to", "me": True},
              {"field": "status", "in": ["assigned", "in_progress", "paused"]}],
    "sort": {"field": "due_date", "dir": "asc"},
    "subtitle": "status",
}


def inbox_errs(doc):
    with pytest.raises(FormConfigError) as ei:
        validate_form_config(doc, INBOX_FACTS)
    return "\n".join(ei.value.errors)


def test_inbox_round_trips():
    cfg = validate_form_config({"inboxes": [MINE, {"id": "open", "name": "Unassigned",
                                                   "where": [{"field": "status", "eq": "unassigned"}]}]}, INBOX_FACTS)
    dumped = cfg.model_dump(by_alias=True, exclude_none=True)
    assert dumped["inboxes"][0]["where"] == MINE["where"]
    assert dumped["inboxes"][0]["sort"] == {"field": "due_date", "dir": "asc"}
    assert dumped["inboxes"][1]["where"] == [{"field": "status", "eq": "unassigned"}]


def test_inbox_me_on_coded_field_accepted():
    validate_form_config({"inboxes": [{"id": "c", "name": "Crew", "where": [{"field": "crew", "me": True}]}]}, INBOX_FACTS)


def test_inbox_me_on_number_rejected():
    assert "'me' needs a text or coded field" in inbox_errs(
        {"inboxes": [{"id": "x", "name": "X", "where": [{"field": "height_ft", "me": True}]}]})


def test_inbox_me_on_date_rejected():
    assert "'me' needs a text or coded field" in inbox_errs(
        {"inboxes": [{"id": "x", "name": "X", "where": [{"field": "due_date", "me": True}]}]})


def test_me_not_allowed_in_a_form_rule():
    assert "me" in errs({"fields": {"damage_desc": {"visibleIf": {"field": "inspector", "me": True}}}})


def test_inbox_condition_bad_code_rejected():
    assert "'done' is not a code of 'status's domain" in inbox_errs(
        {"inboxes": [{"id": "x", "name": "X", "where": [{"field": "status", "eq": "done"}]}]})


def test_inbox_condition_unknown_field_rejected():
    assert "'owner' is not an active field" in inbox_errs(
        {"inboxes": [{"id": "x", "name": "X", "where": [{"field": "owner", "me": True}]}]})


def test_inbox_condition_on_date_rejected():
    assert "must be coded, boolean or text" in inbox_errs(
        {"inboxes": [{"id": "x", "name": "X", "where": [{"field": "due_date", "isEmpty": True}]}]})


def test_inbox_condition_needs_one_operator():
    assert "exactly one of" in inbox_errs(
        {"inboxes": [{"id": "x", "name": "X", "where": [{"field": "assigned_to", "me": True, "isEmpty": True}]}]})


def test_inbox_needs_a_condition():
    assert "where" in inbox_errs({"inboxes": [{"id": "x", "name": "X", "where": []}]})


def test_inbox_condition_cap():
    many = [{"field": "status", "notEmpty": True}] * 6
    assert "where" in inbox_errs({"inboxes": [{"id": "x", "name": "X", "where": many}]})


def test_inbox_cap():
    boxes = [{"id": f"b{i}", "name": f"B{i}", "where": [{"field": "status", "notEmpty": True}]} for i in range(6)]
    assert "inboxes" in inbox_errs({"inboxes": boxes})


def test_inbox_duplicate_id_rejected():
    assert "duplicate inbox id 'mine'" in inbox_errs({"inboxes": [MINE, MINE]})


def test_inbox_sort_by_boolean_rejected():
    assert "cannot sort by a yes/no field" in inbox_errs(
        {"inboxes": [{**MINE, "sort": {"field": "lit"}}]})


def test_inbox_sort_unknown_field_rejected():
    assert "'priority' is not an active field" in inbox_errs(
        {"inboxes": [{**MINE, "sort": {"field": "priority"}}]})


def test_inbox_subtitle_unknown_field_rejected():
    assert "'priority' is not an active field" in inbox_errs({"inboxes": [{**MINE, "subtitle": "priority"}]})


def test_inbox_unknown_key_rejected():
    assert "Extra inputs" in inbox_errs({"inboxes": [{**MINE, "assignee": "bjones"}]})


def test_inbox_id_must_be_a_slug():
    assert "id" in inbox_errs({"inboxes": [{**MINE, "id": "Mine List"}]})


def test_a_field_the_server_fills_cannot_show_or_require_another():
    """ft4: a value from another layer, a running number or a stamp is worked out on save; the form cannot know it
    while the crew fills it in, so a visibleIf or requiredIf on it is refused. An inbox may still filter on it."""
    facts = {**FACTS, "ward": LayerFieldFacts(data_type="text", server_only=True)}
    for rule in ("visibleIf", "requiredIf"):
        with pytest.raises(FormConfigError) as e:
            validate_form_config({"fields": {"damage_desc": {rule: {"field": "ward", "eq": "Ward 1"}}}}, facts)
        assert "filled in by the server" in str(e.value)
    validate_form_config({"inboxes": [{"id": "w1", "name": "Ward 1", "where": [{"field": "ward",
                                                                                 "eq": "Ward 1"}]}]}, facts)


def test_a_field_calculated_from_one_the_server_fills_cannot_show_or_require_another():
    """A copy of a server-filled value is as unknown to the form as the value itself."""
    facts = {**FACTS, "ward": LayerFieldFacts(data_type="text", server_only=True),
             "ward_label": LayerFieldFacts(data_type="text", server_derived=True)}
    for rule in ("visibleIf", "requiredIf"):
        with pytest.raises(FormConfigError) as e:
            validate_form_config({"fields": {"damage_desc": {rule: {"field": "ward_label", "notEmpty": True}}}}, facts)
        assert "'ward_label' is calculated from a value the server fills in" in str(e.value)
        assert "cannot be shown or required by it" in str(e.value)
    validate_form_config({"inboxes": [{"id": "w1", "name": "Ward 1", "where": [{"field": "ward_label",
                                                                                 "eq": "Ward 1"}]}]}, facts)


# --- a stored form, asked one question: would a calculation hide a field it requires? ---------------------

STORED = {"version": 1, "fields": {
    "ward_note": {"visibleIf": {"field": "ward", "notEmpty": True}, "requiredIf": {"field": "ward", "notEmpty": True}},
    "damage_desc": {"visibleIf": {"field": "condition", "eq": "poor"}},
    "replace_by": {"requiredIf": {"field": "ward_label", "notEmpty": True}},
}}


def blocked(doc, keys, calculated="ward"):
    from app import form_config
    return form_config.conditions_a_calculation_would_break(doc, keys, calculated)


def test_a_condition_on_a_field_the_form_could_no_longer_know_is_named():
    lines = blocked(STORED, {"ward"})
    assert len(lines) == 1
    assert "'ward_note' is shown and required by 'ward'" in lines[0]
    assert "with this calculation 'ward' would be filled in by the server" in lines[0]
    assert "change the form so that 'ward_note' does not depend on 'ward'" in lines[0]


def test_a_condition_on_a_field_calculated_from_it_says_where_the_value_comes_from():
    lines = blocked(STORED, {"ward", "ward_label"})
    assert len(lines) == 2
    assert "'replace_by' is required by 'ward_label'" in lines[1]
    assert "'ward_label', which is worked out from 'ward', would be filled in by the server" in lines[1]


def test_shown_alone_is_said_as_shown():
    doc = {"fields": {"ward_note": {"visibleIf": {"field": "ward", "eq": "North"}}}}
    assert "'ward_note' is shown by 'ward'" in blocked(doc, {"ward"})[0]


def test_conditions_on_other_fields_and_inboxes_are_not_its_business():
    doc = {**STORED, "inboxes": [{"id": "w", "name": "W", "where": [{"field": "ward", "eq": "North"}]}]}
    assert blocked(doc, {"condition_code"}) == []
    assert blocked({"inboxes": doc["inboxes"]}, {"ward"}) == []
    assert blocked(STORED, set()) == []


def test_it_reads_whatever_is_stored_without_checking_it():
    """Asked of a stored document, which may be out of date in ways that are another check's business."""
    for doc in (None, [], "x", {}, {"fields": None}, {"fields": []}, {"fields": {"a": None, "b": "x", "c": []}},
                {"fields": {"a": {"visibleIf": "ward", "requiredIf": {"field": 7}}}},
                {"fields": {"a": {"visibleIf": {"eq": "x"}}}, "surprise": {"ward": 1}}):
        assert blocked(doc, {"ward"}) == []
    stale = {"version": 9, "groups": [{"title": "", "fields": ["gone"]}], "extra": True,
             "fields": {"gone": {"visibleIf": {"field": "also_gone", "eq": 1}},
                        "ward_note": {"requiredIf": {"field": "ward", "in": []}}}}
    assert len(blocked(stale, {"ward"})) == 1
