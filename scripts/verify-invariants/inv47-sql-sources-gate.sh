#!/usr/bin/env bash
# Invariant — the SQL-source pull doors (decision-sql-source-pull.md s1; F11 amended 2026-10-01) are
# PUBLISHER-gated and PER-USER, a stored password never leaves the server, and the never-list refuses
# this deployment's own services. A NEW client that holds a credential and opens a server-side
# connection to a host the customer names (the ★ A.1 question) — the gate, the ownership fence and the
# never-list ARE the control:
#
#   [1] anonymous GET /sql-connections → 401
#   [2] viewer GET → 403 · viewer POST → 403 · viewer GET /sql-pulls → 403 (publisher SPECIFICALLY)
#   [3] publisher A POST with a private literal (10.255.255.1 — allowed by class, unreachable) → 201
#       (positive control: the door is live; the response carries hasPassword:true and NEVER the password)
#   [4] publisher A GET list → the password string appears nowhere in the body
#   [5] publisher A POST with each never-listed host → 422 address_denied:
#       localhost · postgres · openfga · keycloak · api · 127.0.0.1 · 169.254.169.254 · talusgis-postgres
#  [5b] the live compose-bridge IP of keycloak-postgres / openfga-postgres → 422 address_denied (by ADDRESS)
#   [6] publisher A POST dialect=oracle → 422 dialect_unavailable (a slot refuses before any network; sqlserver live since 2026-10-01, mysql since 2026-10-02)
#   [7] publisher A /test on [3] → 200 with ok:false (unreachable host; a scrubbed reason, no password)
#  [7b] ★ publisher A's own PUT that leaves the password out: to another host -> 422 password_needed, and the row still
#       names the old host (the stored password is never given to a server it was not entered for); with everything
#       the same -> 200, the password kept
#   [8] ★ publisher B: GET list does NOT contain A's row; PUT / test / catalog / DELETE on A's id → 404
#       (existence not disclosed); publisher B GET /sql-connections/all → 403 (admin-only overview);
#       B creating a connection with A's exact NAME → 201 (V111: names unique per owner, never a 409 oracle)
#  [8e] ★ publisher B on a REAL pull of A's and a real run of it: the pull's GET, schedule, run and DELETE, the
#       run's GET and cancel, and the columns of one table through A's connection → 404 each, in the words for a
#       thing that is not there; and the pull is as it was, with no run added. Control: A reads both → 200, and is
#       let through to the (unreachable) database for the columns. The pull and its run are put straight into the
#       database, on a throwaway table of A's: making a pull needs a source that answers, and this asks only who
#       may touch one. The run has ended, so the worker leaves it alone. All of it goes at the end
#  [8f] ★ publisher B makes a pull of their own FROM A's connection: POST /sql-pulls with A's id in the body, not in
#       the address → 404 "connection not found", and B has no pull. Control: A sends the same → anything but 404
#       (the database does not answer, so nothing is made)
#   [9] admin GET /sql-connections/all → contains A's row with ownerName, hasPassword:true, NO password
#  [10] the api log since [3] does not contain the password
#  [11] the row rests as Fernet ciphertext (starts with 'gAAAA'), never plaintext
#  [12] cleanup: ADMIN DELETE → 204 (oversight); a second DELETE → 404
#
# Needs the running stack + .env (throwaways via _principals.sh). bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv47: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
URL="$API/sql-connections"
JSON='Content-Type: application/json'
jget(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
psql_q(){ docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U "${TV_PGUSER:-talus}" -d "${TV_PGDB:-talusgis}" -tAq -c "$1" < /dev/null 2>/dev/null | tr -d '[:space:]'; }
fail=0
CID="" ADMIN="" PUBA="" LID=""
PW="inv47-Secr3t-$(date +%s)-$$"
leg_cleanup(){   # the connection takes its pulls and their runs with it; the table is then an ordinary one
  if [ -n "$CID" ]; then
    curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer ${ADMIN:-$PUBA}" "$URL/$CID" || true
  fi
  if [ -n "$LID" ]; then
    curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $PUBA" "$API/layers/$LID" || true
  fi
}
# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh

body(){ # <name> <host> [dialect]
  printf '{"name":"%s","dialect":"%s","host":"%s","port":5432,"database":"billing","username":"talus_ro","password":"%s","tlsMode":"disable","timezone":"America/Chicago"}' \
    "$1" "${3:-postgresql}" "$2" "$PW"
}
T0=$(date -u '+%Y-%m-%dT%H:%M:%SZ')

# [1] anonymous
rc=$(curl -sS -o /dev/null -w '%{http_code}' "$URL")
echo "  [1] anon GET -> $rc (expect 401)"; [ "$rc" = "401" ] || { echo "      FAIL"; fail=1; }

# [2] viewer: authenticated, wrong role
tv_mint viewer || { echo "inv47: FAIL — no viewer token"; exit 1; }
rc=$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TV_VIEWER_TOKEN" "$URL")
echo "  [2a] viewer GET -> $rc (expect 403)"; [ "$rc" = "403" ] || { echo "      FAIL"; fail=1; }
rc=$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $TV_VIEWER_TOKEN" -H "$JSON" \
     --data "$(body inv47-viewer 10.255.255.1)" "$URL")
echo "  [2b] viewer POST -> $rc (expect 403)"
case "$rc" in 403) : ;; 2*) echo "      FAIL: a viewer can create a connection ($rc)"; fail=1 ;; *) echo "      FAIL: expected 403, got $rc"; fail=1 ;; esac
rc=$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TV_VIEWER_TOKEN" "$API/sql-pulls")
echo "  [2c] viewer GET /sql-pulls -> $rc (expect 403)"; [ "$rc" = "403" ] || { echo "      FAIL"; fail=1; }

