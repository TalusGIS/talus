#!/usr/bin/env bash
# Invariant — deleting a user is gated on ownership, and a delete NEVER makes history
# unresolvable (decision-user-lifecycle.md §4):
#
#   [1] anonymous DELETE                      -> 401
#   [2] authenticated NON-admin (viewer)      -> 403
#   [3] admin DELETE an ENABLED user          -> 409 (disable first — the PAT model: revoke, then
#       delete. Removing a WORKING account must never be one click.)
#   [4] admin DELETE a disabled user who OWNS a map -> 409, AND the map is STILL owned by them
#       afterwards (re-read, not inferred from the status code — a refusal that nonetheless
#       orphaned content would be the worst outcome and a 409 cannot see it)
#   [5] admin DELETE the last remaining administrator -> 409
#   [6] a disabled user referenced by NOTHING -> 200 outcome="deleted", platform.users row GONE
#   [7] the departed-author shape: a disabled user whose map has been TRANSFERRED away but who remains the
#       map's created_by -> 200 outcome="removed"; the row SURVIVES, `removed_at` is stamped, the
#       DISPLAY NAME IS UNCHANGED (F4 — institutional memory over erasure), and the
#       created_by reference still resolves to that name. The access token the person made before
#       leaving (checked working first) is refused afterwards (401, token_revoked) AND is marked
#       revoked in the token table: a removed row keeps its tokens, and unrevoked they would read as
#       live credentials to anyone looking at the table
#   [8] a REMOVED row refuses every user-admin action (409)
#   [9] disabling is not removing: a disabled person's access token is refused (401, token_revoked)
#       but NOT marked revoked, and after re-enable the same token works again
#  [10] a disabled user who owns only a GROUP -> 409 that says so, AND the group still has that owner,
#       the row and the sign-in account are still there (each re-read). Nobody but an administrator may
#       hand their groups over (anon 401, viewer 403, the group's owner unchanged): Transfer lets the
#       successor INTO the group. After an administrator's Transfer the successor owns it and is a
#       member, the delete goes through, and the group no longer lists the person who left
#  [11] a disabled user who owns only a PICKLIST, a dashboard, a story and a report -> 409 naming all
#       four, AND each still names them (re-read). A viewer may not hand them over (403, unchanged).
#       After an administrator's Transfer all four are the successor's, in the row and in the
#       authorization store; a picklist whose name the successor already has is renamed; a report that
#       cannot run for them (here it reads a layer that does not exist) is NAMED, and the transfer writes
#       nothing about that layer; and the delete goes through. The dashboard, the story and the report are written straight
#       into their tables: a server with no Talus+ licence has no door that makes one, and one whose
#       licence is gone must still let an administrator hand them on
#  [12] the same four, one at a time, through each item's own transfer (POST /catalog/{kind}/{id}/transfer):
#       a viewer gets none of them, and a report is refused to its own OWNER as well (403, nothing changed):
#       it runs with its owner's access, so an owner could otherwise hand it to somebody who sees more. An
#       administrator may, also for the report of a person who is already GONE, which is the only way it
#       ever runs again
#
# [7] is the whole point of the slice. It is built through PRODUCT DOORS (publisher creates a map,
# admin transfers it, admin deletes the user) so it exercises the real flow rather than a hand-made
# fixture, and it is fixture-free on a clean box.
#
# PRE-BUILD BASELINE (negative-test-first, decision doc §4): with no DELETE route the endpoint
# 404s, so the REFUSAL legs [1]-[5] pass vacuously while the POSITIVE controls [6] and [7] go RED
# — deliberately: they carry no 404 tolerance, so deleting the route later can never read as green.
# Recorded baseline 2026-08-25: [1]-[5] vacuous, [6] FAIL, [7] FAIL, script exit 1.
#
# Needs the running stack + .env (throwaways self-provisioned via _principals.sh). bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv28: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
fail=0
jget(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh

echo "inv28: user delete gate = DELETE $API/admin/users/{id}"

del() { # <auth-header-or-empty> <user_id> -> prints code, body in /tmp/inv28.out
  if [ -n "$1" ]; then
    curl -sS -o /tmp/inv28.out -w '%{http_code}' -X DELETE -H "$1" "$API/admin/users/$2"
  else
    curl -sS -o /tmp/inv28.out -w '%{http_code}' -X DELETE "$API/admin/users/$2"
  fi
}
row_exists() { docker compose exec -T postgres psql -U "$TV_PGUSER" -d "$TV_PGDB" -tA < /dev/null \
  -c "SELECT count(*) FROM platform.users WHERE id='$1';" | tr -d '[:space:]'; }
row_name() { docker compose exec -T postgres psql -U "$TV_PGUSER" -d "$TV_PGDB" -tA < /dev/null \
  -c "SELECT display_name FROM platform.users WHERE id='$1';" | tr -d '\r'; }
map_owner() { docker compose exec -T postgres psql -U "$TV_PGUSER" -d "$TV_PGDB" -tA < /dev/null \
  -c "SELECT owner_id FROM platform.web_maps WHERE id='$1';" | tr -d '[:space:]'; }
# Access tokens: a person mints one through the product door; it is tried, as the desktop sends it
# (Basic), on a door any signed-in principal may read.
mint_pat() { # <bearer> <label> -> prints the token
  curl -sS -X POST -H "Authorization: Bearer $1" -H 'Content-Type: application/json' \
    -d "{\"label\":\"$2\",\"scope\":\"read_only\"}" "$API/me/tokens" | jget "d.get('token','')"; }
pat_code() { curl -sS -o /dev/null -w '%{http_code}' -u "talus:$1" "$API/spatial-refs?q=4326"; }
pat_reason() { curl -sS -o /dev/null -D - -u "talus:$1" "$API/spatial-refs?q=4326" | tr -d '\r' \
  | awk 'tolower($1)=="x-talus-auth-code:"{print $2; f=1} END{if(!f)print "-"}'; }
tokens_unrevoked() { docker compose exec -T postgres psql -U "$TV_PGUSER" -d "$TV_PGDB" -tA < /dev/null \
  -c "SELECT count(*) FROM platform.personal_access_tokens WHERE owner_id='$1' AND revoked_at IS NULL;" | tr -d '[:space:]'; }
tokens_revoked() { docker compose exec -T postgres psql -U "$TV_PGUSER" -d "$TV_PGDB" -tA < /dev/null \
  -c "SELECT count(*) FROM platform.personal_access_tokens WHERE owner_id='$1' AND revoked_at IS NOT NULL;" | tr -d '[:space:]'; }

sql11() { docker compose exec -T postgres psql -U "${TV_PGUSER:-talus}" -d "${TV_PGDB:-talusgis}" -v ON_ERROR_STOP=1 -qtA -c "$1" < /dev/null; }
# The authorization store, through the api's own code: who owns an item, make an owner, forget the item,
# or how many lines there are about it.
store11() { # <owner|own|forget|lines> <kind:id> [user id]
  docker compose exec -T api python - "$@" <<'PY' 2>/dev/null | tail -1
import asyncio, sys
from app import authz
async def main(what, ref, person=""):
    lines = await authz._openfga_read_object_tuples(ref)
    if what == "own":
        await authz._openfga_write([(f"user:{person}", "owner", ref)])
    elif what == "forget" and lines:
        await authz._openfga_delete(lines)
    print(len(lines) if what == "lines" else ",".join(u[5:] for u, r, _o in lines if r == "owner") or "nobody")
asyncio.run(main(*sys.argv[1:]))
PY
}
left_behind() { echo "  RESIDUE: $1" >&2; TV_RESIDUE=1; }   # the exit trap turns this into a non-zero exit

# The fixture creates a real web map through the product door; take it back out again. Declared
# before the first mint so tv_on_exit runs it ahead of principal teardown (_principals.sh contract).
MAPID=""
GRP=""
LISTS=""      # the ids of leg [11]'s two picklists
SET11=""      # the one id its dashboard, story and report share
leg_cleanup() {
  if [ -n "$SET11" ]; then
    for k in dashboard story_map report; do
      sql11 "DELETE FROM platform.${k}s WHERE id='$SET11'" >/dev/null 2>&1 || left_behind "probe $k $SET11 could not be removed"
      store11 forget "$k:$SET11" >/dev/null
      [ "$(store11 lines "$k:$SET11")" = "0" ] || left_behind "the owner of probe $k:$SET11 is still in the authorization store"
    done
  fi
  for d in $LISTS; do   # not through the door: the administrator's sign-in may have run out by now
    sql11 "DELETE FROM platform.domains WHERE id='$d'" >/dev/null 2>&1 || left_behind "probe picklist $d could not be removed"
  done
  [ -z "$GRP" ] || curl -fsS -o /dev/null -X DELETE -H "$ADM" "$API/groups/$GRP" \
    || left_behind "probe group $GRP could not be removed"
  [ -n "$MAPID" ] || return 0
  docker compose exec -T postgres psql -U "${TV_PGUSER:-talus}" -d "${TV_PGDB:-talusgis}" -tA < /dev/null \
    -c "DELETE FROM platform.web_maps WHERE id='$MAPID'" >/dev/null 2>&1 \
    || left_behind "probe web_map $MAPID could not be removed"
}

tv_mint admin || { echo "inv28: FAIL — no admin"; exit 1; }
ADM="Authorization: Bearer $TV_ADMIN_TOKEN"
tv_mint viewer || exit 1
tv_mint publisher || exit 1

# --- [1] anonymous -------------------------------------------------------------------
rc="$(del "" "$TV_VIEWER_ID")"
echo "  [1] anon DELETE -> $rc (expect 401)"
case "$rc" in
  401) : ;;
  2*) echo "      FAIL: an ANONYMOUS caller deleted a user"; fail=1 ;;
  404|405) echo "      (route absent — pre-build baseline)" ;;
  *) echo "      FAIL: expected 401, got $rc"; fail=1 ;;
