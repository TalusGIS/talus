#!/usr/bin/env bash
# Invariant (forms-and-tasks ft4) — calculations that read another layer. Such a calculation copies the other
# layer's values into this one, where everyone who can see this layer reads them, so only an administrator or the
# owner of BOTH layers may set one up, and the refusal does not say whether the other layer exists. A layer such a
# calculation reads cannot be deleted, nor its field retired, while it does; the usage list shows it only to those
# who can see the layer it is on. A form cannot show or require a field by a value only the server fills.
#
# Fixtures: a throwaway publisher (OWNER) makes a point layer LA (fields code, psi, asset_id, ward) and a point
# layer SRC (fields code, psi; one feature code=Z1 psi=62). A throwaway administrator makes a point layer AS (which
# OWNER does not own) and a point layer AT. A throwaway data-editor sees LA through a public share (view only).
# Legs:
#   1. anon / forged PUT calc                                      -> 401
#   2. editor (view only) PUT a lookup on LA                       -> 403
#   3. OWNER: a lookup on LA reading AS (not theirs) -> 403, and the SAME sentence as for a layer id that does not
#      exist; a lookup on AT (not theirs) reading SRC -> 403; a layer reference of another shape -> 422;
#      a lookup on LA reading SRC -> 200; a running number on asset_id -> 200; the admin's lookup on AT reading
#      SRC -> 200
#   4. the native write door: POST {code:Z1, psi:1, asset_id:MINE} stores psi 62 and asset_id INV-001
#   5. OWNER deleting SRC -> 409 · retiring SRC's psi -> 409, counting the 2 calculations and naming no layer
#      · SRC's usage lists LA's calculation and not AT's
#   6. a form rule showing a field by the running number -> 400, with the sentence saying why
#
# Deny rule: any 2xx on legs 1/2 and the refusals of 3/5/6, different sentences for "not yours" and "no such
# layer", a stored value other than the server's, or AT named in OWNER's usage list = FAIL. Requires V125.
# bash 3.2-safe; -sS curl; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv69: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
FORGED='eyJhbGciOiJub25lIn0.eyJzdWIiOiJoYWNrZXIifQ.'
OPENFGA="http://openfga:8080"
[ -n "${OPENFGA_STORE_ID:-}" ] || OPENFGA_STORE_ID=$(grep '^OPENFGA_STORE_ID=' .env | cut -d= -f2)
[ -n "${OPENFGA_MODEL_ID:-}" ] || OPENFGA_MODEL_ID=$(grep '^OPENFGA_MODEL_ID=' .env | cut -d= -f2)
fga() { docker compose run --rm -T openfga-cli -c "$1" 2>/dev/null; }
fail=0

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh
tv_mint publisher || { echo "inv69: FAIL — no owner token"; exit 1; }
OWNER="$TV_PUBLISHER_TOKEN"
tv_mint admin || { echo "inv69: FAIL — no admin token"; exit 1; }
ADM="$TV_ADMIN_TOKEN"
tv_mint editor || { echo "inv69: FAIL — no editor token"; exit 1; }
ED="$TV_EDITOR_TOKEN"
JSON='Content-Type: application/json'

