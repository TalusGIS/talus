#!/usr/bin/env bash
# Invariant (Talus Field, related records) — related tables in a field pack.
# A pack carries, beside each layer, the rows of its related tables (a hydrant's inspections) and the relates
# that name them. A table rides as an ordinary manifest entry, so the per-person gates of the download doors
# and the device token must cover it: a crew member who can view the layer but not its table gets nothing of
# the table — no entry, no relate naming it, no file, no token scope — and writing a related row needs edit
# on the table itself.
#
# Fixtures: a throwaway publisher (OWNER) makes a point layer LA (field asset_no, one feature "H-1"), a table
# TB (fields hydrant_ref, result; rows for "H-1" and "H-2"), the relate LA.asset_no -> TB.hydrant_ref
# "Inspections", a Field-ready map M1 with LA, and a pack P1. A crew group holds a throwaway data-editor
# (ED: may edit what is shared to it) and a throwaway viewer (VW: may only view). M1 and LA are shared to the
# group; TB is not, until leg 3.
# Legs:
#   1. owner manifest: LA carries one relate to TB; TB is an entry with geomType none and ONE row (the "H-2"
#      row belongs to no packed feature and is not carried)
#   2. ED (layer yes, table no): manifest has one entry; no relate; neither TB's id nor the relate's name
#      anywhere in it; TB's file 403; ED's device token has layerIds [LA]; that token POSTing a row to TB 403
#   3. TB shared to the group: ED's manifest carries TB and the relate; TB's file 200 with the manifest's
#      sha256; a new device token covers TB; it POSTs a related row -> 201 with the row's version, a replay
#      answers the same id and version, and an edit with that version -> 200
#   4. VW (view, no edit): VW's device token POSTing a row to TB -> 403
#   4b. the table but not its layer (LA unshared, TB still shared): ED reads TB at its own door (200), yet the
#      manifest lists neither LA nor TB, TB's file 403, and a device token is refused (409, nothing to sync),
#      because which rows the pack holds follows LA's keys
#   5. anon manifest / file -> 401 · forged alg:none -> 401
#
# Deny rule: any 2xx on a leg that expects a refusal, or the table's id or name in ED's leg-2 manifest = FAIL.
# Requires paid.field and a basemap archive (SKIP otherwise). bash 3.2-safe; -sS curl; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv68: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
FORGED='eyJhbGciOiJub25lIn0.eyJzdWIiOiJoYWNrZXIifQ.'
fail=0
# shellcheck disable=SC1091
. scripts/verify-invariants/_paid.sh
tv_paid_mode field inv68
if [ "$TV_PAID_MODE" = unlicensed ]; then
  echo "inv68: SKIP — field is not licensed on this box: no pack can be built (inv40 proves the doors shut)"; exit 3
fi

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh
tv_mint publisher || { echo "inv68: FAIL — no owner token"; exit 1; }
OWNER="$TV_PUBLISHER_TOKEN"
tv_mint editor || { echo "inv68: FAIL — no editor token"; exit 1; }
ED="$TV_EDITOR_TOKEN"
tv_mint viewer || { echo "inv68: FAIL — no viewer token"; exit 1; }
VW="$TV_VIEWER_TOKEN"
JSON='Content-Type: application/json'
code() { curl -sS -o /dev/null -w '%{http_code}' "$@"; }
jget() { python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
leg() { if [ "$2" = "$3" ]; then echo "  PASS $1 ($3)"; else echo "  FAIL $1 (expected $2, got $3)"; fail=1; fi; }

LA=""; TB=""; M1=""; P1=""; GRP=""
leg_cleanup() { # run by _principals.sh's exit trap before it removes the throwaway principals
  [ -n "$P1" ] && { curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $ED" "$API/me/field-tokens/$P1"
                    curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $VW" "$API/me/field-tokens/$P1"
                    curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/field-packs/$P1"; }
  [ -n "$M1" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/web-maps/$M1"
  [ -n "$LA" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$LA"
  [ -n "$TB" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$TB"
  [ -n "$GRP" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/groups/$GRP"
}

mk() { curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$1" "$API/layers" | jget 'd.get("layer_id","")'; }
fld() { curl -sS -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"fieldKey":"'"$2"'","label":"'"$2"'","dataType":"text"}' "$API/layers/$1/custom-fields"; }
LA="$(mk '{"display_name":"inv68 hydrants","geom_type":"point","working_srid":4326,"native_storage":false,"editable":true}')"
TB="$(mk '{"display_name":"inv68 inspections","geom_type":"none","editable":true}')"
case "$LA$TB" in tal_*tal_*) : ;; *) echo "inv68: FAIL — layer create ('$LA' '$TB')"; exit 1 ;; esac
[ "$(fld "$LA" asset_no)$(fld "$TB" hydrant_ref)$(fld "$TB" result)" = 201201201 ] || { echo "inv68: FAIL — field create"; exit 1; }
curl -sS -o /dev/null -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"lon":-82.53,"lat":27.34,"props":{"asset_no":"H-1"}}' "$API/layers/$LA/features"
curl -sS -o /dev/null -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"props":{"hydrant_ref":"H-1","result":"pass"}}' "$API/layers/$TB/features"
curl -sS -o /dev/null -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"props":{"hydrant_ref":"H-2","result":"fail"}}' "$API/layers/$TB/features"
RNAME="inv68 Inspections $RANDOM"
leg "relate LA -> TB" 201 "$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" \
  -d '{"relatedTableId":"'"$TB"'","originFieldKey":"asset_no","relatedFieldKey":"hydrant_ref","displayName":"'"$RNAME"'"}' "$API/layers/$LA/relates")"
M1="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" \
  -d '{"title":"inv68 field-ready","definition":{"version":1,"basemap":"light","operationalLayers":[{"layerId":"'"$LA"'","visible":true}],"initialView":{"center":[-82.53,27.34],"zoom":15},"field":{"enabled":true}}}' \
  "$API/web-maps" | jget 'd["id"]')"
