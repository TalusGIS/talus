#!/usr/bin/env bash
# Invariant — the backup DESTINATION endpoints are admin-only, the endpoint fence holds live, and
# the secret key never appears in any response. The destination is a client that calls out holding
# a credential, where a user chooses where it points — so the gate, the fence and the no-read-back
# rule ARE the control:
#
#   [1-3] anonymous PUT / POST test / DELETE  → 401 (never reachable unauthenticated)
#   [4-6] authenticated NON-admin (viewer)    → 403 (role-gated, not just signed-in)
#   [7]   admin PUT with a SCHEME-LESS endpoint → 422 (the endpoint fence, live — scheme-less used
#         to degrade to secure=False plaintext)
#   [8]   admin PUT valid values → 200; the response shows source=override + accessKey +
#         secretKeySet=true, has NO secretKey property, and the SECRET STRING ITSELF appears
#         NOWHERE in the body (the strongest scrub available)
#   [9]   admin POST test against a guaranteed-unresolvable endpoint (.invalid, RFC 2606) → 200
#         with ok=false and a terse reason that also never echoes the secret
#   [10]  admin DELETE → 200, source back to env (positive control + cleanup in one)
#
# THIS SUITE RUNS ON REAL SERVERS, and a saved destination's secret can never be read back, so the
# script must not replace or clear one:
#
#   - Before any administrator write it READS what the server has (GET /admin/backups). [8] and
#     [10] are sent only when that answer is exactly source=env — nothing is saved here.
#   - When a destination IS saved (source=override), [8] and [10] are skipped BY NAME and the run
#     reads PARTIAL. A read-only leg takes [8]'s place:
#       [8r] the saved destination's own answer shows secretKeySet=true and has no secretKey
#            property (weaker than [8]: the script does not know the secret, so it cannot search
#            for the string — but it is the real saved destination, and nothing is changed)
#   - When the answer cannot be read, the script FAILs without sending either write.
#   - The anonymous and viewer PUT probes ([1], [4]) carry the scheme-less body of [7]: if the gate
#     were ever broken, validation would still refuse them, so the probe itself can save nothing.
#     (Sign-in answers before validation, so a held gate still reads 401 / 403.) [2], [5] and [9]
#     are the connection test, which saves nothing.
#   - The DELETE probes ([3], [6]) cannot be made harmless that way: a DELETE has no body to spoil.
#     While the gate holds they change nothing. If the gate were ever broken, the probe would clear
#     a saved destination — as any signed-in user then could — and the leg FAILs and says so.
#   - The script sends an administrator's DELETE only for a destination THIS run saved: once as
#     [10], and again from leg_cleanup if the run was interrupted between [8] and [10].
#
# On a server with nothing saved, [8] briefly sets a real override on the live singleton; [10]
# reverts it. A scheduled backup firing inside that window would record one honest error row —
# acceptable.
#
# PRE-MIGRATION BASELINE (recorded 2026-08-23; endpoint code live via --reload, V090 NOT yet
# applied): [1]-[7] and [9] already held — the auth deps and the pydantic fence run BEFORE any DB
# read, and the test path with an explicit secretKey touches no DB — while [8] and [10] FAILED 500
# (UndefinedColumn on the V090 columns). Recorded per the negative-test-first discipline; full
# green requires the V090 migration.
#
# Needs the running stack + .env (throwaways self-provisioned via _principals.sh). bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv26: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
URL="$API/admin/backups/destination"
STATUS="$API/admin/backups"
jget(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
fail=0
skipped=0
ADM=""
INV26_SAVED=0   # 1 only while a destination saved by THIS run may still be in place

VALID='{"endpoint":"https://inv26-probe.invalid","bucket":"inv26-bucket","accessKey":"inv26-ak","secretKey":"inv26-secret-value"}'
SCHEMELESS='{"endpoint":"inv26-probe.invalid","accessKey":"inv26-ak","secretKey":"inv26-secret-value"}'

# Runs from the helper's EXIT trap (declare leg_cleanup, never an own trap). Clears ONLY what this
# run saved — an interrupt between [8] and [10] must not leave the made-up destination behind, and
# no other path may send an administrator's DELETE.
leg_cleanup(){
  [ "$INV26_SAVED" = "1" ] || return 0
  [ -n "$ADM" ] || return 0
  cbody="$(curl -sS -X DELETE -H "Authorization: Bearer $ADM" "$URL")"
  csrc="$(printf '%s' "$cbody" | jget 'd["config"]["destination"]["source"]')"
  if [ "$csrc" = "env" ]; then
    echo "  CLEANUP: the made-up destination this run saved was still in place; cleared (source=env)"
  else
    echo "  RESIDUE: the made-up destination this run saved (https://inv26-probe.invalid) could NOT be cleared — backups will fail against it. Clear it in Admin → Backups (reset the destination to the default)" >&2
  fi
}

# A refused DELETE changes nothing. One that is NOT refused has cleared whatever was saved.
delete_note(){ # <method> <http code>
  [ "$1" = "DELETE" ] || return 0
  case "$2" in
    2*) echo "      THE PROBE WAS NOT REFUSED: if a backup destination was saved on this server, this DELETE has cleared it — check Admin → Backups" ;;
  esac
}

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh

