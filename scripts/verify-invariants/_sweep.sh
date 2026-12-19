#!/usr/bin/env bash
# _sweep.sh — the engine of the route sweep. SOURCED, never executed; the underscore name keeps it
# out of run.sh's inv*.sh glob.
#
# The route list (api/tests/route_inventory.py) says, for every route the API registers, who may call
# it. The sweep reads that list and asks the running server the same question, one route at a time:
# a caller who must not get in is sent to each route, and the route must refuse.
#
# What every probe has in common, so that a probe can do no harm even through a door that is open:
#   - every id in a path is made up (a layer that does not exist, an all-zero UUID);
#   - a request that carries a body carries the JSON string "sweep": well-formed JSON that is not a
#     valid body for any route (a route's body is an object or a list, never a bare string), so a
#     route that expects a body turns it away before acting on it. It has to be well-formed: the
#     framework decodes the JSON before it runs a route's dependencies, so a body that is not JSON at
#     all is answered "422, cannot decode" by every route, gated or not, and would prove nothing;
#   - an answer of 429 (the rate limiter) is waited out and asked again, and is never counted as a
#     refusal.
#
# How an answer is read (sw_judge):
#   PASS        the refusal the route's word calls for
#   FAIL        a 2xx (the caller got in); no answer at all; or, for a route whose refusal is a
#               dependency, ANY other answer. A dependency refuses before the path and the body
#               are validated, so "422, that is not a valid body" from such a route means the
#               refusal did not come first. So does a server error: either the request got as far
#               as the route's own code, or the check itself broke, and neither is a refusal.
#   NOT PROVEN  the route answered before its gate could be seen, and that is allowed for it: a route
#               that refuses inside its handler validates the request first, and a server error from
#               one says nothing about its gate; or the rate limiter outlasted every wait. Listed by
#               name, never counted as a refusal, never a failure.
#
# A sweep passes only when no probe failed AND enough of them were refusals (sw_enough): a server
# that answers nothing that can be read has proven nothing, and must not read as a pass.
#
# bash 3.2-safe (no declare -A / mapfile / ${var,,}); jq-free (python3); -sS curl.

SW_ZERO="00000000-0000-0000-0000-000000000000"
SW_NOLAYER="tal_00000000"

# sw_init <api-base> — temp files and counters. The caller's cleanup must call sw_done.
sw_init() {
  SW_API="$1"
  SW_BODY="$(mktemp "${TMPDIR:-/tmp}/sweep-body.XXXXXX")" || return 1
  SW_LOG="$(mktemp "${TMPDIR:-/tmp}/sweep-log.XXXXXX")" || return 1
  SW_PASS=0; SW_FAIL=0; SW_UNPROVEN=0
  SW_QUERY=""; SW_FORM=""; SW_JSON=""; SW_UPLOAD=""
  SW_ANON_PAUSE="${SW_ANON_PAUSE:-0.6}"      # seconds between anonymous probes (the limiter allows 120 a minute)
  SW_RETRY_WAIT="${SW_RETRY_WAIT:-12}"       # seconds to wait when answered 429
}

sw_done() { rm -f "${SW_BODY:-}" "${SW_LOG:-}"; }

