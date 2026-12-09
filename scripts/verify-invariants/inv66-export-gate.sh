#!/usr/bin/env bash
# Invariant — the export of everything is for a signed-in administrator only. Nobody else can start
# one, stop one, delete one, or get one byte of an archive:
#
#   [1] anonymous, each of the six administrator routes → 401
#   [2] a token Talus did not sign, claiming the administrator role (bad signature; and alg "none"),
#       read and start → 401
#   [3] viewer, each of the six → 403
#   [4] publisher, each of the six → 403 (administrator specifically, not merely a publisher)
#   [5] a guessed link: a made-up one-use link of the right shape and of the wrong shape → 404;
#       an administrator asking for a made-up job's archive, or a link to it → 404
#   [6] a guessed path: the archive's place on disk asked for by address, at the site's root and
#       under the API → never a zip
#   [7] administrator read → 200 with the estimate (positive control: [1]–[4] are not a dead route)
#   [8] nothing changed: the current export is the same job in the same state as before
#
# THIS SCRIPT NEVER STARTS AN EXPORT AS AN ADMINISTRATOR. The suite runs on real servers, and an
# export writes a copy of everything to that server's disk. Every request here is one that must be
# refused, or a read. If a refused "start" wrongly succeeds, the job is canceled at once and the leg
# FAILs.
#
# Needs the running stack + .env (throwaways self-provisioned via _principals.sh). bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv66: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
SITE="${API%/api/v1}"
BASE="$API/admin/export-jobs"
MADE_UP="3f2504e0-4f89-11d3-9a0c-0305e82c3301"
jget(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
fail=0
ADM=""
BEFORE=""   # "<job id>|<status>" as found, or "none"

current(){ curl -sS -H "Authorization: Bearer $ADM" "$BASE" | jget '(d["job"]["id"] + "|" + d["job"]["status"]) if d.get("job") else "none"'; }

# per the _principals.sh trap contract: declare leg_cleanup, never an own EXIT trap.
leg_cleanup(){
  if [ -n "$ADM" ] && [ -n "$BEFORE" ]; then
    now="$(current)"
    if [ -n "$now" ] && [ "$now" != "$BEFORE" ]; then
      nid="${now%%|*}"; nst="${now##*|}"
      case "$nst" in pending|running)
        rc=$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $ADM" "$BASE/$nid/cancel")
        echo "  CANCELED: a refused leg started an export ($nid); canceled ($rc)" ;;
      esac
    fi
  fi
}

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh

code(){ # <method> <token|-> <url> [body]
  if [ "$2" = "-" ]; then
    curl -sS -o /dev/null -w '%{http_code}' -X "$1" -H 'Content-Type: application/json' ${4:+-d "$4"} "$3"
  else
    curl -sS -o /dev/null -w '%{http_code}' -X "$1" -H "Authorization: Bearer $2" \
      -H 'Content-Type: application/json' ${4:+-d "$4"} "$3"
  fi
}
expect(){ # <label> <got> <want>
  echo "  $1 -> $2 (expect $3)"
  if [ "$2" != "$3" ]; then
    case "$2" in 2*) echo "      FAIL: allowed ($2)";; *) echo "      FAIL: expected $3, got $2";; esac
    fail=1
  fi
}
six(){ # <label> <token|-> <want>: the six administrator routes, a made-up job where one is named
  expect "$1 read" "$(code GET "$2" "$BASE")" "$3"
  expect "$1 start" "$(code POST "$2" "$BASE" '{}')" "$3"
  expect "$1 cancel" "$(code POST "$2" "$BASE/$MADE_UP/cancel")" "$3"
  expect "$1 delete" "$(code DELETE "$2" "$BASE/$MADE_UP")" "$3"
  expect "$1 download" "$(code GET "$2" "$BASE/$MADE_UP/download")" "$3"
  expect "$1 link" "$(code POST "$2" "$BASE/$MADE_UP/download-link")" "$3"
}

# The administrator reads the current export first, so [8] can show nothing changed.
tv_mint admin || { echo "inv66: FAIL — no admin token"; exit 1; }
ADM="$TV_ADMIN_TOKEN"
BEFORE="$(current)"
[ -n "$BEFORE" ] || { echo "inv66: FAIL — admin could not read the export's state"; exit 1; }
echo "  the current export as found: $BEFORE"

six "[1] anon" - 401

# [2] forged administrator tokens: one with a signature Talus never made, one with no signature at all.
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
  expect "[2.$i] forged admin read" "$(code GET "$tok" "$BASE")" 401
  expect "[2.$i] forged admin start" "$(code POST "$tok" "$BASE" '{}')" 401
done

tv_mint viewer || { echo "inv66: FAIL — no viewer token"; exit 1; }
six "[3] viewer" "$TV_VIEWER_TOKEN" 403
tv_mint publisher || { echo "inv66: FAIL — no publisher token"; exit 1; }
six "[4] publisher" "$TV_PUBLISHER_TOKEN" 403

# [5] guessed links. 43 characters is the shape of a real one-use link.
expect "[5] a made-up link, right shape" "$(code GET - "$API/export-download/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")" 404
expect "[5] a made-up link, wrong shape" "$(code GET - "$API/export-download/$MADE_UP")" 404
expect "[5] admin, a made-up job's archive" "$(code GET "$ADM" "$BASE/$MADE_UP/download")" 404
expect "[5] admin, a link to a made-up job" "$(code POST "$ADM" "$BASE/$MADE_UP/download-link")" 404

# [6] guessed paths. With a finished export on the server its real folder is asked for; otherwise a
# made-up one, which still shows that nothing answers at these addresses.
JOB="$MADE_UP"; real="a made-up job"
case "$BEFORE" in *"|completed") JOB="${BEFORE%%|*}"; real="the real finished job" ;; esac
echo "  [6] asking by path for $real"
for path in "$SITE/talus-exports/$JOB/archive.zip" "$SITE/storage/talus-exports/$JOB/archive.zip" \
            "$API/talus-exports/$JOB/archive.zip" "$SITE/talus-exports/"; do
  got="$(curl -sS -o /dev/null -w '%{http_code} %{content_type}' "$path")"
  echo "  [6] ${path#"$SITE"} -> $got (expect anything but a zip)"
  case "$got" in *zip*|*octet-stream*) echo "      FAIL: an archive was served by path"; fail=1 ;; esac
done

# [7] positive control.
BODY="$(curl -sS -H "Authorization: Bearer $ADM" "$BASE")"
OK="$(printf '%s' "$BODY" | jget '"ok" if "estimate" in d and "volume" in d and "job" in d else "no"')"
echo "  [7] admin read -> estimate present: ${OK:-no}"
[ "$OK" = "ok" ] || { echo "      FAIL: admin control ($(printf '%.200s' "$BODY"))"; fail=1; }

# [8] nothing changed.
AFTER="$(current)"
echo "  [8] the current export afterwards: $AFTER (expect $BEFORE)"
[ "$AFTER" = "$BEFORE" ] || { echo "      FAIL: a refused request changed the export's state"; fail=1; }

if [ "$fail" = "0" ]; then echo "inv66: PASS"; else echo "inv66: FAIL"; exit 1; fi
