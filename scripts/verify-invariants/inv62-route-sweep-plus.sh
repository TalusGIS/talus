#!/usr/bin/env bash
# Invariant — every Talus+ route refuses the callers its place on the Talus+ route list says it must,
# and a module that is installed but not licensed answers as if it were not there at all.
#
# This is inv61 for the Talus+ modules, on the same engine (_sweep.sh) and the same rules. The Talus+
# route list ships inside the Talus+ api image, so it is read out of the running container: the list
# swept is the list of the code that is serving.
#
#   [control] an anonymous GET /public/config -> 200, and each throwaway account can read its own
#             layers -> 200.
#   For each module that is installed AND licensed on this box:
#   [role]    every route listed for administrators: a signed-in viewer -> 403, a signed-in
#             publisher -> 403; every route listed for publishers: a signed-in viewer -> 403
#   [anon]    every route that requires a sign-in: no credential -> 401. Left for the fixture stage:
#             routes that also serve the public, and the report routes that answer "not found" to an
#             anonymous caller (with a made-up id, "not found" is what any caller would get).
#   For each module that is installed and NOT licensed:
#   [closed]  every one of its routes, to a signed-in ADMINISTRATOR and to no credential -> 404 with
#             the body the licence check gives, and no other.
#   A module whose code is in the image but which this server was not told to mount has no routes
#   to sweep; it is named, and the run reads PARTIAL.
#
# What it creates: a throwaway viewer and publisher, and a throwaway administrator ONLY when some
# module is unlicensed; all removed at the end. Nothing else. Ids are made up and bodies are a bare
# JSON string, as in inv61. It never writes a licence, never touches an AI token on purpose, and
# reaches no gateway. (Like inv61 it does send each route its refusal probe, the two AI-token routes
# among them; a refused request changes nothing.)
#
# SKIP on a Community box, and on a Talus+ image from before the route list existed.
# Needs the running stack + .env. bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv62: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
IN_IMAGE="/app/paid/tests/route_inventory_paid.py"

# ---- what is installed, and what is licensed (the same two probes _paid.sh makes, once each) ----
probe="$(docker compose exec -T api sh -c 'printf "ENV|%s" "${TALUS_EXTRA_MODULES:-}"' < /dev/null 2>/dev/null)"
case "$probe" in ENV\|*) : ;; *) echo "inv62: FAIL — cannot read the api container's environment (is the stack up?)"; exit 1 ;; esac
INSTALLED=""
for m in $(printf '%s' "${probe#ENV|}" | tr ',' ' '); do
  case "$m" in paid.*) INSTALLED="$INSTALLED ${m#paid.}" ;; esac
done
[ -n "$INSTALLED" ] || { echo "inv62: SKIP — no Talus+ module is installed on this box"; exit 3; }

lic="$(docker compose exec -T api python -c '
from app.entitlement_runtime import current_status
s = current_status()
print("LIC " + ("1" if s.signed_and_valid else "0") + " ," + ",".join(sorted(s.modules)) + ",")
' < /dev/null 2>/dev/null | tail -1)"
case "$lic" in
  "LIC 1 "*) LICENSED="${lic#LIC 1 }" ;;
  "LIC 0 "*) LICENSED="," ;;
  *) echo "inv62: FAIL — the entitlement probe gave no verdict (got: '${lic:-nothing}')"; exit 1 ;;
esac

# state <module> -> licensed | unlicensed | absent
state() {
  case " $INSTALLED " in *" $1 "*) : ;; *) echo absent; return ;; esac
  case "$LICENSED" in *",$1,"*) echo licensed ;; *) echo unlicensed ;; esac
}

command -v python3 >/dev/null 2>&1 || { echo "inv62: SKIP — python3 is needed to read the route list"; exit 3; }
# shellcheck disable=SC1091
. scripts/verify-invariants/_sweep.sh
# shellcheck disable=SC1091
. scripts/verify-invariants/_paid.sh
TV_PAID_NAME=inv62; TV_PAID_MODE="installed:${INSTALLED# }"
sw_init "$API" || { echo "inv62: FAIL — mktemp"; exit 2; }
LIST="$(mktemp "${TMPDIR:-/tmp}/sweep-pluslist.XXXXXX")" || { echo "inv62: FAIL — mktemp"; exit 2; }
ROUTES="$(mktemp "${TMPDIR:-/tmp}/sweep-plusroutes.XXXXXX")" || { echo "inv62: FAIL — mktemp"; exit 2; }
leg_cleanup() { rm -f "$LIST" "$ROUTES"; sw_done; }