# [3] publisher A positive control
tv_mint publisher || { echo "inv47: FAIL — no publisher token"; exit 1; }
PUBA="$TV_PUBLISHER_TOKEN"; A_ID="$TV_PUBLISHER_ID"
OUT=$(curl -sS -w '\n%{http_code}' -X POST -H "Authorization: Bearer $PUBA" -H "$JSON" --data "$(body "inv47-$(date +%s)" 10.255.255.1)" "$URL")
rc=$(printf '%s' "$OUT" | tail -1); BODY=$(printf '%s' "$OUT" | sed '$d')
CID=$(printf '%s' "$BODY" | jget 'd.get("id","")')
echo "  [3] publisher POST (private literal) -> $rc, id: ${CID:-none} (expect 201)"
[ "$rc" = "201" ] && [ -n "$CID" ] || { echo "      FAIL: $(printf '%.200s' "$BODY")"; fail=1; }
hp=$(printf '%s' "$BODY" | jget 'd.get("hasPassword")')
[ "$hp" = "True" ] || { echo "      FAIL: hasPassword not true ($hp)"; fail=1; }
case "$BODY" in *"$PW"*) echo "      FAIL: the password is in the create response"; fail=1 ;; *) echo "      password absent from the create response" ;; esac

# [4] list never carries the password
LIST=$(curl -sS -H "Authorization: Bearer $PUBA" "$URL")
case "$LIST" in *"$PW"*) echo "  [4] FAIL: the password is in the list body"; fail=1 ;; *) echo "  [4] list body: password absent" ;; esac

