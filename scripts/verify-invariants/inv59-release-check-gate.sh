#!/usr/bin/env bash
# Invariant — the release check is administrators' only. Whether this server checks GitHub for a newer
# release, and what it found, are an administrator's to see and to change:
#
#   [1] anonymous GET /admin/release-check → 401
#   [2] anonymous PUT → 401
#   [3] a token Talus did not sign, claiming the administrator role (bad signature; and alg "none") → 401
#   [4] viewer GET → 403
#   [5] viewer PUT {"enabled": <the opposite of now>} → 403, and the switch is unchanged afterwards
#   [6] publisher PUT → 403 (administrator specifically, not merely a publisher), switch unchanged
#   [7] administrator GET → 200 with the switch (positive control: [1]–[6] are not a dead route)
#   [8] administrator PUT {} → 422 (positive control for the PUT that changes nothing: the gate lets an
#       administrator through to validation)
#
# This suite runs on real servers, so it never changes the switch or the question an administrator is
# asked. If a refused leg wrongly succeeds, the switch is put back as it was and the leg FAILs.
#
# Needs the running stack + .env (throwaways self-provisioned via _principals.sh). bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv59: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
URL="$API/admin/release-check"
jget(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
fail=0
ORIG=""   # the switch as found: true|false
ADM=""

# per the _principals.sh trap contract: declare leg_cleanup, never an own EXIT trap.
leg_cleanup(){
  if [ -n "$ORIG" ] && [ -n "$ADM" ]; then
    now="$(curl -sS -H "Authorization: Bearer $ADM" "$URL" | jget 'str(d["enabled"]).lower()')"
    if [ -n "$now" ] && [ "$now" != "$ORIG" ]; then
      rc=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer $ADM" \
        -H 'Content-Type: application/json' -d "{\"enabled\": $ORIG}" "$URL")
      echo "  RESTORED: the switch was changed by a refused leg; put back to $ORIG ($rc)"
    fi
  fi
}

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh

code(){ # <method> <token|-> [body]
  if [ "$2" = "-" ]; then
    curl -sS -o /dev/null -w '%{http_code}' -X "$1" -H 'Content-Type: application/json' ${3:+-d "$3"} "$URL"
  else
    curl -sS -o /dev/null -w '%{http_code}' -X "$1" -H "Authorization: Bearer $2" \
      -H 'Content-Type: application/json' ${3:+-d "$3"} "$URL"
  fi
}
expect(){ # <label> <got> <want>
  echo "  $1 -> $2 (expect $3)"
  if [ "$2" != "$3" ]; then
    case "$2" in 2*) echo "      FAIL: allowed ($2)";; *) echo "      FAIL: expected $3, got $2";; esac
    fail=1
  fi
}
switch_now(){ curl -sS -H "Authorization: Bearer $ADM" "$URL" | jget 'str(d["enabled"]).lower()'; }

# The administrator reads the switch first, so every refused write can be checked against it.
tv_mint admin || { echo "inv59: FAIL — no admin token"; exit 1; }
ADM="$TV_ADMIN_TOKEN"
ORIG="$(switch_now)"
case "$ORIG" in true|false) : ;; *) echo "inv59: FAIL — admin could not read the switch"; exit 1 ;; esac
if [ "$ORIG" = "true" ]; then FLIP=false; else FLIP=true; fi
# Built once, here: JSON with \" inside $(…) as a function argument is mangled by bash 3.2.
FLIP_BODY="{\"enabled\": $FLIP}"

expect "[1] anon GET" "$(code GET -)" 401
expect "[2] anon PUT" "$(code PUT - "$FLIP_BODY")" 401

# [3] forged administrator tokens: one with a signature Talus never made, one with no signature at all.
FORGED="$(python3 - <<'PY'
import base64, json, time
b = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).rstrip(b"=").decode()
claims = {"sub": "00000000-0000-0000-0000-000000000000", "preferred_username": "forged",
          "exp": int(time.time()) + 600, "iat": int(time.time()),
          "realm_access": {"roles": ["talus-admin"]}}
print(b({"alg": "RS256", "typ": "JWT", "kid": "forged"}) + "." + b(claims) + "." + b({"sig": "x"}))
print(b({"alg": "none", "typ": "JWT"}) + "." + b(claims) + ".")
PY
)"
i=0
for tok in $FORGED; do
  i=$((i+1))
  expect "[3.$i] forged admin GET" "$(code GET "$tok")" 401
  expect "[3.$i] forged admin PUT" "$(code PUT "$tok" "$FLIP_BODY")" 401
done

tv_mint viewer || { echo "inv59: FAIL — no viewer token"; exit 1; }
expect "[4] viewer GET" "$(code GET "$TV_VIEWER_TOKEN")" 403
expect "[5] viewer PUT" "$(code PUT "$TV_VIEWER_TOKEN" "$FLIP_BODY")" 403
now="$(switch_now)"; echo "      switch after [5]: $now (expect $ORIG)"
[ "$now" = "$ORIG" ] || { echo "      FAIL: a viewer changed the switch"; fail=1; }

tv_mint publisher || { echo "inv59: FAIL — no publisher token"; exit 1; }
expect "[6] publisher PUT" "$(code PUT "$TV_PUBLISHER_TOKEN" "$FLIP_BODY")" 403
now="$(switch_now)"; echo "      switch after [6]: $now (expect $ORIG)"
[ "$now" = "$ORIG" ] || { echo "      FAIL: a publisher changed the switch"; fail=1; }

BODY="$(curl -sS -H "Authorization: Bearer $ADM" "$URL")"
OK="$(printf '%s' "$BODY" | jget '"ok" if isinstance(d.get("enabled"), bool) and "installed" in d else "no"')"
echo "  [7] admin GET -> switch present: ${OK:-no}"
[ "$OK" = "ok" ] || { echo "      FAIL: admin control ($(printf '%.200s' "$BODY"))"; fail=1; }
expect "[8] admin PUT {}" "$(code PUT "$ADM" '{}')" 422

if [ "$fail" = "0" ]; then echo "inv59: PASS"; else echo "inv59: FAIL"; exit 1; fi
