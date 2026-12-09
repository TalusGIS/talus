#!/usr/bin/env bash
# Invariant (forms-and-tasks ft5) — tasks. Making a task layer from the template is for the people who may make a
# layer (a publisher or an administrator). Making tasks from assets (Talus+) needs Add on the task layer and view on
# the asset layer; a dispatcher who cannot view the asset layer is refused with one sentence whether it exists or not.
# A task layer is an ordinary layer: no new authorization; the template's stamps fill on the server.
#
# Fixtures: a throwaway publisher (OWNER) makes a task layer TL from the template and a point layer AS with one
# feature; a throwaway administrator makes a point layer AX the publisher cannot view; a throwaway data-editor (ED)
# and viewer (VW) see TL through a public share (view only).
# Legs:
#   1. POST /layers/templates/tasks: anon / forged -> 401 · the viewer -> 403 · the data-editor -> 403
#   2. OWNER makes TL -> 201: the status list holds the seven codes; Assigned to is a pick list holding OWNER's
#      username, in a pick list named for what it holds and the layer's id, not the layer's title; the form
#      document has the inboxes "mine" and "unassigned"; the two stamps are set
#   3. POST /task-layers/{TL}/from-assets: anon / forged -> 401 · ED (view only on TL) -> 403 ·
#      OWNER with AX (not viewable) -> 403 and the SAME sentence as for a layer that does not exist ·
#      OWNER making tasks on AS (not a task layer) -> 422 · OWNER from AS's feature -> 201, one task: unassigned,
#      linked to the asset, at its location
#   4. assigned to OWNER -> status assigned and Assigned at stamped · an edit to Completed -> Completed at stamped
#   5. TL shared with the public: the ArcGIS layer document read anonymously lists no sign-in name in Assigned to's
#      pick list; read by OWNER through the signed-in path, the same list holds OWNER's username (the control)
#
# Deny rule: any 2xx where a refusal is expected, different sentences for "not viewable" and "no such layer", or a
# task not linked or not stamped, or a sign-in name in an anonymous caller's pick list = FAIL. Requires paid.field (SKIP otherwise). bash 3.2-safe; -sS curl; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv70: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
FORGED='eyJhbGciOiJub25lIn0.eyJzdWIiOiJoYWNrZXIifQ.'
OPENFGA="http://openfga:8080"
[ -n "${OPENFGA_STORE_ID:-}" ] || OPENFGA_STORE_ID=$(grep '^OPENFGA_STORE_ID=' .env | cut -d= -f2)
[ -n "${OPENFGA_MODEL_ID:-}" ] || OPENFGA_MODEL_ID=$(grep '^OPENFGA_MODEL_ID=' .env | cut -d= -f2)
fga() { docker compose run --rm -T openfga-cli -c "$1" 2>/dev/null; }
fail=0

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh
tv_mint publisher || { echo "inv70: FAIL — no owner token"; exit 1; }
OWNER="$TV_PUBLISHER_TOKEN"
tv_mint admin || { echo "inv70: FAIL — no admin token"; exit 1; }
ADM="$TV_ADMIN_TOKEN"
tv_mint editor || { echo "inv70: FAIL — no editor token"; exit 1; }
ED="$TV_EDITOR_TOKEN"
tv_mint viewer || { echo "inv70: FAIL — no viewer token"; exit 1; }
VW="$TV_VIEWER_TOKEN"
JSON='Content-Type: application/json'