code() { curl -sS -o /dev/null -w '%{http_code}' "$@"; }
jget() { python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
leg() { if [ "$2" = "$3" ]; then echo "  PASS $1 ($3)"; else echo "  FAIL $1 (expected $2, got $3)"; fail=1; fi; }
mklayer() { # <token> <title>
  curl -sS -X POST -H "Authorization: Bearer $1" -H "$JSON" \
    -d '{"display_name":"'"$2"'","geom_type":"point","working_srid":4326,"native_storage":false}' \
    "$API/layers" | jget 'd.get("layer_id","")'
}
mkfield() { # <token> <layer> <json>
  curl -sS -X POST -H "Authorization: Bearer $1" -H "$JSON" -d "$3" "$API/layers/$2/custom-fields" | jget 'd.get("id","")'
}

# --- fixtures --------------------------------------------------------------------------------------
LA="$(mklayer "$OWNER" "inv69 hydrants")"; SRC="$(mklayer "$OWNER" "inv69 zones")"
AS="$(mklayer "$ADM" "inv69 admin source")"; AT="$(mklayer "$ADM" "inv69 admin target")"
leg_cleanup() { # the layers that read first, then the layers they read (a read layer cannot be deleted)
  [ -n "$AT" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $ADM" "$API/layers/$AT"
  [ -n "$LA" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$LA"
  [ -n "$SRC" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$SRC"
  [ -n "$AS" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $ADM" "$API/layers/$AS"
}
for L in "$LA" "$SRC" "$AS" "$AT"; do
  case "$L" in tal_*) : ;; *) echo "inv69: FAIL — layer create failed ('$L')"; exit 1 ;; esac
done
F_CODE="$(mkfield "$OWNER" "$LA" '{"fieldKey":"code","label":"Code","dataType":"text","sortOrder":10}')"
F_PSI="$(mkfield "$OWNER" "$LA" '{"fieldKey":"psi","label":"PSI","dataType":"number","sortOrder":20}')"
F_ID="$(mkfield "$OWNER" "$LA" '{"fieldKey":"asset_id","label":"Asset ID","dataType":"text","sortOrder":30}')"
F_NOTE="$(mkfield "$OWNER" "$LA" '{"fieldKey":"remark","label":"Remark","dataType":"text","sortOrder":40}')"
S_CODE="$(mkfield "$OWNER" "$SRC" '{"fieldKey":"code","label":"Code","dataType":"text","sortOrder":10}')"
S_PSI="$(mkfield "$OWNER" "$SRC" '{"fieldKey":"psi","label":"PSI","dataType":"number","sortOrder":20}')"
A_CODE="$(mkfield "$ADM" "$AS" '{"fieldKey":"code","label":"Code","dataType":"text","sortOrder":10}')"
A_PSI="$(mkfield "$ADM" "$AS" '{"fieldKey":"psi","label":"PSI","dataType":"number","sortOrder":20}')"
T_CODE="$(mkfield "$ADM" "$AT" '{"fieldKey":"code","label":"Code","dataType":"text","sortOrder":10}')"
T_PSI="$(mkfield "$ADM" "$AT" '{"fieldKey":"psi","label":"PSI","dataType":"number","sortOrder":20}')"
for F in "$F_CODE" "$F_PSI" "$F_ID" "$F_NOTE" "$S_CODE" "$S_PSI" "$A_CODE" "$A_PSI" "$T_CODE" "$T_PSI"; do
  [ -n "$F" ] || { echo "inv69: FAIL — field fixtures"; exit 1; }
done
leg "a zone on SRC" 201 "$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"lon":-82.5,"lat":27.3,"props":{"code":"Z1","psi":62}}' "$API/layers/$SRC/features")"
echo "inv69: fixtures LA=$LA SRC=$SRC AS=$AS AT=$AT owner $TV_PUBLISHER_USER"
CALC="$API/layers/$LA/custom-fields/$F_PSI/calc"
look() { echo '{"calc":{"op":"lookup","layer":"'"$1"'","layerKey":"code","key":"code","take":"psi"},"mode":"always"}'; }

# the editor sees LA only through a public share: view, never manage
fga "curl -sS -X POST ${OPENFGA}/stores/${OPENFGA_STORE_ID}/write -H 'content-type: application/json' -d '{\"authorization_model_id\":\"${OPENFGA_MODEL_ID}\",\"writes\":{\"tuple_keys\":[{\"user\":\"user:*\",\"relation\":\"public_shared\",\"object\":\"layer:${LA}\"}]}}'" >/dev/null 2>&1

echo "inv69 leg 1 — unauthenticated"
leg "anon PUT calc"   401 "$(code -X PUT -H "$JSON" -d "$(look "$SRC")" "$CALC")"
leg "forged PUT calc" 401 "$(code -X PUT -H "Authorization: Bearer $FORGED" -H "$JSON" -d "$(look "$SRC")" "$CALC")"

echo "inv69 leg 2 — a viewer with the data-editor role (no manage)"
leg "editor PUT a lookup" 403 "$(code -X PUT -H "Authorization: Bearer $ED" -H "$JSON" -d "$(look "$SRC")" "$CALC")"

echo "inv69 leg 3 — only an administrator or the owner of both layers"
leg "owner: a lookup reading the admin's layer" 403 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(look "$AS")" "$CALC")"
NOT_THEIRS="$(curl -sS -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(look "$AS")" "$CALC" | jget 'd.get("detail","")')"
NO_SUCH="$(curl -sS -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(look tal_00000000)" "$CALC" | jget 'd.get("detail","")')"
leg "no such layer answers as not yours" "same" "$([ -n "$NOT_THEIRS" ] && [ "$NOT_THEIRS" = "$NO_SUCH" ] && echo same || echo "different: '$NOT_THEIRS' / '$NO_SUCH'")"
leg "owner: a lookup on the admin's layer reading SRC" 403 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(look "$SRC")" "$API/layers/$AT/custom-fields/$T_PSI/calc")"
leg "a layer reference of another shape" 422 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(look 'pg_catalog.pg_authid')" "$CALC")"
leg "owner: a lookup on LA reading SRC" 200 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$(look "$SRC")" "$CALC")"
leg "owner: a running number" 200 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"calc":{"op":"number","prefix":"INV-","start":1,"width":3},"mode":"always"}' "$API/layers/$LA/custom-fields/$F_ID/calc")"
leg "admin: a lookup on AT reading SRC" 200 "$(code -X PUT -H "Authorization: Bearer $ADM" -H "$JSON" -d "$(look "$SRC")" "$API/layers/$AT/custom-fields/$T_PSI/calc")"