# sw_routes <list.py> — one line for each method of each route:
#   word, METHOD, path as listed, path with made-up ids, where the sign-in is refused, where the
#   role is refused, module, hides          (tab-separated; `-` where a column does not apply)
# "where it is refused" is `dep` when a dependency turns the caller away, and `handler` when the
# handler does (the routes the list names for that, and the `...-auth` paths, whose shared guard
# runs inside the handler). `module` is the Talus+ module a route belongs to. `hides` is `hides` for
# a route that answers "not found" to a caller who is not signed in. The list is plain data; it is
# read, never imported as a module.
sw_routes() {
  python3 - "$1" "$SW_ZERO" "$SW_NOLAYER" <<'PY'
import re, sys
path, zero, nolayer = sys.argv[1], sys.argv[2], sys.argv[3]
ns = {}
exec(compile(open(path).read(), path, "exec"), ns)
in_handler = set(ns.get("SIGN_IN_CHECKED_IN_HANDLER", ()))
role_in_handler = set(ns.get("ROLE_CHECKED_IN_HANDLER", ()))
hides = set(ns.get("ANSWERS_NOT_FOUND_TO_ANONYMOUS", ()))

def made_up(m):
    name = m.group(1).split(":")[0]
    if name in ("layer_id", "slot", "source_id", "table_id"):
        return nolayer
    if name in ("z", "x", "y", "objectid"):
        return "0"
    if name == "attachment_id" and "/FeatureServer/" in m.string:
        return "0"            # the GeoServices paths number their attachments
    if name == "item_type":
        return "layer"
    if name == "filename":
        return "sweep.txt"
    if name in ("field", "schema", "table", "path", "client_id"):
        return "sweep"
    return zero

for key, value in ns["ROUTES"].items():
    word = value if isinstance(value, str) else value[0]
    module = "-" if isinstance(value, str) else value[1]
    methods, listed = key.split(" ", 1)
    first = listed.strip("/").split("/", 1)[0]
    sign_in = "handler" if (key in in_handler or first.endswith("-auth")) else "dep"
    role = "handler" if key in role_in_handler else "dep"
    filled = re.sub(r"\{([^}]+)\}", made_up, listed)
    for method in methods.split("|"):
        if method != "HEAD":
            print("\t".join((word, method, listed, filled, sign_in, role, module, "hides" if key in hides else "-")))
PY
}

# sw_send <METHOD> <filled path> [authorization header value] — sets SW_CODE. Waits out a 429.
# Optional settings, for a caller that knows a route needs more than a path to be reached:
#   SW_QUERY   a query string to add, with its leading "?"
#   SW_FORM    name=value pairs, one to a line, sent as a form INSTEAD of the JSON string (the
#              GeoServices doors read a form)
#   SW_JSON    a JSON body to send INSTEAD of the string "sweep": a body the route accepts, so that
#              the route gets as far as looking at the caller
#   SW_UPLOAD  a file to send as a multipart upload in the field `file`, instead of any body
# Every write also carries `If-Match: "0"`: a route that asks for a version before it looks at the
# caller answers "428, send a version" without one, and "0" is never a real version.
sw_send() {
  _m="$1"; _p="$2"; _auth="${3:-}"; _tries=0
  while :; do
    set -- -sS -o "$SW_BODY" -w '%{http_code}' --max-time 30 -X "$_m"
    [ -n "$_auth" ] && set -- "$@" -H "Authorization: $_auth"
    case "$_m" in
      POST|PUT|PATCH|DELETE)
        set -- "$@" -H 'If-Match: "0"'
        if [ -n "${SW_UPLOAD:-}" ]; then
          set -- "$@" -F "file=@$SW_UPLOAD;type=image/png;filename=sweep.png"
        elif [ -n "${SW_FORM:-}" ]; then
          _ifs="$IFS"; IFS='
'
          for _kv in $SW_FORM; do set -- "$@" --data-urlencode "$_kv"; done
          IFS="$_ifs"
        elif [ "$_m" != DELETE ]; then
          _json='"sweep"'; [ -n "${SW_JSON:-}" ] && _json="$SW_JSON"
          set -- "$@" -H 'Content-Type: application/json' --data-binary "$_json"
        fi ;;
    esac
    SW_CODE="$(curl "$@" "$SW_API$_p${SW_QUERY:-}" 2>/dev/null)" || SW_CODE="000"
    [ "$SW_CODE" = "429" ] || return 0
    _tries=$((_tries + 1))
    [ "$_tries" -ge 6 ] && return 0
    sleep "$SW_RETRY_WAIT"
  done
}

# sw_judge <leg: anon|role> <code> <where it refuses: dep|handler> — prints PASS, FAIL or NOT_PROVEN
sw_judge() {
  case "$1:$2" in
    anon:401|anon:403|role:403) echo PASS; return ;;
  esac
  case "$2" in
    2??|000) echo FAIL; return ;;
    429) echo NOT_PROVEN; return ;;          # throttled to the end
  esac
  # A signed-in probe answered 401 means the token itself was rejected: nothing was proven about
  # the route, and something is wrong with the run.
  [ "$1:$2" = "role:401" ] && { echo FAIL; return; }
  if [ "$3" = "dep" ]; then echo FAIL; else echo NOT_PROVEN; fi
}