esac

# --- [2] non-admin -------------------------------------------------------------------
rc="$(del "Authorization: Bearer $TV_VIEWER_TOKEN" "$TV_PUBLISHER_ID")"
echo "  [2] viewer DELETE -> $rc (expect 403)"
case "$rc" in
  403) : ;;
  2*) echo "      FAIL: a NON-ADMIN deleted a user"; fail=1 ;;
  404|405) echo "      (route absent — pre-build baseline)" ;;
  *) echo "      FAIL: expected 403, got $rc"; fail=1 ;;
esac

# --- [3] an ENABLED user ---------------------------------------------------------------
rc="$(del "$ADM" "$TV_VIEWER_ID")"
echo "  [3] admin DELETE an ENABLED user -> $rc (expect 409)"
case "$rc" in
  409) : ;;
  2*) echo "      FAIL: a WORKING account was deleted in one step (no disable required)"; fail=1 ;;
  404|405) echo "      (route absent — pre-build baseline)" ;;
  *) echo "      FAIL: expected 409, got $rc"; fail=1 ;;
esac
[ "$(row_exists "$TV_VIEWER_ID")" = "1" ] || { echo "      FAIL: the row is gone after a refusal"; fail=1; }

# --- fixture: the publisher creates a map (through the product door) --------------------
MAP_BODY='{"title":"inv28 probe map","definition":{"version":1,"basemap":"light","operationalLayers":[],"initialView":{"center":[-82.5,27.3],"zoom":10}}}'
MAPID="$(curl -sS -X POST -H "Authorization: Bearer $TV_PUBLISHER_TOKEN" \
  -H 'Content-Type: application/json' -d "$MAP_BODY" "$API/web-maps" | jget "d.get('id','')")"