[ -n "$M1" ] || { echo "inv68: FAIL — map create"; exit 1; }
if tv_field_no_basemap "$OWNER" "$M1"; then
  echo "inv68: SKIP — no basemap archive is installed on this box (Admin ▸ Basemap): the product refuses to build packs"; exit 3
fi
GRP="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"name":"inv68 crew '"$RANDOM"'"}' "$API/groups" | jget 'd.get("groupId") or d.get("group_id","")')"
[ -n "$GRP" ] || { echo "inv68: FAIL — group create"; exit 1; }
leg "crew group holds the editor and the viewer" 200 "$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"userIds":["'"$TV_EDITOR_ID"'","'"$TV_VIEWER_ID"'"]}' "$API/groups/$GRP/members")"
SHARE='{"organizationOnly":false,"groups":["'"$GRP"'"],"publicAccess":false}'
leg "share M1 to the group" 200 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$SHARE" "$API/web-maps/$M1/shares")"
leg "share LA to the group" 200 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$SHARE" "$API/layers/$LA/shares")"
P1="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"title":"inv68 ward","bbox":[-82.6,27.3,-82.4,27.4],"basemapMaxzoom":14,"ttlDays":7}' "$API/web-maps/$M1/field-packs" | jget 'd.get("id","")')"
[ -n "$P1" ] || { echo "inv68: FAIL — pack create"; exit 1; }
for i in $(seq 1 20); do st="$(curl -sS -H "Authorization: Bearer $OWNER" "$API/web-maps/$M1/field-packs" | jget 'd["packs"][0]["status"]')"; [ "$st" = ready ] && break; [ "$st" = failed ] && break; sleep 3; done
leg "pack built" ready "$st"
echo "inv68: fixtures LA=$LA TB=$TB M1=$M1 P1=$P1"
MAN="$API/field/packs/$P1/manifest"; FILES="$API/field/packs/$P1/files"; MINT="$API/me/field-tokens"; MB='{"packId":"'"$P1"'"}'
ROW='{"props":{"hydrant_ref":"H-1","result":"pass"}}'

echo "inv68 leg 1 — the owner's manifest carries the relate and the table's related rows only"
m="$(curl -sS -H "Authorization: Bearer $OWNER" "$MAN")"
leg "LA's relates name TB" "['$TB']" "$(printf '%s' "$m" | jget "[r['relatedTableId'] for e in d['layers'] if e['layerId']=='$LA' for r in e['relates']]")"
leg "TB is an entry with no geometry" none "$(printf '%s' "$m" | jget "[e['geomType'] for e in d['layers'] if e['layerId']=='$TB'][0]")"
leg "TB carries only the row of a packed feature" 1 "$(printf '%s' "$m" | jget "[e['featureCount'] for e in d['layers'] if e['layerId']=='$TB'][0]")"

echo "inv68 leg 2 — the layer but not its table: nothing of the table"
m="$(curl -sS -H "Authorization: Bearer $ED" "$MAN")"
leg "editor manifest lists one entry (LA)" "['$LA']" "$(printf '%s' "$m" | jget "[e['layerId'] for e in d['layers']]")"
leg "LA's relates are empty for them" "[]" "$(printf '%s' "$m" | jget "[r for e in d['layers'] for r in e.get('relates',[])]")"
case "$m" in *"$TB"*|*"$RNAME"*) echo "  FAIL the table's id or the relate's name is in their manifest"; fail=1 ;; *) echo "  PASS neither the table's id nor the relate's name is in their manifest" ;; esac
leg "editor TB file" 403 "$(code -H "Authorization: Bearer $ED" "$FILES/layers/$TB.geojson")"
resp="$(curl -sS -X POST -H "Authorization: Bearer $ED" -H "$JSON" -d "$MB" "$MINT")"
EDEV="$(printf '%s' "$resp" | jget 'd["token"]')"
leg "editor device token layerIds" "['$LA']" "$(printf '%s' "$resp" | jget 'd["layerIds"]')"
leg "that token POSTs a row to TB" 403 "$(code -X POST -u "talus:$EDEV" -H "$JSON" -d "$ROW" "$API/layers/$TB/features")"