code() { curl -sS -o /dev/null -w '%{http_code}' "$@"; }
jget() { python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
leg() { if [ "$2" = "$3" ]; then echo "  PASS $1 ($3)"; else echo "  FAIL $1 (expected $2, got $3)"; fail=1; fi; }
mklayer() { # <token> <title>
  curl -sS -X POST -H "Authorization: Bearer $1" -H "$JSON" \
    -d '{"display_name":"'"$2"'","geom_type":"point","working_srid":4326,"native_storage":false}' \
    "$API/layers" | jget 'd.get("layer_id","")'
}

TL=""; AS=""; AX=""; DOMS=""
leg_cleanup() { # the task layer and the two asset layers, then the pick lists the template made
  [ -n "$TL" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$TL"
  [ -n "$AS" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$AS"
  [ -n "$AX" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $ADM" "$API/layers/$AX"
  for D in $DOMS; do curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/custom-domains/$D"; done
}
TPL="$API/layers/templates/tasks"
BODY='{"display_name":"inv70 tasks"}'

echo "inv70 leg 1 — who may make a task layer"
leg "anon POST template"     401 "$(code -X POST -H "$JSON" -d "$BODY" "$TPL")"
leg "forged POST template"   401 "$(code -X POST -H "Authorization: Bearer $FORGED" -H "$JSON" -d "$BODY" "$TPL")"
leg "viewer POST template"   403 "$(code -X POST -H "Authorization: Bearer $VW" -H "$JSON" -d "$BODY" "$TPL")"
leg "data-editor POST template" 403 "$(code -X POST -H "Authorization: Bearer $ED" -H "$JSON" -d "$BODY" "$TPL")"

echo "inv70 leg 2 — the template makes the whole layer"
R="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$BODY" "$TPL")"
TL="$(printf '%s' "$R" | jget 'd.get("layer_id","")')"
case "$TL" in tal_*) echo "  PASS owner makes a task layer ($TL)" ;; *) echo "  FAIL owner makes a task layer ($R)"; exit 1 ;; esac
F="$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$TL/custom-fields")"
DOMS="$(printf '%s' "$F" | jget '" ".join(sorted({f["domainId"] for f in d["fields"] if f.get("domainId")}))')"
SDOM="$(printf '%s' "$F" | jget '[f["domainId"] for f in d["fields"] if f["fieldKey"]=="status"][0]')"
PDOM="$(printf '%s' "$F" | jget '[f["domainId"] for f in d["fields"] if f["fieldKey"]=="assigned_to"][0]')"
leg "the seven status codes" "assigned,cancelled,completed,declined,in_progress,paused,unassigned" \
  "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/custom-domains/$SDOM" | jget '",".join(sorted(v["code"] for v in d["values"]))')"
leg "Assigned to lists the owner" "yes" \
  "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/custom-domains/$PDOM" | jget '"yes" if "'"$TV_PUBLISHER_USER"'" in [v["code"] for v in d["values"]] else "no"')"
leg "the pick lists' names do not carry the layer's title" "Task people ($TL)" \
  "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/custom-domains/$PDOM" | jget 'd["name"]')"
leg "the two inboxes" "mine,unassigned" \
  "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$TL/form" | jget '",".join(b["id"] for b in d["formConfig"]["inboxes"])')"
leg "the two stamps" "assigned_at:assigned,completed_at:completed" \
  "$(printf '%s' "$F" | jget '",".join(sorted(f["fieldKey"]+":"+f["calc"]["value"] for f in d["fields"] if f.get("calc")))')"

# fixtures for leg 3: an asset layer of the owner's with one feature, and one of the admin's
AS="$(mklayer "$OWNER" "inv70 assets")"; AX="$(mklayer "$ADM" "inv70 admin assets")"
case "$AS$AX" in tal_*tal_*) : ;; *) echo "inv70: FAIL — asset layers"; exit 1 ;; esac
AID="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"lon":-82.51,"lat":27.31,"props":{}}' "$API/layers/$AS/features" | jget 'd.get("id","")')"
XID="$(curl -sS -X POST -H "Authorization: Bearer $ADM" -H "$JSON" -d '{"lon":-82.52,"lat":27.32,"props":{}}' "$API/layers/$AX/features" | jget 'd.get("id","")')"
[ -n "$AID" ] && [ -n "$XID" ] || { echo "inv70: FAIL — asset features"; exit 1; }
SHARE='{"organizationOnly":false,"groups":[],"publicAccess":true}'
fga "curl -sS -X POST ${OPENFGA}/stores/${OPENFGA_STORE_ID}/write -H 'content-type: application/json' -d '{\"authorization_model_id\":\"${OPENFGA_MODEL_ID}\",\"writes\":{\"tuple_keys\":[{\"user\":\"user:*\",\"relation\":\"public_shared\",\"object\":\"layer:${TL}\"}]}}'" >/dev/null 2>&1

