"""The task layer template (forms-and-tasks ft5): what one step makes, as data.

A task layer is an ordinary point layer: its sharing decides who sees and edits tasks, and an inbox is a filter, not a
permission. The template only saves the setting-up: the fields, the two pick lists (status and priority) and the
people one (Assigned to holds a username, labelled with the person's name), the form document with its two inboxes,
and two stamps (the time a task became Assigned, and Completed). Every part can be changed afterwards like any other
layer's: the statuses may be relabelled or extended, more people added to the list.

The dispatcher and the phone recognise a task layer by these field keys and the status codes, so no marker is stored.
"""
from __future__ import annotations

from typing import Any

STATUS = [
    ("unassigned", "Unassigned"), ("assigned", "Assigned"), ("in_progress", "In progress"), ("paused", "Paused"),
    ("completed", "Completed"), ("declined", "Declined"), ("cancelled", "Cancelled"),
]
PRIORITY = [("low", "Low"), ("normal", "Normal"), ("high", "High"), ("urgent", "Urgent")]
OPEN_FOR_CREW = ["assigned", "in_progress", "paused"]

# (key, label, data type, pick list or None, required, default). Every layer already has a Notes column of its own,
# so the template adds none (`notes` is a reserved key, as are the other built-in columns: RESERVED below).
FIELDS: list[tuple[str, str, str, str | None, bool, Any]] = [
    ("task", "Task", "text", None, True, None),
    ("status", "Status", "coded", "status", False, "unassigned"),
    ("assigned_to", "Assigned to", "coded", "people", False, None),
    ("due_date", "Due date", "date", None, False, None),
    ("priority", "Priority", "coded", "priority", False, "normal"),
    ("reason", "Reason", "text", None, False, None),
    ("asset_layer", "Asset layer", "text", None, False, None),
    ("asset_id", "Asset ID", "text", None, False, None),
    ("assigned_at", "Assigned at", "datetime", None, False, None),
    ("completed_at", "Completed at", "datetime", None, False, None),
]
# the stamps (ft4): the time Status became the value
STAMPS = {"assigned_at": "assigned", "completed_at": "completed"}

RESERVED = {"id", "geom", "notes", "props", "row_version", "ai_provenance", "created_at", "created_by",
            "updated_at", "updated_by", "objectid", "globalid"}  # layer_fields_key_reserved, as V087 left it

TASK_KEYS = {"task", "status", "assigned_to", "due_date", "asset_layer", "asset_id"}


def form_document() -> dict[str, Any]:
    """The task layer's form: three groups, Reason shown and required only when Declined, and two inboxes."""
    return {
        "version": 1,
        "groups": [
            {"title": "Task", "fields": ["task", "status", "priority", "due_date", "reason"]},
            {"title": "Assignment", "fields": ["assigned_to", "assigned_at", "completed_at"]},
            {"title": "Asset", "fields": ["asset_layer", "asset_id"], "collapsed": True},
        ],
        "fields": {
            "reason": {"visibleIf": {"field": "status", "eq": "declined"},
                       "requiredIf": {"field": "status", "eq": "declined"}},
        },
        "inboxes": [
            {"id": "mine", "name": "Assigned to me",
             "where": [{"field": "assigned_to", "me": True}, {"field": "status", "in": OPEN_FOR_CREW}],
             "sort": {"field": "due_date", "dir": "asc"}, "subtitle": "due_date"},
            {"id": "unassigned", "name": "Unassigned",
             "where": [{"field": "status", "eq": "unassigned"}],
             "sort": {"field": "due_date", "dir": "asc"}, "subtitle": "priority"},
        ],
    }


def is_task_layer(field_keys: set[str], status_codes: set[str] | None) -> bool:
    """Does a layer look like one the template made: its keys, and a status list that still holds the codes the
    inbox and the stamps read? (An organization may add statuses or relabel them; not remove these.)"""
    return TASK_KEYS <= field_keys and status_codes is not None and {"assigned", "completed"} <= status_codes