docker compose exec -T api cat "$IN_IMAGE" > "$LIST" < /dev/null 2>/dev/null
[ -s "$LIST" ] || { echo "inv62: SKIP — this Talus+ image carries no route list ($IN_IMAGE), so there is nothing to sweep from"; leg_cleanup; exit 3; }
sw_routes "$LIST" > "$ROUTES" || { echo "inv62: FAIL — could not read the Talus+ route list"; leg_cleanup; exit 1; }
total="$(wc -l < "$ROUTES" | tr -d ' ')"
[ "$total" -gt 40 ] || { echo "inv62: FAIL — the Talus+ route list gave only $total routes; refusing to call that a sweep"; leg_cleanup; exit 1; }

need_admin=0; summary=""
for m in $(cut -f7 "$ROUTES" | sort -u); do
  st="$(state "$m")"; summary="$summary $m=$st"
  [ "$st" = unlicensed ] && need_admin=1
  [ "$st" = absent ] && tv_env_leg "module $m" "its code is in the image but this server was not told to mount it"
done
echo "inv62: Talus+ route sweep = $API, $total routes on the list;$summary"

rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 "$API/public/config")"
echo "  [control] anonymous GET /public/config -> $rc (expect 200)"
[ "$rc" = "200" ] || { echo "inv62: FAIL — the server did not answer; nothing below would prove anything"; leg_cleanup; exit 1; }

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh
tv_mint viewer    || { echo "inv62: FAIL — no viewer token"; exit 1; }
tv_mint publisher || { echo "inv62: FAIL — no publisher token"; exit 1; }
VIEWER="Bearer $TV_VIEWER_TOKEN"; PUBLISHER="Bearer $TV_PUBLISHER_TOKEN"; ADMIN=""
if [ "$need_admin" -eq 1 ]; then
  tv_mint admin || { echo "inv62: FAIL — no administrator token"; exit 1; }
  ADMIN="Bearer $TV_ADMIN_TOKEN"
fi
for who in viewer publisher administrator; do
  case "$who" in viewer) tok="$VIEWER" ;; publisher) tok="$PUBLISHER" ;; *) tok="$ADMIN" ;; esac
  [ -n "$tok" ] || continue
  rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -H "Authorization: $tok" "$API/me/layers")"
  echo "  [control] the $who reads its own layers -> $rc (expect 200)"
  [ "$rc" = "200" ] || { echo "inv62: FAIL — the $who's token is not accepted; its refusals would prove nothing"; exit 1; }
done

TAB="$(printf '\t')"
# signed-in probes first, while the tokens are fresh
echo "  [role] licensed modules: a viewer on every administrator and publisher route; a publisher on every administrator route"
[ "$need_admin" -eq 1 ] && echo "  [closed] unlicensed modules: an administrator on every route"
while IFS="$TAB" read -r word method listed filled sign_in role module hides; do
  case "$(state "$module")" in
    licensed)
      case "$word" in
        role:administrator)
          sw_probe role viewer    "$method" "$listed" "$filled" "$role" "$VIEWER"
          sw_probe role publisher "$method" "$listed" "$filled" "$role" "$PUBLISHER" ;;
        role:publisher)
          sw_probe role viewer    "$method" "$listed" "$filled" "$role" "$VIEWER" ;;
      esac ;;
    unlicensed) sw_probe_closed administrator "$method" "$listed" "$filled" "$ADMIN" ;;
  esac
done < "$ROUTES"

echo "  [anon] no credential: licensed modules, every route that requires a sign-in; unlicensed modules, every route (paced)"
while IFS="$TAB" read -r word method listed filled sign_in role module hides; do
  case "$(state "$module")" in
    licensed)
      case "$word:$hides" in
        open:*|item-or-public:*|*:hides) : ;;
        *) sw_probe anon anonymous "$method" "$listed" "$filled" "$sign_in" ;;
      esac ;;
    unlicensed) sw_probe_closed anonymous "$method" "$listed" "$filled" ;;
  esac
done < "$ROUTES"

sw_report inv62
tv_partial_report
# nearly every route here refuses before its own code runs, so nearly every answer must be a refusal
if [ "$SW_FAIL" -eq 0 ] && sw_enough inv62 90; then echo "inv62: PASS"; exit 0; fi
echo "inv62: FAIL"; exit 1