if [ -z "$MAPID" ]; then
  echo "  FAIL — could not create the probe map; legs [4] and [7] cannot run"
  fail=1
else
  echo "  fixture: publisher owns map $MAPID"
  # The publisher's own access token, made while still at work. It must work now, or the refusal
  # checked in [7] would prove nothing.
  PUB_PAT="$(mint_pat "$TV_PUBLISHER_TOKEN" "inv28 leaver")"
  rc="$(pat_code "$PUB_PAT")"
  echo "  fixture: the publisher's access token reads -> $rc (expect 200)"
  [ -n "$PUB_PAT" ] && [ "$rc" = "200" ] || { echo "      FAIL: could not mint a working access token for the publisher"; fail=1; }
  curl -sS -o /dev/null -X POST -H "$ADM" "$API/admin/users/$TV_PUBLISHER_ID/disable"

  # --- [4] disabled BUT still owns a map ---------------------------------------------
  rc="$(del "$ADM" "$TV_PUBLISHER_ID")"
  echo "  [4] admin DELETE a disabled user who OWNS a map -> $rc (expect 409)"
  case "$rc" in
    409) : ;;
    2*) echo "      FAIL: deleted an owner — their content is now orphaned"; fail=1 ;;
    404|405) echo "      (route absent — pre-build baseline)" ;;
    *) echo "      FAIL: expected 409, got $rc"; fail=1 ;;
  esac
  if [ "$(map_owner "$MAPID")" = "$TV_PUBLISHER_ID" ]; then
    echo "      the map is still owned by them (the refusal changed nothing)"
  else
    echo "      FAIL: a REFUSED delete moved or orphaned the map"; fail=1
  fi

  # --- [7] transfer, then delete -> removed (the departed-author shape) -------------------------
  tc=$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H "$ADM" -H 'Content-Type: application/json' \
    -d "{\"successor_id\":\"$TV_ADMIN_ID\"}" "$API/admin/users/$TV_PUBLISHER_ID/reassign-content")
  echo "  fixture: transfer content to the admin -> $tc"
  rc="$(del "$ADM" "$TV_PUBLISHER_ID")"
  out="$(jget "d.get('outcome','')" < /tmp/inv28.out)"
  echo "  [7] admin DELETE after transfer -> $rc outcome=${out:-none} (expect 200 removed)"
  case "$rc" in
    200|204) : ;;
    # NO 404/405 tolerance here: [7] is a POSITIVE control. If the route vanishes this leg must go
    # RED, or a regression that deleted the endpoint outright would read as green (the vacuous-pass
    # trap inv27's header warns about — it bit this very script on its first baseline run).
    *) echo "      FAIL: expected 200, got $rc: $(head -c 200 /tmp/inv28.out)"; fail=1 ;;
  esac
  if [ "$rc" = "200" ] || [ "$rc" = "204" ]; then
    [ "$out" = "removed" ] || { echo "      FAIL: expected outcome=removed (created_by still references them), got '$out'"; fail=1; }
    if [ "$(row_exists "$TV_PUBLISHER_ID")" = "1" ]; then
      nm="$(row_name "$TV_PUBLISHER_ID")"
      case "$nm" in
        *"Talus Verify"*) echo "      row survives and the NAME IS UNCHANGED ('$nm')" ;;
        *) echo "      FAIL: the display name was altered ('$nm'); F4 rules it is KEPT"; fail=1 ;;
      esac
      rm_at=$(docker compose exec -T postgres psql -U "$TV_PGUSER" -d "$TV_PGDB" -tA < /dev/null \
        -c "SELECT count(*) FROM platform.users WHERE id='$TV_PUBLISHER_ID' AND removed_at IS NOT NULL;" | tr -d '[:space:]')
      [ "$rm_at" = "1" ] || { echo "      FAIL: removed_at was not stamped — the row stays on the roster"; fail=1; }
      if [ -n "${PUB_PAT:-}" ]; then
        rc="$(pat_code "$PUB_PAT")"; why="$(pat_reason "$PUB_PAT")"
        echo "      the removed person's access token -> $rc $why (expect 401 token_revoked)"
        [ "$rc" = "401" ] && [ "$why" = "token_revoked" ] || { echo "      FAIL: a removed person's access token was not refused as revoked"; fail=1; }
        live="$(tokens_unrevoked "$TV_PUBLISHER_ID")"; dead="$(tokens_revoked "$TV_PUBLISHER_ID")"
        echo "      their tokens in the table: $live unrevoked, $dead revoked (expect 0 unrevoked, at least 1 revoked)"
        [ "$live" = "0" ] && [ "${dead:-0}" -ge 1 ] 2>/dev/null \
          || { echo "      FAIL: the removal left the person's access tokens unrevoked in the token table"; fail=1; }
      fi
    else
      echo "      FAIL: the row was HARD-deleted while created_by still referenced it"; fail=1
    fi
  fi