# [5] the never-list
for h in localhost postgres openfga keycloak api 127.0.0.1 169.254.169.254 talusgis-postgres; do
  OUT=$(curl -sS -w '\n%{http_code}' -X POST -H "Authorization: Bearer $PUBA" -H "$JSON" --data "$(body "inv47-never-$h" "$h")" "$URL")
  rc=$(printf '%s' "$OUT" | tail -1); B=$(printf '%s' "$OUT" | sed '$d')
  reason=$(printf '%s' "$B" | jget 'd["detail"]["reason"]')
  if [ "$rc" = "422" ] && [ "$reason" = "address_denied" ]; then echo "  [5] $h -> 422 address_denied"
  else echo "  [5] FAIL: $h -> $rc $(printf '%.120s' "$B")"; fail=1
       nid=$(printf '%s' "$B" | jget 'd.get("id","")'); [ -n "$nid" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $PUBA" "$URL/$nid"; fi
done

# [5b] ★ the by-ADDRESS half of the never-list (security review 2026-10-01): the live compose-bridge
#      IP of a sibling database is refused like its name
for c in talusgis-keycloak-postgres talusgis-openfga-postgres; do
  ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$c" 2>/dev/null | head -1)
  if [ -z "$ip" ]; then echo "  [5b] $c: no container IP (skipped)"; continue; fi
  OUT=$(curl -sS -w '\n%{http_code}' -X POST -H "Authorization: Bearer $PUBA" -H "$JSON" --data "$(body "inv47-sib-$c" "$ip")" "$URL")
  rc=$(printf '%s' "$OUT" | tail -1); B=$(printf '%s' "$OUT" | sed '$d'); reason=$(printf '%s' "$B" | jget 'd["detail"]["reason"]')
  if [ "$rc" = "422" ] && [ "$reason" = "address_denied" ]; then echo "  [5b] $c ($ip) -> 422 address_denied"
  else echo "  [5b] FAIL: $c ($ip) -> $rc $(printf '%.120s' "$B")"; fail=1
       nid=$(printf '%s' "$B" | jget 'd.get("id","")'); [ -n "$nid" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $PUBA" "$URL/$nid"; fi
done

# [6] a slot dialect refuses before any network
OUT=$(curl -sS -w '\n%{http_code}' -X POST -H "Authorization: Bearer $PUBA" -H "$JSON" --data "$(body inv47-oracle 10.255.255.1 oracle)" "$URL")
rc=$(printf '%s' "$OUT" | tail -1); reason=$(printf '%s' "$OUT" | sed '$d' | jget 'd["detail"]["reason"]')
if [ "$rc" = "422" ] && [ "$reason" = "dialect_unavailable" ]; then echo "  [6] oracle (a slot) -> 422 dialect_unavailable"; else echo "  [6] FAIL: $rc $reason"; fail=1; fi

# [7] test door: scrubbed failure, nothing leaks
if [ -n "$CID" ]; then
  T=$(curl -sS -X POST -H "Authorization: Bearer $PUBA" "$URL/$CID/test")
  ok=$(printf '%s' "$T" | jget 'd.get("ok")'); reason=$(printf '%s' "$T" | jget 'd.get("reason")')
  echo "  [7] test -> ok=$ok reason=$reason"
  [ "$ok" = "False" ] || { echo "      FAIL: an unreachable host tested ok"; fail=1; }
  case "$T" in *"$PW"*) echo "      FAIL: password in the test result"; fail=1 ;; esac
  case "$T" in *"10.255.255.1"*) echo "      note: the host the ADMIN TYPED is named (allowed: it is their input, not a resolved detail)" ;; esac
fi

