"""How the route sweeps read an answer, and when a sweep may say PASS.

`scripts/verify-invariants/_sweep.sh` asks a running server every route on the list and judges each
answer. A sweep that cannot tell a broken server from a closed door is worse than none, so the judging
is checked here: each kind of answer for each kind of route, and then the sweep itself, its own lines
run under bash against a stand-in that gives one answer to everything.
"""
import re
import subprocess
from pathlib import Path

import pytest

_SUITE = Path(__file__).resolve().parents[2] / "scripts" / "verify-invariants"
_LIST = Path(__file__).with_name("route_inventory.py")


def _bash(script: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["/bin/bash", "-c", f". '{_SUITE}/_sweep.sh'\n{script}"], capture_output=True, text=True,
                          timeout=timeout, cwd=_SUITE.parents[1])


@pytest.mark.parametrize("leg, code, where, verdict", [
    ("anon", 401, "dep", "PASS"), ("anon", 403, "dep", "PASS"), ("role", 403, "dep", "PASS"),
    ("anon", 200, "dep", "FAIL"), ("role", 204, "handler", "FAIL"), ("anon", "000", "dep", "FAIL"),
    ("role", 401, "dep", "FAIL"),                                           # the token itself was refused
    ("anon", 422, "dep", "FAIL"), ("anon", 422, "handler", "NOT_PROVEN"),
    # a route guarded before its handler never has a server error to give
    ("anon", 500, "dep", "FAIL"), ("role", 500, "dep", "FAIL"), ("role", 503, "dep", "FAIL"),
    ("anon", 500, "handler", "NOT_PROVEN"), ("role", 502, "handler", "NOT_PROVEN"),
    ("anon", 429, "dep", "NOT_PROVEN"), ("role", 429, "handler", "NOT_PROVEN"),
])
def test_each_answer_is_read_for_what_it_says(leg, code, where, verdict):
    assert _bash(f"sw_judge {leg} {code} {where}").stdout.strip() == verdict


@pytest.mark.parametrize("passed, failed, unproven, percent, enough", [
    (482, 0, 0, 90, True), (480, 0, 2, 90, True), (434, 0, 48, 90, True), (433, 0, 49, 90, False),
    (0, 0, 482, 90, False), (0, 0, 0, 90, False), (275, 0, 276, 50, False), (276, 0, 275, 50, True),
])
def test_a_sweep_needs_enough_refusals(passed, failed, unproven, percent, enough):
    out = _bash(f"SW_PASS={passed}; SW_FAIL={failed}; SW_UNPROVEN={unproven}; sw_enough inv00 {percent} && echo yes")
    assert (out.stdout.strip() == "yes") is enough
    if not enough:
        assert "too little was proven" in out.stdout


def _sweep(answer: str, body: str = "{}") -> subprocess.CompletedProcess:
    """inv61's own two legs and its ending, with `curl` giving one answer to everything. `answer` is the
    code, or `refuse` for a server that refuses as it must."""
    text = (_SUITE / "inv61-route-sweep.sh").read_text(encoding="utf-8")
    legs = text[text.index("# [role] first, while the two tokens are fresh"):]
    assert "sw_report inv61" in legs
    code = ('if [ -n "$_a" ]; then printf 403; else printf 401; fi' if answer == "refuse" else f"printf {answer}")
    return _bash(
        "curl() { _a=''; for _x in \"$@\"; do case \"$_x\" in Authorization*) _a=1;; esac; done\n"
        f"  printf '%s' '{body}' > \"$SW_BODY\"; {code}; }}\n"
        "SW_ANON_PAUSE=0; SW_RETRY_WAIT=0; sw_init http://stand-in\n"
        'ROUTES="$(mktemp)"; trap \'rm -f "$ROUTES"; sw_done\' EXIT\n'
        f"sw_routes '{_LIST}' > \"$ROUTES\"; VIEWER='Bearer v'; PUBLISHER='Bearer p'\n" + legs, timeout=300)


def test_the_sweep_passes_a_server_that_refuses():
    out = _sweep("refuse")
    assert out.returncode == 0 and out.stdout.rstrip().endswith("inv61: PASS"), out.stdout[-600:]


def test_the_sweep_fails_a_server_that_answers_every_request_with_an_error():
    out = _sweep("500")
    assert out.returncode == 1 and out.stdout.rstrip().endswith("inv61: FAIL")
    refused, failed, _unproven = map(int, re.search(r"(\d+) refused as they must, (\d+) FAILED, (\d+) not proven", out.stdout).groups())
    assert refused == 0 and failed > 300


def test_the_sweep_does_not_pass_on_a_server_that_only_ever_throttles():
    out = _sweep("429")
    assert out.returncode == 1 and "too little was proven" in out.stdout