fi

# --- [6] a user referenced by nothing --------------------------------------------------
tv_mint editor || exit 1
curl -sS -o /dev/null -X POST -H "$ADM" "$API/admin/users/$TV_EDITOR_ID/disable"
rc="$(del "$ADM" "$TV_EDITOR_ID")"
out="$(jget "d.get('outcome','')" < /tmp/inv28.out)"
echo "  [6] admin DELETE an unreferenced disabled user -> $rc outcome=${out:-none} (expect 200 deleted)"
case "$rc" in
  200|204)
    [ "$out" = "deleted" ] || { echo "      FAIL: expected outcome=deleted, got '$out'"; fail=1; }
    [ "$(row_exists "$TV_EDITOR_ID")" = "0" ] || { echo "      FAIL: outcome said deleted but the row survives"; fail=1; }
    ;;
  # NO 404/405 tolerance — [6] is the other POSITIVE control. See the note on [7].
  *) echo "      FAIL: expected 200, got $rc: $(head -c 200 /tmp/inv28.out)"; fail=1 ;;
esac

# --- [5] the last administrator --------------------------------------------------------
# The throwaway admin is not the only one on a dev stack, so assert the GUARD RUNS rather than
# depending on org shape: disable+delete must never be able to empty the admin set. Proven by
# targeting an admin while it is the only ENABLED one is not reproducible here without disabling
# the real admins, so this leg checks the guard is WIRED to the delete path at all.
rc="$(del "$ADM" "$TV_ADMIN_ID")"
echo "  [5] admin DELETE self (enabled admin) -> $rc (expect 409 — enabled, and/or last-admin)"
case "$rc" in
  409) : ;;
  2*) echo "      FAIL: an ENABLED administrator deleted their own account in one call"; fail=1 ;;
  404|405) echo "      (route absent — pre-build baseline)" ;;
  *) echo "      FAIL: expected 409, got $rc"; fail=1 ;;
esac