# [7b] ★ the stored password is given only to the server it was entered for
if [ -n "$CID" ]; then
  ANAME=$(printf '%s' "$BODY" | jget 'd.get("name","")')
  nopw(){ body "$ANAME" "$1" | sed 's/"password":"[^"]*",//'; }
  case "$(nopw 10.255.255.2)" in *assword*) echo "  [7b] FAIL: the leg still sends a password, and would prove nothing"; fail=1 ;; esac
  OUT=$(curl -sS -w '\n%{http_code}' -X PUT -H "Authorization: Bearer $PUBA" -H "$JSON" --data "$(nopw 10.255.255.2)" "$URL/$CID")
  rc=$(printf '%s' "$OUT" | tail -1); reason=$(printf '%s' "$OUT" | sed '$d' | jget 'd["detail"]["reason"]')
  if [ "$rc" = "422" ] && [ "$reason" = "password_needed" ]; then echo "  [7b] another host, no password -> 422 password_needed"
  else echo "  [7b] FAIL: another host, no password -> $rc ${reason:-} (expect 422 password_needed)"; fail=1; fi
  at=$(psql_q "SELECT host FROM platform.sql_connections WHERE id = '$CID'")
  [ "$at" = "10.255.255.1" ] && echo "  [7b] the connection still names its old host" || { echo "  [7b] FAIL: the connection now names '${at:-nothing}'"; fail=1; }
  OUT=$(curl -sS -w '\n%{http_code}' -X PUT -H "Authorization: Bearer $PUBA" -H "$JSON" --data "$(nopw 10.255.255.1)" "$URL/$CID")
  rc=$(printf '%s' "$OUT" | tail -1); hp=$(printf '%s' "$OUT" | sed '$d' | jget 'd.get("hasPassword")')
  [ "$rc" = "200" ] && [ "$hp" = "True" ] && echo "  [7b] control: the same host, no password -> 200, the password kept" \
    || { echo "  [7b] FAIL: the same host, no password -> $rc hasPassword=${hp:-?} (expect 200 True)"; fail=1; }
fi