echo "inv70 leg 5 — a public task layer's people list is not handed to anonymous callers"
PEOPLE='[v["code"] for f in d["fields"] if f["name"]=="assigned_to" for v in ((f.get("domain") or {}).get("codedValues") or [])]'
ANON_DOC="$(curl -sS "$API/esri/rest/services/$TL/FeatureServer/0?f=json")"
if printf '%s' "$ANON_DOC" | jget '"ok" if d.get("fields") else ""' | grep -q ok; then
  leg "anonymous: no sign-in name in Assigned to's list" "no" \
    "$(printf '%s' "$ANON_DOC" | jget '"yes" if "'"$TV_PUBLISHER_USER"'" in '"$PEOPLE"' else "no"')"
  leg "signed in: the owner's username is in the list (control)" "yes" \
    "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/esri-auth/rest/services/$TL/FeatureServer/0?f=json" | jget '"yes" if "'"$TV_PUBLISHER_USER"'" in '"$PEOPLE"' else "no"')"
else
  echo "  SKIP leg 5 — the layer document is not served to anonymous callers here (public sharing off?)"
fi

FROM="$API/task-layers/$TL/from-assets"
mk() { echo '{"assetLayerId":"'"$1"'","assetIds":["'"$2"'"],"task":"Inspect"'"${3:-}"'}'; }
echo "inv70 leg 3 — making tasks from assets (Talus+)"
ST="$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(mk "$AS" "$AID")" "$API/task-layers/$AS/from-assets")"
if [ "$ST" = 404 ] && [ "$(code -X POST -H "$JSON" -d '{}' "$FROM")" = 404 ]; then
  echo "inv70: SKIP leg 3-4 — paid.field is not mounted"; [ "$fail" = 0 ] && echo "inv70: PASS (core legs)" || echo "inv70: FAIL"; exit $fail
fi
leg "anon from-assets"    401 "$(code -X POST -H "$JSON" -d "$(mk "$AS" "$AID")" "$FROM")"
leg "forged from-assets"  401 "$(code -X POST -H "Authorization: Bearer $FORGED" -H "$JSON" -d "$(mk "$AS" "$AID")" "$FROM")"
leg "editor with view only on the task layer" 403 "$(code -X POST -H "Authorization: Bearer $ED" -H "$JSON" -d "$(mk "$AS" "$AID")" "$FROM")"
leg "owner from the admin's layer" 403 "$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(mk "$AX" "$XID")" "$FROM")"
NOT_VIEWABLE="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(mk "$AX" "$XID")" "$FROM" | jget 'd.get("detail","")')"
NO_SUCH="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(mk tal_00000000 "$XID")" "$FROM" | jget 'd.get("detail","")')"
leg "no such layer answers as not viewable" "same" "$([ -n "$NOT_VIEWABLE" ] && [ "$NOT_VIEWABLE" = "$NO_SUCH" ] && echo same || echo "different: '$NOT_VIEWABLE' / '$NO_SUCH'")"
leg "tasks on a layer that is not a task layer" 422 "$ST"
R="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(mk "$AS" "$AID")" "$FROM")"
T1="$(printf '%s' "$R" | jget 'd["ids"][0]')"
leg "owner makes one task" "1" "$(printf '%s' "$R" | jget 'd.get("created")')"
leg "unassigned and linked to the asset" "unassigned $AS $AID" \
  "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$TL/features/$T1" | jget 'd["props"]["status"]+" "+d["props"]["asset_layer"]+" "+d["props"]["asset_id"]')"

echo "inv70 leg 4 — the stamps"
R="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(mk "$AS" "$AID" ',"assignedTo":"'"$TV_PUBLISHER_USER"'"')" "$FROM")"
T2="$(printf '%s' "$R" | jget 'd["ids"][0]')"
G="$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$TL/features/$T2")"
leg "assigned, and Assigned at stamped" "assigned yes" "$(printf '%s' "$G" | jget 'd["props"]["status"]+" "+("yes" if d["props"].get("assigned_at") else "no")')"
V="$(printf '%s' "$G" | jget 'd.get("row_version") or d.get("version") or ""')"
leg "an edit to Completed" 200 "$(code -X PATCH -H "Authorization: Bearer $OWNER" -H "$JSON" -H "If-Match: $V" -d '{"props":{"task":"Inspect","status":"completed","assigned_to":"'"$TV_PUBLISHER_USER"'","asset_layer":"'"$AS"'","asset_id":"'"$AID"'"}}' "$API/layers/$TL/features/$T2")"
leg "Completed at stamped" "yes" "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$TL/features/$T2" | jget '"yes" if d["props"].get("completed_at") else "no"')"

[ "$fail" = 0 ] && echo "inv70: PASS" || echo "inv70: FAIL"
exit $fail