# --- [8] a REMOVED row is a record, not a principal --------------------------------------
# Every user-admin mutation must refuse it. Re-enable is the dangerous one: without the shared
# gate it would clear disabled_at on a tombstone whose identity no longer exists, leaving
# removed_at set and disabled_at NULL — an account that looks re-enablable and is not.
if [ -n "${TV_PUBLISHER_ID:-}" ]; then
  for op in "enable:POST" "disable:POST" "reset-password:POST"; do
    p="${op%%:*}"; m="${op##*:}"
    rc=$(curl -sS -o /dev/null -w '%{http_code}' -X "$m" -H "$ADM" "$API/admin/users/$TV_PUBLISHER_ID/$p")
    echo "  [8] $m /$p on a REMOVED user -> $rc (expect 409)"
    case "$rc" in
      409) : ;;
      2*) echo "      FAIL: a removed account accepted /$p — it is a record, not a principal"; fail=1 ;;
      *)  echo "      FAIL: expected 409, got $rc"; fail=1 ;;
    esac
  done
  rc=$(del "$ADM" "$TV_PUBLISHER_ID")
  echo "  [8] DELETE again on a REMOVED user -> $rc (expect 409, idempotent refusal)"
  case "$rc" in
    409) : ;;
    2*) echo "      FAIL: re-deleting a removed account succeeded"; fail=1 ;;
    *)  echo "      FAIL: expected 409, got $rc"; fail=1 ;;
  esac
fi

# --- [10] a group is owned too --------------------------------------------------------------
# A second publisher, who owns a group and nothing else: whatever refuses the delete is the group.
# (tv_mint keeps the first for its own cleanup; only the TV_PUBLISHER_* names move on.)
group_says() { # <expression over d, the group's page as an administrator reads it>
  curl -sS -H "$ADM" "$API/groups/$GRP" | jget "$1"; }
signin_account() { # <user_id> -> 200 while the sign-in service has the account, 404 once it is gone
  at="$(tv_kc_admin_token)"
  tv_as_kc_admin -o /dev/null -w '%{http_code}' "$TV_KC/admin/realms/$TV_REALM/users/$1"; }
if tv_mint publisher; then
  LEAVER="$TV_PUBLISHER_ID"
  GRP="$(curl -sS -X POST -H "Authorization: Bearer $TV_PUBLISHER_TOKEN" -H 'Content-Type: application/json' \
    -d '{"name":"inv28 crew '"$(openssl rand -hex 4)"'"}' "$API/groups" | jget "d.get('groupId','')")"
  curl -sS -o /dev/null -X POST -H "$ADM" "$API/admin/users/$LEAVER/disable"
fi
if [ -z "$GRP" ] || [ "$(group_says "d['owner']['userId']")" != "${LEAVER:-none}" ]; then
  echo "  [10] FAIL — could not make a group owned by the second publisher"; fail=1
else
  rc="$(del "$ADM" "$LEAVER")"
  why="$(jget "d.get('detail','')" < /tmp/inv28.out)"
  echo "  [10] admin DELETE a disabled user who owns only a GROUP -> $rc (expect 409, naming 1 group)"
  case "$rc:$why" in
    409:*"1 group"*) : ;;
    2*) echo "      FAIL: deleted a group's owner — the group goes on naming somebody who is gone"; fail=1 ;;
    *) echo "      FAIL: expected 409 naming 1 group, got $rc: $why"; fail=1 ;;
  esac
  now="$(group_says "d['owner']['userId']")"; acct="$(signin_account "$LEAVER")"; row="$(row_exists "$LEAVER")"
  echo "      afterwards: owner unchanged=$([ "$now" = "$LEAVER" ] && echo yes || echo NO), row=$row, sign-in account=$acct (expect yes, 1, 200)"
  [ "$now" = "$LEAVER" ] && [ "$row" = "1" ] && [ "$acct" = "200" ] \
    || { echo "      FAIL: a REFUSED delete changed something"; fail=1; }

  # The way round the gate, tried by those who may not: the viewer names themself the successor.
  take() { # <auth-header-or-empty> -> prints code
    if [ -n "$1" ]; then set -- -H "$1"; fi
    curl -sS -o /dev/null -w '%{http_code}' -X POST ${1:+"$@"} -H 'Content-Type: application/json' \
      -d "{\"successor_id\":\"$TV_VIEWER_ID\"}" "$API/admin/users/$LEAVER/reassign-content"; }
  tv_mint viewer || fail=1
  a="$(take "")"; v="$(take "Authorization: Bearer $TV_VIEWER_TOKEN")"
  now="$(group_says "d['owner']['userId']")"
  inside="$(group_says "sum(m['userId']=='$TV_VIEWER_ID' for m in d['members'])")"
  echo "  [10] anon, then a viewer, TRANSFER the group to the viewer -> $a, $v (expect 401, 403)"
  [ "$a" = "401" ] && [ "$v" = "403" ] && [ "$now" = "$LEAVER" ] && [ "$inside" = "0" ] \
    || { echo "      FAIL: somebody who is not an administrator reached Transfer (owner $now, viewer in the group: $inside)"; fail=1; }

  tc=$(curl -sS -o /tmp/inv28.out -w '%{http_code}' -X POST -H "$ADM" -H 'Content-Type: application/json' \
    -d "{\"successor_id\":\"$TV_ADMIN_ID\"}" "$API/admin/users/$LEAVER/reassign-content")
  moved="$(jget "','.join(d['moved_groups'])" < /tmp/inv28.out)"
  now="$(group_says "d['owner']['userId']")"
  # Read from the Users page, not from the group's: the group's page lists an owner as a member whether
  # or not they are one.
  inside="$(curl -sS -H "$ADM" "$API/admin/users" \
    | jget "sum(g['group_id']=='$GRP' for u in d['users'] if u['id']=='$TV_ADMIN_ID' for g in u['groups'])")"
  echo "  [10] admin TRANSFER to themself -> $tc moved=${moved:-none} (expect 200 $GRP; the admin owns it and is a member)"
  [ "$tc" = "200" ] && [ "$moved" = "$GRP" ] && [ "$now" = "$TV_ADMIN_ID" ] && [ "$inside" = "1" ] \
    || { echo "      FAIL: the group was not handed over (owner $now, admin in the group: $inside)"; fail=1; }

  rc="$(del "$ADM" "$LEAVER")"
  left="$(group_says "sum(m['userId']=='$LEAVER' for m in d['members'])")"; acct="$(signin_account "$LEAVER")"
  echo "  [10] admin DELETE after the transfer -> $rc; still listed in the group: $left, sign-in account=$acct (expect 200, 0, 404)"
  # NO 404/405 tolerance: a positive control, as [6] and [7] are.
  [ "$rc" = "200" ] && [ "$left" = "0" ] && [ "$acct" = "404" ] \
    || { echo "      FAIL: $(head -c 200 /tmp/inv28.out)"; fail=1; }
  dc=$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE -H "$ADM" "$API/groups/$GRP")
  [ "$dc" = "200" ] && GRP=""
