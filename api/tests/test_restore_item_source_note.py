"""A one-item restore says what it means for a layer that is, or was, refreshed from a source.

The two functions that decide and say it are read out of `scripts/restore-item.sh` and run under bash
with stand-ins for its two questions, the one to the backup and the one to the live database.
"""
import re
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "restore-item.sh"


def _function(name: str) -> str:
    found = re.search(rf"^{name}\(\)\{{.*?^\}}", _SCRIPT.read_text(encoding="utf-8"), re.DOTALL | re.MULTILINE)
    assert found, f"{name} is not in the script"
    return found.group(0)


def _said(live: str, backup: str) -> str:
    """`live` and `backup`: the table that has a row for the layer there, or nothing."""
    answer = '{ case "$1" in *"$%s"*) [ -n "$%s" ] && echo 1;; esac; }'
    script = "\n".join((
        "set -uo pipefail", "ITEM=tal_0a1b2c3d", f"L={live!r}", f"B={backup!r}",
        "LIVE()" + answer % ("L", "L"), "REC()" + answer % ("B", "B"),
        _function("refreshed_from"), _function("source_note"),
        'LIVE_SOURCE="$(refreshed_from LIVE)"; BACKUP_SOURCE="$(refreshed_from REC)"', "source_note"))
    out = subprocess.run(["/bin/bash", "-c", script], capture_output=True, text=True, timeout=20)
    assert out.stderr == ""
    return " ".join(out.stdout.split())


@pytest.mark.parametrize("table, named", [("platform.web_sources", "a web address"), ("platform.sql_pulls", "a database")])
def test_a_layer_that_still_refreshes(table, named):
    said = _said(table, table)
    assert f"This layer is refreshed from {named}." in said
    assert "can remove the rows put back here" in said and "detach the source" in said


@pytest.mark.parametrize("table, named", [("platform.web_sources", "a web address"), ("platform.sql_pulls", "a database")])
def test_a_deleted_layer_that_was_refreshed(table, named):
    said = _said("", table)
    assert f"was refreshed from {named}. That is not restored" in said and "will not refresh again" in said


def test_an_ordinary_layer_hears_nothing():
    assert _said("", "") == ""


def test_it_is_said_in_the_plan_and_beside_the_result():
    body = _SCRIPT.read_text(encoding="utf-8")
    calls = [m.start() for m in re.finditer(r"^  source_note$", body, re.MULTILINE)]
    assert len(calls) == 2
    assert body.index('say "3. Plan') < calls[0] < body.index('say "4. DRY-RUN') < body.index('say "5. Verify') < calls[1]