echo "inv69 leg 4 — the server's values, whatever the client sends"
GID="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"lon":-82.5,"lat":27.3,"props":{"code":"Z1","psi":1,"asset_id":"MINE"}}' "$API/layers/$LA/features" | jget 'd.get("id","")')"
leg "stored psi and asset_id" "62 INV-001" "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$LA/features/$GID" | jget 'str(d["props"].get("psi"))+" "+str(d["props"].get("asset_id"))')"

echo "inv69 leg 5 — what a calculation reads stays"
leg "owner deletes SRC" 409 "$(code -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$SRC")"
leg "owner retires SRC's psi" 409 "$(code -X PATCH -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"active":false}' "$API/layers/$SRC/custom-fields/$S_PSI")"
# the refusal counts the other layers' calculations and names none of them (the admin's AT may be one the owner cannot see)
WHY="$(curl -sS -X PATCH -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"active":false}' "$API/layers/$SRC/custom-fields/$S_PSI")"
counted_unnamed() { # a function: bash 3.2 misreads a case statement inside $( )
  case "$1" in
    *"inv69 admin target"*|*"inv69 hydrants"*) echo named ;;
    *"2 calculated field(s) on other layers"*) echo yes ;;
    *) echo "no: $1" ;;
  esac
}
leg "it counts, and names no layer" "yes" "$(counted_unnamed "$WHY")"
leg "SRC's usage lists LA's calculation, not AT's" "['$LA']" "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$SRC/usage" | jget '[c["id"] for c in d.get("calculations",[])]')"

echo "inv69 leg 6 — a form cannot show a field by a value only the server fills"
RULE='{"fields":{"remark":{"visibleIf":{"field":"asset_id","eq":"INV-001"}}}}'
leg "visibleIf on the running number" 400 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$RULE" "$API/layers/$LA/form")"
leg "refused for that reason" "yes" "$(curl -sS -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$RULE" "$API/layers/$LA/form" | grep -q 'filled in by the server' && echo yes || echo no)"

[ "$fail" = 0 ] && echo "inv69: PASS" || echo "inv69: FAIL"
exit $fail