echo "inv68 leg 3 — the table shared too: the table and its relate reach them, and they may add a row"
leg "share TB to the group" 200 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$SHARE" "$API/layers/$TB/shares")"; sleep 0.3
m="$(curl -sS -H "Authorization: Bearer $ED" "$MAN")"
BOTH="$(python3 -c "print(sorted(['$LA', '$TB']))")"
leg "editor manifest lists LA and TB" "$BOTH" "$(printf '%s' "$m" | jget "sorted(e['layerId'] for e in d['layers'])")"
leg "LA's relate to TB is there" "['$TB']" "$(printf '%s' "$m" | jget "[r['relatedTableId'] for e in d['layers'] for r in e.get('relates',[])]")"
want="$(printf '%s' "$m" | jget "[e['sha256'] for e in d['layers'] if e['layerId']=='$TB'][0]")"
leg "editor TB file" 200 "$(code -H "Authorization: Bearer $ED" "$FILES/layers/$TB.geojson")"
leg "TB file sha256 matches the manifest" "$want" "$(curl -sS -H "Authorization: Bearer $ED" "$FILES/layers/$TB.geojson" | shasum -a 256 | cut -d' ' -f1)"
resp="$(curl -sS -X POST -H "Authorization: Bearer $ED" -H "$JSON" -d "$MB" "$MINT")"
EDEV2="$(printf '%s' "$resp" | jget 'd["token"]')"
leg "a new token covers TB" "$BOTH" "$(printf '%s' "$resp" | jget 'sorted(d["layerIds"])')"
KEY="$(python3 -c "import uuid;print(uuid.uuid4())")"
r1="$(curl -sS -w '\n%{http_code}' -X POST -u "talus:$EDEV2" -H "$JSON" -H "Idempotency-Key: $KEY" -d "$ROW" "$API/layers/$TB/features")"
leg "that token POSTs a related row to TB" 201 "$(printf '%s' "$r1" | tail -1)"
RID="$(printf '%s' "$r1" | sed '$d' | jget 'd["id"]')"; RV="$(printf '%s' "$r1" | sed '$d' | jget 'd.get("version","")')"
# the create answers with the row's version, so the phone can edit what it just added without a refresh
[ -n "$RV" ] && echo "  PASS the create answers with the row's version ($RV)" || { echo "  FAIL the create gave no version"; fail=1; }
leg "a replay returns the same id and version" "$RID $RV" "$(curl -sS -X POST -u "talus:$EDEV2" -H "$JSON" -H "Idempotency-Key: $KEY" -d "$ROW" "$API/layers/$TB/features" | jget 'd["id"]+" "+d.get("version","")')"
leg "an edit with that version" 200 "$(code -X PATCH -u "talus:$EDEV2" -H "$JSON" -H "If-Match: $RV" -d '{"props":{"hydrant_ref":"H-1","result":"fail"}}' "$API/layers/$TB/features/$RID")"

echo "inv68 leg 4 — viewing the table is not editing it"
VDEV="$(curl -sS -X POST -H "Authorization: Bearer $VW" -H "$JSON" -d "$MB" "$MINT" | jget 'd["token"]')"
[ -n "$VDEV" ] && echo "  PASS viewer mint (201)" || { echo "  FAIL viewer mint"; fail=1; }
leg "viewer's token POSTs a row to TB (no edit)" 403 "$(code -X POST -u "talus:$VDEV" -H "$JSON" -d "$ROW" "$API/layers/$TB/features")"

echo "inv68 leg 4b — the table but not the layer it relates to: nothing of the table from the pack"
leg "unshare LA from the group" 200 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"organizationOnly":false,"groups":[],"publicAccess":false}' "$API/layers/$LA/shares")"; sleep 0.3
leg "editor still reads TB at its own door" 200 "$(code -H "Authorization: Bearer $ED" "$API/layers/$TB/features?limit=1")"
m="$(curl -sS -H "Authorization: Bearer $ED" "$MAN")"
leg "editor manifest lists no entry" "[]" "$(printf '%s' "$m" | jget "[e['layerId'] for e in d['layers']]")"
leg "editor TB file" 403 "$(code -H "Authorization: Bearer $ED" "$FILES/layers/$TB.geojson")"
leg "editor device token" 409 "$(code -X POST -H "Authorization: Bearer $ED" -H "$JSON" -d "$MB" "$MINT")"

echo "inv68 leg 5 — unauthenticated"
leg "anon manifest" 401 "$(code "$MAN")"
leg "anon TB file" 401 "$(code "$FILES/layers/$TB.geojson")"
leg "forged TB file" 401 "$(code -H "Authorization: Bearer $FORGED" "$FILES/layers/$TB.geojson")"

[ "$fail" = 0 ] && echo "inv68: PASS" || echo "inv68: FAIL"
exit $fail