# [1]-[3] anonymous. The PUT carries the scheme-less body: refused by validation even with no gate.
for m in PUT POST DELETE; do
  u="$URL"; [ "$m" = "POST" ] && u="$URL/test"
  body=""
  [ "$m" = "PUT" ] && body="$SCHEMELESS"
  [ "$m" = "POST" ] && body="$VALID"
  if [ -n "$body" ]; then
    rc=$(curl -sS -o /dev/null -w '%{http_code}' -X "$m" -H 'Content-Type: application/json' -d "$body" "$u")
  else
    rc=$(curl -sS -o /dev/null -w '%{http_code}' -X "$m" "$u")
  fi
  echo "  [anon $m] -> $rc (expect 401)"
  [ "$rc" = "401" ] || { echo "      FAIL: anon $m must be 401, got $rc"; delete_note "$m" "$rc"; fail=1; }
done

# [4]-[6] authenticated non-admin (same bodies as [1]-[3])
tv_mint viewer || { echo "inv26: FAIL — no viewer token"; exit 1; }
for m in PUT POST DELETE; do
  u="$URL"; [ "$m" = "POST" ] && u="$URL/test"
  body=""
  [ "$m" = "PUT" ] && body="$SCHEMELESS"
  [ "$m" = "POST" ] && body="$VALID"
  if [ -n "$body" ]; then
    rc=$(curl -sS -o /dev/null -w '%{http_code}' -X "$m" -H "Authorization: Bearer $TV_VIEWER_TOKEN" \
         -H 'Content-Type: application/json' -d "$body" "$u")
  else
    rc=$(curl -sS -o /dev/null -w '%{http_code}' -X "$m" -H "Authorization: Bearer $TV_VIEWER_TOKEN" "$u")
  fi
  echo "  [viewer $m] -> $rc (expect 403)"
  case "$rc" in
    403) : ;;
    2*) echo "      FAIL: non-admin can steer the backup credential ($rc)"; delete_note "$m" "$rc"; fail=1 ;;
    *)  echo "      FAIL: expected 403, got $rc"; fail=1 ;;
  esac
done

# [7]-[10] admin
tv_mint admin || { echo "inv26: FAIL — no admin token"; exit 1; }
ADM="$TV_ADMIN_TOKEN"

# [7] the endpoint fence, live
rc=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer $ADM" \
     -H 'Content-Type: application/json' -d "$SCHEMELESS" "$URL")
echo "  [7] admin PUT scheme-less endpoint -> $rc (expect 422)"
[ "$rc" = "422" ] || { echo "      FAIL: scheme-less endpoint accepted ($rc)"; fail=1; }

# What does this server have? Read BEFORE any administrator write. Only an exact "env" lets [8]
# and [10] run; "override" means an administrator saved a destination here; anything else means
# the answer could not be read, and a write that might replace a saved secret is not sent.
SBODY="$(curl -sS -H "Authorization: Bearer $ADM" "$STATUS")"
SRC0="$(printf '%s' "$SBODY" | jget 'd["config"]["destination"]["source"]')"
echo "  ... this server's backup destination before any write: source=${SRC0:-unreadable}"