# [8] ★ per-user: a SECOND publisher cannot see, use, or remove A's connection
tv_mint publisher || { echo "inv47: FAIL — no second publisher token"; exit 1; }   # a SECOND throwaway publisher (A's token is saved in PUBA)
PUBB="$TV_PUBLISHER_TOKEN"
if [ -n "$CID" ]; then
  LB=$(curl -sS -H "Authorization: Bearer $PUBB" "$URL")
  case "$LB" in *"$CID"*) echo "  [8a] FAIL: publisher B's list shows A's connection"; fail=1 ;; *) echo "  [8a] publisher B list: A's row absent" ;; esac
  for leg in "PUT $URL/$CID" "POST $URL/$CID/test" "GET $URL/$CID/catalog" "DELETE $URL/$CID"; do
    m=${leg%% *}; u=${leg#* }
    if [ "$m" = "PUT" ]; then rc=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer $PUBB" -H "$JSON" --data "$(body inv47-steal 10.255.255.1)" "$u")
    else rc=$(curl -sS -o /dev/null -w '%{http_code}' -X "$m" -H "Authorization: Bearer $PUBB" "$u"); fi
    [ "$rc" = "404" ] && echo "  [8b] publisher B $m on A's id -> 404" || { echo "  [8b] FAIL: publisher B $m -> $rc (expect 404)"; fail=1; }
  done
  # [8f] the one door that takes a connection's id in what is sent, and would read the source with A's password
  PULL=$(printf '{"connectionId":"%s","schema":"public","table":"inv47","columns":[{"name":"id"}],"name":"inv47 pull"}' "$CID")
  OUT=$(curl -sS -w '\n%{http_code}' -X POST -H "Authorization: Bearer $PUBB" -H "$JSON" --data "$PULL" "$API/sql-pulls")
  rc=$(printf '%s' "$OUT" | tail -1); said=$(printf '%s' "$OUT" | sed '$d' | jget 'd["detail"]')
  if [ "$rc" = "404" ] && [ "$said" = "connection not found" ]; then echo "  [8f] publisher B POST /sql-pulls from A's connection -> 404"
  else echo "  [8f] FAIL: publisher B POST /sql-pulls from A's connection -> $rc '$said' (expect 404 'connection not found')"; fail=1; fi
  n=$(curl -sS -H "Authorization: Bearer $PUBB" "$API/sql-pulls" | jget 'len(d)')
  [ "$n" = "0" ] && echo "  [8f] publisher B has no pull" || { echo "  [8f] FAIL: publisher B has ${n:-an unreadable list of} pull(s)"; fail=1; }
  rc=$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $PUBA" -H "$JSON" --data "$PULL" "$API/sql-pulls")
  case "$rc" in
    404|000|401|403) echo "  [8f] FAIL: A's own pull is refused the same way ($rc); a refusal of B would prove nothing"; fail=1 ;;
    *) echo "  [8f] control: A gets past the gate with the same request ($rc)" ;;
  esac
  rc=$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $PUBB" "$URL/all")
  [ "$rc" = "403" ] && echo "  [8c] publisher B GET /all -> 403" || { echo "  [8c] FAIL: /all for a publisher -> $rc"; fail=1; }
  # [8e] a pull of A's that exists, and a run of it: B is told there is no such thing, on every door
  LID=$(curl -sS -X POST -H "Authorization: Bearer $PUBA" -H "$JSON" \
    -d '{"display_name":"inv47 pulled table","geom_type":"none","working_srid":4326,"native_storage":false}' "$API/layers" | jget 'd.get("layer_id","")')
  PID=""; RID=""
  [ -n "$LID" ] && PID=$(psql_q "INSERT INTO platform.sql_pulls (connection_id, target_layer_id, source_schema, source_table, columns, created_by)
    VALUES ('$CID', '$LID', 'public', 'inv47', '[]'::jsonb, '$A_ID') RETURNING id")
  [ -n "$PID" ] && RID=$(psql_q "INSERT INTO platform.sql_pull_runs (pull_id, status, created_by, finished_at)
    VALUES ('$PID', 'failed', '$A_ID', now()) RETURNING id")
  if [ -z "$RID" ]; then echo "  [8e] FAIL: could not make a pull to ask about (table '${LID:-none}', pull '${PID:-none}')"; fail=1
  else
    pull_now(){ psql_q "SELECT md5((SELECT p::text FROM platform.sql_pulls p WHERE p.id = '$PID')) || (SELECT count(*) FROM platform.sql_pull_runs WHERE pull_id = '$PID')"; }
    for u in "$API/sql-pulls/$PID" "$API/sql-pull-runs/$RID"; do
      rc=$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $PUBA" "$u")
      [ "$rc" = "200" ] || { echo "  [8e] FAIL: the owner cannot read its own (${u#"$API"} -> $rc); a refusal of B would prove nothing"; fail=1; }
    done
    rc=$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $PUBA" "$URL/$CID/catalog/public/inv47")
    [ "$rc" != "404" ] && echo "  [8e] control: A reads its pull and run, and gets past the gate for the columns ($rc)" \
      || { echo "  [8e] FAIL: the owner is told 'not found' for the columns too"; fail=1; }
    was=$(pull_now)
    for leg in "GET $API/sql-pulls/$PID pull" "PUT $API/sql-pulls/$PID/schedule pull" "POST $API/sql-pulls/$PID/run pull" \
               "GET $API/sql-pull-runs/$RID run" "POST $API/sql-pull-runs/$RID/cancel run" \
               "GET $URL/$CID/catalog/public/inv47 connection" "DELETE $API/sql-pulls/$PID pull"; do
      what=${leg##* }; leg=${leg% *}; m=${leg%% *}; u=${leg#* }
      if [ "$m" = "PUT" ]; then OUT=$(curl -sS -w '\n%{http_code}' -X PUT -H "Authorization: Bearer $PUBB" -H "$JSON" --data '{"kind":"nightly","hour":3}' "$u")
      else OUT=$(curl -sS -w '\n%{http_code}' -X "$m" -H "Authorization: Bearer $PUBB" "$u"); fi
      rc=$(printf '%s' "$OUT" | tail -1); said=$(printf '%s' "$OUT" | sed '$d' | jget 'd["detail"]')
      # the words count as well: "not found or already finished" is what the OWNER of a finished run is told
      if [ "$rc" = "404" ] && [ "$said" = "$what not found" ]; then echo "  [8e] publisher B $m ${u#"$API"} -> 404"
      else echo "  [8e] FAIL: publisher B $m ${u#"$API"} -> $rc '$said' (expect 404 '$what not found')"; fail=1; fi
    done
    now=$(pull_now)
    [ -n "$was" ] && [ "$was" = "$now" ] && echo "  [8e] A's pull is as it was, with no run added" || { echo "  [8e] FAIL: A's pull changed, or could not be read"; fail=1; }
  fi
  # [8d] V111: a connection NAME is unique per owner — B reusing A's exact name must succeed (a 409 here would
  #      tell B that A has a connection by that name: existence disclosed by a constraint)
  ANAME=$(printf '%s' "$BODY" | jget 'd.get("name","")')
  OUT=$(curl -sS -w '\n%{http_code}' -X POST -H "Authorization: Bearer $PUBB" -H "$JSON" --data "$(body "$ANAME" 10.255.255.2)" "$URL")
  rc=$(printf '%s' "$OUT" | tail -1); BID=$(printf '%s' "$OUT" | sed '$d' | jget 'd.get("id","")')
  if [ "$rc" = "201" ] && [ -n "$BID" ]; then echo "  [8d] publisher B reuses A's name -> 201 (per-owner uniqueness)"
       curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $PUBB" "$URL/$BID"
  else echo "  [8d] FAIL: B reusing A's name -> $rc (expect 201; 409 discloses A's name)"; fail=1; fi
fi

# [9] the admin overview: the row with its owner, never the password
tv_mint admin || { echo "inv47: FAIL — no admin token"; exit 1; }
ADMIN="$TV_ADMIN_TOKEN"
ALL=$(curl -sS -H "Authorization: Bearer $ADMIN" "$URL/all")
case "$ALL" in *"$CID"*) echo "  [9] admin /all shows A's row (owner: $(printf '%s' "$ALL" | jget '[c for c in d if c["id"]=="'"$CID"'"][0]["ownerName"]'))" ;; *) echo "  [9] FAIL: admin /all lacks the row"; fail=1 ;; esac
case "$ALL" in *"$PW"*) echo "      FAIL: password in the admin overview"; fail=1 ;; esac

