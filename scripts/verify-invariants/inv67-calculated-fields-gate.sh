#!/usr/bin/env bash
# Invariant (forms-and-tasks ft2, decision-forms-ft2-calculations.md §6) — calculated fields. Setting a
# calculation and recalculating a layer are MANAGE-gated (an administrator or the layer's owner); a field
# calculated on every save takes the server's value whatever a client sends; the field calculator refuses it.
#
# Fixtures: a throwaway publisher (OWNER) creates a point layer with number fields a, b, total; a throwaway
# data-editor sees the layer only through a public share (view, no manage).
# Legs:
#   1. anon PUT calc / POST recalculate          -> 401 · forged alg:none -> 401 on both
#   2. editor-role viewer PUT calc / recalculate -> 403 on both; recalculate before any calculation (owner) -> 409
#   3. owner PUT a calculation the field cannot take (sum into text) -> 422 · a loop -> 422
#      · total = sum(a, b) -> 200
#   4. the native write door: POST {a:2, b:3, total:999} stores total 5 (the client's value replaced)
#      · the field calculator on total -> 422
#   5. owner POST recalculate -> 200 with rows >= 1 · retiring a (read by total) -> 409
#
# Deny rule: any 2xx on legs 1/2, a stored total other than 5, or a 2xx from the calculator on total = FAIL.
# Requires V124. bash 3.2-safe; -sS curl; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv67: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
FORGED='eyJhbGciOiJub25lIn0.eyJzdWIiOiJoYWNrZXIifQ.'
OPENFGA="http://openfga:8080"
[ -n "${OPENFGA_STORE_ID:-}" ] || OPENFGA_STORE_ID=$(grep '^OPENFGA_STORE_ID=' .env | cut -d= -f2)
[ -n "${OPENFGA_MODEL_ID:-}" ] || OPENFGA_MODEL_ID=$(grep '^OPENFGA_MODEL_ID=' .env | cut -d= -f2)
fga() { docker compose run --rm -T openfga-cli -c "$1" 2>/dev/null; }
fail=0

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh
tv_mint publisher || { echo "inv67: FAIL — no owner token"; exit 1; }
OWNER="$TV_PUBLISHER_TOKEN"
tv_mint editor || { echo "inv67: FAIL — no editor token"; exit 1; }
ED="$TV_EDITOR_TOKEN"
JSON='Content-Type: application/json'

code() { curl -sS -o /dev/null -w '%{http_code}' "$@"; }
jget() { python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
leg() { if [ "$2" = "$3" ]; then echo "  PASS $1 ($3)"; else echo "  FAIL $1 (expected $2, got $3)"; fail=1; fi; }

# --- fixtures --------------------------------------------------------------------------------------
LA="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" \
  -d '{"display_name":"inv67 calc gate","geom_type":"point","working_srid":4326,"native_storage":false}' \
  "$API/layers" | jget 'd.get("layer_id","")')"
case "$LA" in tal_*) : ;; *) echo "inv67: FAIL — layer create failed ('$LA')"; exit 1 ;; esac
leg_cleanup() {
  [ -n "$LA" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$LA"
}
mkfield() { curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$1" "$API/layers/$LA/custom-fields" | jget 'd.get("id","")'; }
FA="$(mkfield '{"fieldKey":"a","label":"A","dataType":"number","sortOrder":10}')"
FB="$(mkfield '{"fieldKey":"b","label":"B","dataType":"number","sortOrder":20}')"
FT="$(mkfield '{"fieldKey":"total","label":"Total","dataType":"number","sortOrder":30}')"
FX="$(mkfield '{"fieldKey":"label_t","label":"Label","dataType":"text","sortOrder":40}')"
[ -n "$FA" ] && [ -n "$FB" ] && [ -n "$FT" ] && [ -n "$FX" ] || { echo "inv67: FAIL — field fixtures"; exit 1; }
echo "inv67: fixtures LA=$LA owner $TV_PUBLISHER_USER"
CALC="$API/layers/$LA/custom-fields/$FT/calc"
RECALC="$API/layers/$LA/recalculate"
SUM='{"calc":{"op":"sum","fields":["a","b"]},"mode":"always"}'

# the editor sees the layer only through a public share: view, never manage
fga "curl -sS -X POST ${OPENFGA}/stores/${OPENFGA_STORE_ID}/write -H 'content-type: application/json' -d '{\"authorization_model_id\":\"${OPENFGA_MODEL_ID}\",\"writes\":{\"tuple_keys\":[{\"user\":\"user:*\",\"relation\":\"public_shared\",\"object\":\"layer:${LA}\"}]}}'" >/dev/null 2>&1

echo "inv67 leg 1 — unauthenticated"
leg "anon PUT calc"        401 "$(code -X PUT -H "$JSON" -d "$SUM" "$CALC")"
leg "forged PUT calc"      401 "$(code -X PUT -H "Authorization: Bearer $FORGED" -H "$JSON" -d "$SUM" "$CALC")"
leg "anon recalculate"     401 "$(code -X POST "$RECALC")"
leg "forged recalculate"   401 "$(code -X POST -H "Authorization: Bearer $FORGED" "$RECALC")"

echo "inv67 leg 2 — a viewer with the data-editor role (no manage)"
leg "editor GET fields (view works)" 200 "$(code -H "Authorization: Bearer $ED" "$API/layers/$LA/custom-fields")"
leg "editor PUT calc"      403 "$(code -X PUT -H "Authorization: Bearer $ED" -H "$JSON" -d "$SUM" "$CALC")"
leg "editor recalculate"   403 "$(code -X POST -H "Authorization: Bearer $ED" "$RECALC")"
leg "owner recalculate with nothing calculated" 409 "$(code -X POST -H "Authorization: Bearer $OWNER" "$RECALC")"

echo "inv67 leg 3 — what the owner may set"
leg "sum into a text field"  422 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"calc":{"op":"sum","fields":["a","b"]},"mode":"always"}' "$API/layers/$LA/custom-fields/$FX/calc")"
leg "an unknown operation"   422 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"calc":{"op":"eval","field":"a"},"mode":"always"}' "$CALC")"
leg "owner sets total = a + b" 200 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$SUM" "$CALC")"
leg "a loop (a = total x 2)" 422 "$(code -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"calc":{"op":"times","field":"total","by":2},"mode":"always"}' "$API/layers/$LA/custom-fields/$FA/calc")"

echo "inv67 leg 4 — the server's value, whatever the client sends"
GID="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"lon":-82.5,"lat":27.3,"props":{"a":2,"b":3,"total":999}}' "$API/layers/$LA/features" | jget 'd.get("id","")')"
leg "stored total" "5" "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$LA/features/$GID" | jget 'd["props"]["total"]')"
leg "field calculator on total" 422 "$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"op":"set","target_field":"total","value":1,"scope":{},"commit":true}' "$API/layers/$LA/features/calc")"

echo "inv67 leg 5 — recalculate, and an input that cannot be retired"
leg "owner recalculate rows>=1" "yes" "$(curl -sS -X POST -H "Authorization: Bearer $OWNER" "$RECALC" | jget '"yes" if d["rows"] >= 1 else "no"')"
leg "retire a (read by total)" 409 "$(code -X PATCH -H "Authorization: Bearer $OWNER" -H "$JSON" -d '{"active":false}' "$API/layers/$LA/custom-fields/$FA")"

[ "$fail" = 0 ] && echo "inv67: PASS" || echo "inv67: FAIL"
exit $fail