case "$SRC0" in
  env)
    # [8] admin PUT valid -> override visible, secret NEVER
    INV26_SAVED=1
    BODY="$(curl -sS -X PUT -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' \
            -d "$VALID" "$URL")"
    SRC="$(printf '%s' "$BODY" | jget 'd["config"]["destination"]["source"]')"
    AK="$(printf '%s' "$BODY" | jget 'd["config"]["destination"]["accessKey"]')"
    SET="$(printf '%s' "$BODY" | jget 'd["config"]["destination"]["secretKeySet"]')"
    HASKEY="$(printf '%s' "$BODY" | jget '"yes" if "secretKey" in d["config"]["destination"] else "no"')"
    echo "  [8] admin PUT valid -> source=${SRC:-?} accessKey=${AK:-?} secretKeySet=${SET:-?} secretKey-property=${HASKEY:-?}"
    [ "$SRC" = "override" ] || { echo "      FAIL: override not effective ($(printf '%.200s' "$BODY"))"; fail=1; }
    [ "$AK" = "inv26-ak" ]  || { echo "      FAIL: accessKey not echoed for the edit form"; fail=1; }
    [ "$SET" = "True" ]     || { echo "      FAIL: secretKeySet should be true"; fail=1; }
    [ "$HASKEY" = "no" ]    || { echo "      FAIL: a secretKey property exists in the response"; fail=1; }
    case "$BODY" in
      *inv26-secret-value*) echo "      FAIL: THE SECRET ITSELF IS IN THE RESPONSE BODY"; fail=1 ;;
    esac
    ;;
  override)
    echo "  SKIP-LEG [8] admin PUT valid — a backup destination is saved on this server; saving the test's made-up one would replace it, and its secret cannot be read back"
    skipped=$((skipped + 1))
    # [8r] read-only: the saved destination's own answer carries no secret
    SET="$(printf '%s' "$SBODY" | jget 'd["config"]["destination"]["secretKeySet"]')"
    HASKEY="$(printf '%s' "$SBODY" | jget '"yes" if "secretKey" in d["config"]["destination"] else "no"')"
    echo "  [8r] the saved destination, read only -> secretKeySet=${SET:-?} secretKey-property=${HASKEY:-?} (expect True, no)"
    [ "$SET" = "True" ]  || { echo "      FAIL: a saved destination should report secretKeySet true"; fail=1; }
    [ "$HASKEY" = "no" ] || { echo "      FAIL: a secretKey property exists in the response"; fail=1; }
    ;;
  *)
    echo "  [8] FAIL: could not read whether this server has a saved backup destination — not sending a write that might replace it"
    fail=1
    ;;
esac

# [9] connection test against .invalid -> 200, ok=false, secret never echoed. Saves nothing and,
# carrying its own secret, reads nothing stored — so it runs on every server.
TBODY="$(curl -sS -X POST -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' \
         -d "$VALID" "$URL/test")"
TOK="$(printf '%s' "$TBODY" | jget 'd["ok"]')"
echo "  [9] admin POST test (.invalid endpoint) -> ok=${TOK:-?} (expect False)"
[ "$TOK" = "False" ] || { echo "      FAIL: test against an unresolvable endpoint reported ok ($(printf '%.200s' "$TBODY"))"; fail=1; }
case "$TBODY" in
  *inv26-secret-value*) echo "      FAIL: the secret leaked into the test detail"; fail=1 ;;
esac

case "$SRC0" in
  env)
    # [10] DELETE reverts to env (positive control + cleanup — runs even if earlier legs failed).
    # Sent only because THIS run saved the destination it clears.
    DBODY="$(curl -sS -X DELETE -H "Authorization: Bearer $ADM" "$URL")"
    DSRC="$(printf '%s' "$DBODY" | jget 'd["config"]["destination"]["source"]')"
    echo "  [10] admin DELETE -> source=${DSRC:-?} (expect env)"
    if [ "$DSRC" = "env" ]; then
      INV26_SAVED=0
    else
      echo "      FAIL: override did not clear ($(printf '%.200s' "$DBODY"))"; fail=1
    fi
    ;;
  override)
    echo "  SKIP-LEG [10] admin DELETE — it would clear the backup destination saved on this server"
    skipped=$((skipped + 1))
    ;;
  *)
    echo "  [10] FAIL: not sent — see [8]"
    ;;
esac

if [ "$fail" != "0" ]; then echo "inv26: FAIL"; exit 1; fi
if [ "$skipped" -gt 0 ]; then
  echo "PARTIAL: inv26 — $skipped leg(s) skipped by name above, to leave this server's saved backup destination as it is"
  [ -n "${TV_PARTIAL_FILE:-}" ] && echo "inv26($skipped)" >> "$TV_PARTIAL_FILE"
fi
echo "inv26: PASS"
