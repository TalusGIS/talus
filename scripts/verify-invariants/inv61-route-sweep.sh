#!/usr/bin/env bash
# Invariant — every route refuses the callers its place on the route list says it must.
#
# api/tests/route_inventory.py lists every route the API registers with a word for who may call it,
# and a unit test keeps that list equal to the routes in the code. This script holds the RUNNING
# server to the same list. It reads the list as it is on this box, so there is no second list to
# keep, and a route added tomorrow is swept tomorrow.
#
#   [control] an anonymous GET /public/config -> 200 (the server answers), and each throwaway
#             account can read its own (empty) list of layers -> 200 (its token is good). Without
#             these, every refusal below could be a dead server or a dead token.
#   [role]    every route listed for administrators: a signed-in viewer -> 403, and a signed-in
#             publisher -> 403 (a publisher is not an administrator)
#             every route listed for publishers: a signed-in viewer -> 403
#   [anon]    every route that is not open, and that does not also serve the public: no credential
#             at all -> 401 (403 is accepted)
#
# Not here yet: the routes whose answer depends on the ITEM (may this caller see this layer?). Those
# need an item that exists and that the caller cannot see; a made-up id answers "not found" to
# everyone and would prove nothing. They are swept from fixtures in a later stage.
#
# What it creates: two throwaway accounts, a viewer and a publisher, removed at the end (the suite
# fails if either survives). Nothing else. Every id it sends is made up and every body it sends is
# a bare JSON string, which no route accepts as a body, so a route with its gate missing would turn
# the request away on its content; see _sweep.sh for how each answer is read, and for the routes
# reported as "not proven".
#
# The anonymous probes are paced under the rate limiter and take about three minutes.
#
# Needs the running stack + .env (throwaways via _principals.sh). bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv61: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
LIST="api/tests/route_inventory.py"

[ -f "$LIST" ] || { echo "inv61: SKIP — $LIST is not on this box, so there is no route list to sweep from"; exit 3; }
command -v python3 >/dev/null 2>&1 || { echo "inv61: SKIP — python3 is needed to read the route list"; exit 3; }

# shellcheck disable=SC1091
. scripts/verify-invariants/_sweep.sh
sw_init "$API" || { echo "inv61: FAIL — mktemp"; exit 2; }
ROUTES="$(mktemp "${TMPDIR:-/tmp}/sweep-routes.XXXXXX")" || { echo "inv61: FAIL — mktemp"; exit 2; }
# per the _principals.sh trap contract: declare leg_cleanup, never an own EXIT trap
leg_cleanup() { rm -f "$ROUTES"; sw_done; }

sw_routes "$LIST" > "$ROUTES" || { echo "inv61: FAIL — could not read $LIST"; rm -f "$ROUTES"; sw_done; exit 1; }
total="$(wc -l < "$ROUTES" | tr -d ' ')"
[ "$total" -gt 200 ] || { echo "inv61: FAIL — the route list gave only $total routes; refusing to call that a sweep"; rm -f "$ROUTES"; sw_done; exit 1; }
echo "inv61: route sweep = $API, $total routes on the list"

# [control] the server answers at all
rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 "$API/public/config")"
echo "  [control] anonymous GET /public/config -> $rc (expect 200)"
[ "$rc" = "200" ] || { echo "inv61: FAIL — the server did not answer; nothing below would prove anything"; rm -f "$ROUTES"; sw_done; exit 1; }

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh
tv_mint viewer    || { echo "inv61: FAIL — no viewer token"; exit 1; }
tv_mint publisher || { echo "inv61: FAIL — no publisher token"; exit 1; }
VIEWER="Bearer $TV_VIEWER_TOKEN"; PUBLISHER="Bearer $TV_PUBLISHER_TOKEN"

for who in viewer publisher; do
  if [ "$who" = viewer ]; then tok="$VIEWER"; else tok="$PUBLISHER"; fi
  rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -H "Authorization: $tok" "$API/me/layers")"
  echo "  [control] the $who reads its own layers -> $rc (expect 200)"
  [ "$rc" = "200" ] || { echo "inv61: FAIL — the $who's token is not accepted; its refusals would prove nothing"; exit 1; }
done

# [role] first, while the two tokens are fresh (they last about five minutes; this takes seconds)
echo "  [role] a viewer on every administrator and publisher route; a publisher on every administrator route"
while IFS="$(printf '\t')" read -r word method listed filled sign_in role module hides; do
  case "$word" in
    role:administrator)
      sw_probe role viewer    "$method" "$listed" "$filled" "$role" "$VIEWER"
      sw_probe role publisher "$method" "$listed" "$filled" "$role" "$PUBLISHER" ;;
    role:publisher)
      sw_probe role viewer    "$method" "$listed" "$filled" "$role" "$VIEWER" ;;
  esac
done < "$ROUTES"

# [anon] every route that requires a sign-in. `open` routes have nothing to refuse; `item-or-public`
# routes answer an anonymous caller according to the item, so they wait for the fixture stage.
echo "  [anon] no credential, on every route that requires a sign-in (paced; about three minutes)"
while IFS="$(printf '\t')" read -r word method listed filled sign_in role module hides; do
  case "$word" in
    open|item-or-public) : ;;
    *) sw_probe anon anonymous "$method" "$listed" "$filled" "$sign_in" ;;
  esac
done < "$ROUTES"

sw_report inv61
# nearly every route here refuses before its own code runs, so nearly every answer must be a refusal
if [ "$SW_FAIL" -eq 0 ] && sw_enough inv61 90; then echo "inv61: PASS"; exit 0; fi
echo "inv61: FAIL"; exit 1