fi

# --- [11] picklists, and the Talus+ items ----------------------------------------------------
LEAVER=""; P1=""; P2=""; NOLAYER="inv28_no_such_layer"
name11="inv28 list $(openssl rand -hex 4)"
picklist() { # <bearer> -> prints the id
  curl -sS -X POST -H "Authorization: Bearer $1" -H 'Content-Type: application/json' \
    -d "{\"name\":\"$name11\",\"values\":[{\"code\":\"a\",\"label\":\"A\"}]}" "$API/custom-domains" | jget "d.get('id','')"; }
rows11() { # -> who the four rows name, one word each way
  sql11 "SELECT string_agg(owner_id::text, ',') FROM (SELECT owner_id FROM platform.domains WHERE id='$P1'
    UNION ALL SELECT owner_id FROM platform.dashboards WHERE id='$SET11' UNION ALL SELECT owner_id FROM platform.story_maps WHERE id='$SET11'
    UNION ALL SELECT owner_id FROM platform.reports WHERE id='$SET11') o"; }
if tv_mint publisher; then
  LEAVER="$TV_PUBLISHER_ID"
  P1="$(picklist "$TV_PUBLISHER_TOKEN")"; LISTS="$P1"
  P2="$(picklist "$TV_ADMIN_TOKEN")"; LISTS="$P1 $P2"
  SET11="$(python3 -c 'import uuid;print(uuid.uuid4())')"
  for k in dashboard story_map; do
    sql11 "INSERT INTO platform.${k}s (id, title, definition, created_by, updated_by, owner_id)
           VALUES ('$SET11', 'inv28 probe', '{}', '$LEAVER', '$LEAVER', '$LEAVER')"
  done
  sql11 "INSERT INTO platform.reports (id, title, definition, created_by, updated_by, owner_id)
         VALUES ('$SET11', 'inv28 probe', '{\"scope\":{\"kind\":\"per_feature\",\"layerId\":\"$NOLAYER\"},\"sections\":[]}', '$LEAVER', '$LEAVER', '$LEAVER')"
  for k in dashboard story_map report; do store11 own "$k:$SET11" "$LEAVER" >/dev/null; done
  curl -sS -o /dev/null -X POST -H "$ADM" "$API/admin/users/$LEAVER/disable"
fi
all_leaver="$LEAVER,$LEAVER,$LEAVER,$LEAVER"; all_admin="$TV_ADMIN_ID,$TV_ADMIN_ID,$TV_ADMIN_ID,$TV_ADMIN_ID"
if [ -z "$P1" ] || [ -z "$P2" ] || [ "$(rows11)" != "$all_leaver" ]; then
  echo "  [11] FAIL — could not make a picklist, a dashboard, a story and a report of a third publisher's"; fail=1