# [10] the api log since T0 never shows the password
LOG=$(docker compose logs --since "$T0" api 2>/dev/null || true)
case "$LOG" in *"$PW"*) echo "  [10] FAIL: the password appears in the api log"; fail=1 ;; *) echo "  [10] api log: password absent" ;; esac

# [11] at rest: Fernet ciphertext
if [ -n "$CID" ]; then
  CT=$(docker compose exec -T postgres psql -U talus -d talusgis -tAc "SELECT convert_from(password_ciphertext, 'UTF8') FROM platform.sql_connections WHERE id = '$CID'" 2>/dev/null | tr -d '[:space:]')
  case "$CT" in gAAAA*) echo "  [11] at rest: Fernet ciphertext" ;; *"$PW"*) echo "  [11] FAIL: plaintext at rest"; fail=1 ;; *) echo "  [11] FAIL: unexpected ciphertext shape: $(printf '%.12s' "$CT")"; fail=1 ;; esac
fi

# [12] cleanup (the ADMIN removes a user's connection — oversight)
if [ -n "$CID" ]; then
  rc=$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE -H "Authorization: Bearer $ADMIN" "$URL/$CID")
  rc2=$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE -H "Authorization: Bearer $ADMIN" "$URL/$CID")
  echo "  [12] admin DELETE -> $rc, again -> $rc2 (expect 204, 404)"
  [ "$rc" = "204" ] && [ "$rc2" = "404" ] || { echo "      FAIL"; fail=1; }
  [ "$rc" = "204" ] && CID=""
fi
if [ -n "$LID" ]; then
  rc=$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE -H "Authorization: Bearer $PUBA" "$API/layers/$LID")
  case "$rc" in 2*) LID="" ;; *) echo "      note: the pulled table's delete -> $rc (leg_cleanup tries again)" ;; esac
fi

if [ "$fail" = "0" ]; then echo "inv47: PASS"; else echo "inv47: FAIL"; fi
exit $fail