# sw_probe <leg> <who, for the report> <METHOD> <listed path> <filled path> <dep|handler> [authorization]
sw_probe() {
  _leg="$1"; _who="$2"; _method="$3"; _listed="$4"; _filled="$5"; _where="$6"; _authv="${7:-}"
  [ -z "$_authv" ] && sleep "$SW_ANON_PAUSE"
  sw_send "$_method" "$_filled" "$_authv"
  _verdict="$(sw_judge "$_leg" "$SW_CODE" "$_where")"
  case "$_verdict" in
    PASS) SW_PASS=$((SW_PASS + 1)) ;;
    FAIL) SW_FAIL=$((SW_FAIL + 1))
          echo "  FAIL        $SW_CODE  $_who $_method $_listed — $(head -c 160 "$SW_BODY" 2>/dev/null)" ;;
    *)    SW_UNPROVEN=$((SW_UNPROVEN + 1)) ;;
  esac
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$_leg" "$_who" "$_method" "$_listed" "$_verdict" "$SW_CODE" >> "$SW_LOG"
}

# sw_probe_closed <who, for the report> <METHOD> <listed path> <filled path> [authorization]
# For a Talus+ module that is installed and NOT licensed: every one of its routes must answer as if
# it did not exist, to everyone. The module's licence check answers 404 with exactly {"detail":"Not
# Found"}; a route that got past it and then failed to find a made-up id says something else, so the
# body is read as well as the code. The check comes before the route's own code, so a server error is
# no more the right answer here than anything else is.
sw_probe_closed() {
  _who="$1"; _method="$2"; _listed="$3"; _filled="$4"; _authv="${5:-}"
  [ -z "$_authv" ] && sleep "$SW_ANON_PAUSE"
  sw_send "$_method" "$_filled" "$_authv"
  _verdict=FAIL
  case "$SW_CODE" in
    404) [ "$(tr -d ' \n' < "$SW_BODY" 2>/dev/null)" = '{"detail":"NotFound"}' ] && _verdict=PASS ;;
    429) _verdict=NOT_PROVEN ;;
  esac
  case "$_verdict" in
    PASS) SW_PASS=$((SW_PASS + 1)) ;;
    FAIL) SW_FAIL=$((SW_FAIL + 1))
          echo "  FAIL        $SW_CODE  $_who $_method $_listed (unlicensed module) — $(head -c 160 "$SW_BODY" 2>/dev/null)" ;;
    *)    SW_UNPROVEN=$((SW_UNPROVEN + 1)) ;;
  esac
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' closed "$_who" "$_method" "$_listed" "$_verdict" "$SW_CODE" >> "$SW_LOG"
}

# sw_report <name> — the summary, the routes not proven by name, and (when SWEEP_RESULT names a file)
# every probe's line written there for whoever keeps the books.
sw_report() {
  if [ "$SW_UNPROVEN" -gt 0 ]; then
    echo "  not proven (the route answered before its gate could be seen; a code ending in = means no other caller was seen to be answered differently):"
    awk -F'\t' '$5 == "NOT_PROVEN" { printf "    %s  %s %s %s\n", $6, $2, $3, $4 }' "$SW_LOG"
  fi
  [ -n "${SWEEP_RESULT:-}" ] && cp "$SW_LOG" "$SWEEP_RESULT"
  echo "$1: $SW_PASS refused as they must, $SW_FAIL FAILED, $SW_UNPROVEN not proven"
}

# sw_enough <name> <percent> — whether at least this share of the probes were refusals; says so when not.
sw_enough() {
  _sent=$((SW_PASS + SW_FAIL + SW_UNPROVEN))
  [ "$_sent" -gt 0 ] && [ $((SW_PASS * 100)) -ge $(($2 * _sent)) ] && return 0
  echo "$1: too little was proven: $SW_PASS of $_sent answers were refusals, and a pass needs at least $2 in 100"
  return 1
}