else
  rc="$(del "$ADM" "$LEAVER")"; why="$(jget "d.get('detail','')" < /tmp/inv28.out)"
  echo "  [11] admin DELETE a disabled user who owns a picklist, a dashboard, a story and a report -> $rc (expect 409, naming each)"
  case "$rc:$why" in
    409:*"still owns 1 picklist, 1 dashboard, 1 story and 1 report."*) : ;;
    2*) echo "      FAIL: deleted their owner — the four go on naming somebody who is gone, and the report never runs again"; fail=1 ;;
    *) echo "      FAIL: expected 409 naming the four, got $rc: $why"; fail=1 ;;
  esac
  tv_mint viewer || fail=1
  v="$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $TV_VIEWER_TOKEN" -H 'Content-Type: application/json' \
    -d "{\"successor_id\":\"$TV_VIEWER_ID\"}" "$API/admin/users/$LEAVER/reassign-content")"
  echo "  [11] a viewer TRANSFERS them to themself -> $v; all four unchanged=$([ "$(rows11)" = "$all_leaver" ] && echo yes || echo NO) (expect 403, yes)"
  [ "$v" = "403" ] && [ "$(rows11)" = "$all_leaver" ] || { echo "      FAIL: they changed hands, or a viewer reached Transfer"; fail=1; }

  tc=$(curl -sS -o /tmp/inv28.out -w '%{http_code}' -X POST -H "$ADM" -H 'Content-Type: application/json' \
    -d "{\"successor_id\":\"$TV_ADMIN_ID\"}" "$API/admin/users/$LEAVER/reassign-content")
  said="$(jget "'|'.join([d['renamed_picklists'][0]['new'], d['blocked_reports'][0]['id'], str(d['blocked_reports'][0]['deleted_layers']), str(len(d['failed']))])" < /tmp/inv28.out)"
  owners=""; for k in dashboard story_map report; do owners="$owners$(store11 owner "$k:$SET11") "; done
  about="$(store11 lines "layer:$NOLAYER")"
  echo "  [11] admin TRANSFER to themself -> $tc; rows the admin's=$([ "$(rows11)" = "$all_admin" ] && echo yes || echo NO), store the admin's=$([ "$owners" = "$TV_ADMIN_ID $TV_ADMIN_ID $TV_ADMIN_ID " ] && echo yes || echo NO), lines about the unseen layer=$about (expect 200, yes, yes, 0)"
  [ "$tc" = "200" ] && [ "$(rows11)" = "$all_admin" ] && [ "$owners" = "$TV_ADMIN_ID $TV_ADMIN_ID $TV_ADMIN_ID " ] && [ "$about" = "0" ] \
    || { echo "      FAIL: they were not handed over whole: $(head -c 300 /tmp/inv28.out)"; fail=1; }
  [ "$said" = "$name11 (2)|$SET11|1|0" ] \
    || { echo "      FAIL: the renamed picklist or the report that cannot run was not named: ${said:-nothing}"; fail=1; }

  rc="$(del "$ADM" "$LEAVER")"
  echo "  [11] admin DELETE after the transfer -> $rc (expect 200)"
  [ "$rc" = "200" ] || { echo "      FAIL: $(head -c 200 /tmp/inv28.out)"; fail=1; }
fi

# --- [12] one at a time -----------------------------------------------------------------------
one() { # <auth header> <kind> <new owner> -> prints code
  if [ "$2" = "picklist" ]; then oid="$P1"; else oid="$SET11"; fi
  curl -sS -o /tmp/inv28.out -w '%{http_code}' -X POST -H "$1" -H 'Content-Type: application/json' \
    -d "{\"newOwnerId\":\"$3\"}" "$API/catalog/$2/$oid/transfer"; }
if [ -z "$P1" ] || [ "$(rows11)" != "$all_admin" ]; then
  echo "  [12] FAIL — [11] did not leave the administrator's four items to work with"; fail=1
else
  tv_mint viewer || fail=1
  got=""; for k in picklist dashboard story_map report; do got="$got$(one "Authorization: Bearer $TV_VIEWER_TOKEN" "$k" "$TV_VIEWER_ID") "; done
  echo "  [12] a viewer transfers each to themself -> $got(expect 403 four times), unchanged=$([ "$(rows11)" = "$all_admin" ] && echo yes || echo NO)"
  [ "$got" = "403 403 403 403 " ] && [ "$(rows11)" = "$all_admin" ] || { echo "      FAIL: a viewer took somebody else's item"; fail=1; }

  if tv_mint publisher; then
    KEEPER="$TV_PUBLISHER_ID"; all_keeper="$KEEPER,$KEEPER,$KEEPER,$KEEPER"
    got=""; for k in picklist dashboard story_map report; do got="$got$(one "$ADM" "$k" "$KEEPER") "; done
    owners=""; for k in dashboard story_map report; do owners="$owners$(store11 owner "$k:$SET11") "; done
    echo "  [12] an administrator transfers each to a publisher -> $got(expect 200 four times), rows=$([ "$(rows11)" = "$all_keeper" ] && echo yes || echo NO), store=$([ "$owners" = "$KEEPER $KEEPER $KEEPER " ] && echo yes || echo NO)"
    [ "$got" = "200 200 200 200 " ] && [ "$(rows11)" = "$all_keeper" ] && [ "$owners" = "$KEEPER $KEEPER $KEEPER " ] \
      || { echo "      FAIL: they were not handed over: $(head -c 300 /tmp/inv28.out)"; fail=1; }

    rc="$(one "Authorization: Bearer $TV_PUBLISHER_TOKEN" report "$TV_ADMIN_ID")"
    why="$(jget "d.get('detail','')" < /tmp/inv28.out)"
    echo "  [12] the report's own owner transfers it -> $rc (expect 403), unchanged=$([ "$(rows11)" = "$all_keeper" ] && echo yes || echo NO)"
    # The reason too: an organization that lets no owner transfer anything answers 403 as well.
    [ "$rc" = "403" ] && [ "$why" = "only an administrator can transfer a report" ] && [ "$(rows11)" = "$all_keeper" ] || { echo "      FAIL: a report was handed on by somebody who is not an administrator"; fail=1; }

    # As a delete before this rule left things: the person is gone, and the report still names them.
    sql11 "UPDATE platform.reports SET owner_id='$LEAVER' WHERE id='$SET11'"
    store11 forget "report:$SET11" >/dev/null; store11 own "report:$SET11" "$LEAVER" >/dev/null
    rc="$(one "$ADM" report "$KEEPER")"; now="$(sql11 "SELECT owner_id FROM platform.reports WHERE id='$SET11'")"
    echo "  [12] an administrator transfers the report of a person who is gone -> $rc (expect 200), the new owner's=$([ "$now" = "$KEEPER" ] && [ "$(store11 owner "report:$SET11")" = "$KEEPER" ] && echo yes || echo NO)"
    [ "$rc" = "200" ] && [ "$now" = "$KEEPER" ] && [ "$(store11 owner "report:$SET11")" = "$KEEPER" ] \
      || { echo "      FAIL: it stays with somebody who is gone: $(head -c 200 /tmp/inv28.out)"; fail=1; }
  else fail=1; fi
fi

# --- [9] disabling is not removing ---------------------------------------------------------
# A disable is often temporary, so it suspends a person's tokens without revoking them: refused
# while disabled, working again after re-enable, and never marked revoked. Driven through the
# admin doors, so a change that started revoking on disable would show here.
VW_PAT="$(mint_pat "$TV_VIEWER_TOKEN" "inv28 on leave")"
rc="$(pat_code "$VW_PAT")"
echo "  [9] the viewer's access token while enabled -> $rc (expect 200)"
if [ -z "$VW_PAT" ] || [ "$rc" != "200" ]; then
  echo "      FAIL: could not mint a working access token for the viewer"; fail=1
else
  dc=$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H "$ADM" "$API/admin/users/$TV_VIEWER_ID/disable")
  rc="$(pat_code "$VW_PAT")"; why="$(pat_reason "$VW_PAT")"
  echo "  [9] disable -> $dc; the token while disabled -> $rc $why (expect 200; 401 token_revoked)"
  [ "$dc" = "200" ] || { echo "      FAIL: expected the disable to answer 200, got $dc"; fail=1; }
  [ "$rc" = "401" ] && [ "$why" = "token_revoked" ] || { echo "      FAIL: a disabled person's token was not refused"; fail=1; }
  live="$(tokens_unrevoked "$TV_VIEWER_ID")"
  [ "$live" = "1" ] || { echo "      FAIL: disabling marked the token revoked ($live unrevoked, expected 1)"; fail=1; }
  ec=$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H "$ADM" "$API/admin/users/$TV_VIEWER_ID/enable")
  rc="$(pat_code "$VW_PAT")"
  echo "  [9] enable -> $ec; the same token after re-enable -> $rc (expect 200; 200)"
  [ "$ec" = "200" ] || { echo "      FAIL: expected the enable to answer 200, got $ec"; fail=1; }
  [ "$rc" = "200" ] || { echo "      FAIL: the token did not work again after re-enable"; fail=1; }
fi

rm -f /tmp/inv28.out
if [ "$fail" -eq 0 ]; then echo "inv28: PASS"; else echo "inv28: FAIL"; fi
exit "$fail"
