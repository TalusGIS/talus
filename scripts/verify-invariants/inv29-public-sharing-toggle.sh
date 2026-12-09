#!/usr/bin/env bash
# Invariant — the public-sharing MASTER toggle (decision-public-sharing-reachable.md).
#
# This slice moves control of anonymous data exposure from an environment variable to a web form.
# That IS the security content of the slice, so this leg proves the control by REQUEST, never by
# reading a flag: the assertions below fetch actual public content and check whether bytes come
# back.
#
#   [1]  anon    GET  /org-settings/public-sharing -> 401   (anon cannot read the setting)
#   [2]  anon    PUT  /org-settings/public-sharing -> 401
#   [3]  viewer  PUT  /org-settings/public-sharing -> 403   (threat 1: non-admin cannot flip it)
#   [4]  admin   PUT {enabled:true}  -> 200, enabled=true
#   [5]  anon    GET the public fixture map           -> 200 (positive control: ON really serves)
#   [6]  admin   PUT {enabled:false} -> 200, enabled=false
#   [7]  anon    GET the SAME map                     -> 404 (threat 3: OFF stops serving an
#        already-public item — the READ gate, not just the write gate)
#   [8]  anon    GET /public/config  -> publicAnonAccessEnabled=false while OFF
#   [9]  anon    GET /open-data/dcat -> empty dataset list while OFF (the Open Data half)
#   [10] admin   PUT the fixture map's shares publicAccess=true while OFF -> 403 (the WRITE gate)
#   [11] UPGRADE ROW (threat 4): column NULL + env -> resolves to the ENV value, so an existing
#        public deployment is not silently un-published by V092. Set NULL by psql (there is no API
#        that writes NULL — the admin control is deliberately two-state), then prove the resolved
#        value by anon request and compare against PUBLIC_ANON_ACCESS_ENABLED in ./.env. Whichever
#        of the decision doc's two NULL rows this box embodies is the one proven; the leg says which.
#   [12] threat 6 (divergence): no call site outside the resolver module reads
#        settings.public_anon_access_enabled directly, so the read gate and the write gate can
#        never resolve differently.
#
# FIXTURE: the leg mints an admin, creates its own throwaway web map and shares it publicly, and
# tears both down in leg_cleanup — so it proves the gate against a REAL public item on any box,
# clean or dev, without depending on pre-existing content.
#
# THIS SUITE RUNS ON REAL SERVERS, and this leg turns the switch on, off and to "not set". So:
#
#   - The stored value is READ FIRST — before any probe, any throwaway account and any write — and
#     leg_cleanup puts back exactly that value and nothing else. If it cannot be read, the leg FAILs
#     without changing the switch. If the leg exits early or is interrupted before the read, cleanup
#     writes nothing. If a probe that must be refused ([2], [3]) is ever allowed, the leg puts
#     back the switch that probe flipped and FAILs at once, without running anything else.
#     Cleanup undoes only what this run wrote: a change somebody else made meanwhile is left alone.
#   - It never turns public sharing ON where that could publish something. Where public sharing is
#     off and an administrator turned it off, or items are still marked public, [4]-[7] and [11] are
#     skipped BY NAME and the run reads PARTIAL. The fixture map is then never made public, and the
#     legs that only read or must be refused still run against the server as it is: [1]-[3], [8],
#     [9], [10], [12].
#   - Where public sharing is ON, every leg runs, and [6] to [11] turn it off for about half a
#     second. Public maps answer "not found" for that moment; nothing is exposed. That is what this
#     leg exists to prove, and it is accepted.
#   - A script killed outright (kill -9, power loss) cannot put anything back. After a run that
#     ended that way, look at Admin -> Sharing.
#
# Needs the running stack + ./.env (throwaways self-provisioned via _principals.sh).
# bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv29: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
URL="$API/org-settings/public-sharing"
jget(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
fail=0

# State the leg mutates; leg_cleanup puts every one of them back.
INV29_MAP=""          # fixture web map id

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh

# ---- the public-sharing switch: read it exactly, put it back exactly -----------------------------
# (The same block is in inv29, inv30, inv31 and inv34. Keep the four copies identical.)
# The switch is one stored value with three states: on, off, or not set ("follow the deployment
# default" from ./.env). An administrator sets on or off in Admin -> Sharing; nothing in the product
# writes "not set". THIS SUITE RUNS ON REAL SERVERS, so a script that changes the switch must put
# back exactly what was there, must never put back a value it did not read, and must undo only what
# it changed itself:
#   ps_capture   reads the stored value into PS_ORIG as t | f | null. Returns 1, and records
#                nothing, when it cannot be read: a failed read is never taken for "not set".
#   ps_set       writes t | f | null and remembers it in PS_LAST. Called only after a good read.
#   ps_restore   undoes this run's own change: if the switch still reads what this run last wrote,
#                it puts back what ps_capture read, and reads it again to be sure. It does NOTHING
#                when nothing was read or this run never wrote the switch, so it is safe in a
#                cleanup declared early, on any early exit and on an interrupt. If somebody else
#                changed the switch in the meantime, it leaves their value and says so. If the value
#                cannot be put back it prints RESIDUE lines saying what the switch was and where to
#                set it, and the run exits non-zero.
#
# And a script must not PUBLISH anything by testing. While the switch is on, every item marked public
# is served to anyone who asks, so turning it on for a test is harmless only where nothing is marked
# public and no administrator has turned it off:
#   ps_decide    says what this script may do, in PS_MODE:
#                  on    public sharing is already on here: run the public legs, write nothing.
#                  turn  it is off, no administrator ever set it, and nothing is marked public (a
#                        fresh install): the script may turn it on for its public legs.
#                  hold  it is off, and an administrator turned it off, or items are still marked
#                        public, or they could not be counted: do NOT turn it on. PS_WHY says
#                        which. The legs that need it on are skipped by name and the run reads
#                        PARTIAL (ps_partial).
#                Returns 1 when the stored value or the server's own answer cannot be read, when
#                they disagree, or when the stored value changed since ps_capture: the caller FAILs
#                without writing.
#   ps_public_marks   how many items are marked public, read from the authorization store itself
#                for every kind of item its model lets be marked public — not from a count the
#                product reports. Prints a number, or nothing when it cannot be read.
# Cleanup can run from the exit trap while the shell is inside a call whose output is being thrown
# away (an interrupt landing in `some_function >/dev/null`), and it would inherit that. So what
# ps_restore has to say goes to the script's own output, kept here.
exec 8>&1 9>&2
PS_ORIG=""   # t | f | null once ps_capture has read the switch; empty = nothing read, restore nothing
PS_LAST=""   # what THIS run last wrote (t | f | null); empty = this run has not written the switch
PS_MODE=""   # on | turn | hold, once ps_decide has answered
PS_WHY=""    # for hold: why the switch was left alone
ps_psql(){ # <sql> -> one value, whitespace stripped; empty on any failure
  docker compose exec -T postgres psql -U "${TV_PGUSER:-talus}" -d "${TV_PGDB:-talusgis}" -tA \
    -c "$1" < /dev/null 2>/dev/null | tr -d '[:space:]'
}
ps_read(){ # prints t | f | null, or nothing when the stored value cannot be read
  # The 'col=' prefix is what tells "not set" (col=null) from "no answer" (an empty string).
  _ps_v="$(ps_psql "SELECT 'col=' || COALESCE(public_sharing_enabled::text, 'null') FROM platform.org_settings WHERE id = true;")"
  case "$_ps_v" in
    col=true)  echo t ;;
    col=false) echo f ;;
    col=null)  echo null ;;
    *) : ;;
  esac
}
ps_words(){ # <t|f|null> -> how an administrator would say it
  case "$1" in
    t) echo "on" ;;
    f) echo "off" ;;
    null) echo "not set (follows the deployment default)" ;;
    *) echo "unreadable" ;;
  esac
}
ps_capture(){
  tv_init >/dev/null 2>&1 || true   # the database's name, from ./.env
  PS_ORIG="$(ps_read)"
  [ -n "$PS_ORIG" ]
}
ps_set(){ # <t|f|null>
  case "$1" in
    t)    PS_LAST=t;    ps_psql "UPDATE platform.org_settings SET public_sharing_enabled = true  WHERE id = true;" >/dev/null ;;
    f)    PS_LAST=f;    ps_psql "UPDATE platform.org_settings SET public_sharing_enabled = false WHERE id = true;" >/dev/null ;;
    null) PS_LAST=null; ps_psql "UPDATE platform.org_settings SET public_sharing_enabled = NULL  WHERE id = true;" >/dev/null ;;
    *) return 1 ;;
  esac
}
ps_restore(){
  [ -n "$PS_ORIG" ] || return 0          # nothing was read, so there is nothing this run may write
  [ -n "$PS_LAST" ] || return 0          # this run never wrote the switch: it is not ours to touch
  _ps_wrote="$PS_LAST"
  _ps_now="$(ps_read)"
  if [ -n "$_ps_now" ] && [ "$_ps_now" != "$PS_ORIG" ] && [ "$_ps_now" != "$_ps_wrote" ]; then
    echo "  NOTE: somebody else changed the public-sharing switch during this run (found: $(ps_words "$PS_ORIG"); this run last set: $(ps_words "$_ps_wrote"); now: $(ps_words "$_ps_now")). Left as it now is." >&8
    return 0
  fi
  if [ "$_ps_now" != "$PS_ORIG" ]; then
    ps_set "$PS_ORIG"
    _ps_now="$(ps_read)"
  fi
  if [ "$_ps_now" = "$PS_ORIG" ]; then
    echo "  ... public-sharing switch is as it was found: $(ps_words "$PS_ORIG")" >&8
    return 0
  fi
  echo "  RESIDUE: the public-sharing switch could NOT be put back. It was: $(ps_words "$PS_ORIG"). It now reads: $(ps_words "$_ps_now")." >&9
  case "$PS_ORIG" in
    t) echo "  RESIDUE: turn it back on in Admin -> Sharing." >&9 ;;
    f) echo "  RESIDUE: turn it back OFF in Admin -> Sharing — until then, items marked public may be served to signed-out visitors." >&9 ;;
    *) echo "  RESIDUE: it was never set here, and the web form cannot un-set it: choose on or off in Admin -> Sharing to match PUBLIC_ANON_ACCESS_ENABLED in ./.env." >&9 ;;
  esac
  TV_RESIDUE=1    # the helper's exit trap turns this into a non-zero exit
  return 1
}
ps_effective(){ # signed out: is public sharing on in effect? prints True | False, or nothing
  curl -sS "$API/public/config" 2>/dev/null \
    | python3 -c "import sys,json;print(json.load(sys.stdin)['publicAnonAccessEnabled'])" 2>/dev/null
}
ps_public_marks(){ # prints how many public marks the authorization store holds, or nothing
  _ps_store="$(tv_env OPENFGA_STORE_ID)"; _ps_model="$(tv_env OPENFGA_MODEL_ID)"
  [ -n "$_ps_store" ] && [ -n "$_ps_model" ] || return 0
  # 1. Which kinds of item can be marked public at all? Ask the model, so a kind added later counts.
  _ps_types="$(docker compose run --rm -T openfga-cli -c "curl -sS http://openfga:8080/stores/$_ps_store/authorization-models/$_ps_model" 2>/dev/null \
    | python3 -c '
import sys, json, re
defs = json.load(sys.stdin)["authorization_model"]["type_definitions"]
kinds = [d["type"] for d in defs if "public_shared" in (d.get("relations") or {})]
if kinds and all(re.match("^[a-z_]+$", k) for k in kinds):
    print(" ".join(kinds))
' 2>/dev/null)"
  [ -n "$_ps_types" ] || return 0
  # 2. One read per kind: is anything of that kind marked public?
  _ps_cmd=""
  for _ps_t in $_ps_types; do
    _ps_cmd="$_ps_cmd curl -sS -X POST http://openfga:8080/stores/$_ps_store/read -H 'content-type: application/json' -d '{\"tuple_key\":{\"user\":\"user:*\",\"relation\":\"public_shared\",\"object\":\"$_ps_t:\"},\"page_size\":50}'; echo;"
  done
  docker compose run --rm -T openfga-cli -c "$_ps_cmd" 2>/dev/null | python3 -c '
import sys, json
want = int(sys.argv[1]); total = 0; seen = 0
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    marks = json.loads(line)["tuples"]      # an error answer has no "tuples": no number is printed
    if not isinstance(marks, list):
        sys.exit(1)
    total += len(marks); seen += 1
if seen == want:
    print(total)
' "$(printf '%s\n' $_ps_types | grep -c .)" 2>/dev/null
}
ps_decide(){
  PS_MODE=""; PS_WHY=""
  [ -n "$PS_ORIG" ] || ps_capture || return 1
  [ "$(ps_read)" = "$PS_ORIG" ] || return 1     # it changed since it was read: do not guess
  _ps_eff="$(ps_effective)"
  case "$_ps_eff:$PS_ORIG" in
    True:t|True:null) PS_MODE=on; return 0 ;;
    False:f) PS_MODE=hold; PS_WHY="an administrator turned public sharing off on this server"; return 0 ;;
    False:null) : ;;   # off by default and never set: allowed only if nothing is marked public
    *) return 1 ;;     # no answer, or the stored value and the server's answer disagree
  esac
  _ps_n="$(ps_public_marks)"
  case "$_ps_n" in
    0) PS_MODE=turn ;;
    ''|*[!0-9]*) PS_MODE=hold; PS_WHY="whether anything on this server is marked public could not be read" ;;
    *) PS_MODE=hold; PS_WHY="items on this server are marked public ($_ps_n found), and turning public sharing on would serve them" ;;
  esac
  return 0
}
ps_partial(){ # <script id> <number of legs skipped>
  echo "PARTIAL: $1 — $2 leg(s) skipped by name above, so that this run does not turn public sharing on: $PS_WHY"
  if [ -n "${TV_PARTIAL_FILE:-}" ]; then echo "$1($2)" >> "$TV_PARTIAL_FILE"; fi
  return 0
}
# ---- end of the public-sharing switch block ------------------------------------------------------

leg_cleanup(){
  # Put the switch back EXACTLY as found ("not set" stays "not set" — the upgrade row must not be
  # manufactured by this leg), then drop the fixture map. ps_restore undoes only what this run
  # itself wrote, and nothing at all unless the switch was read, so this is safe however early the
  # leg stops.
  ps_restore
  if [ -n "$INV29_MAP" ] && [ -n "${TV_ADMIN_TOKEN:-}" ]; then
    curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $TV_ADMIN_TOKEN" "$API/web-maps/$INV29_MAP"
  fi
}

# Read the switch BEFORE anything else. Nothing below runs against a switch this leg could not read.
if ! ps_capture; then
  echo "inv29: FAIL — could not read the public-sharing switch; not changing it"
  exit 1
fi
echo "  ... the public-sharing switch as found: $(ps_words "$PS_ORIG")"

# ---- [1][2] anonymous ------------------------------------------------------------------------
rc=$(curl -sS -o /dev/null -w '%{http_code}' "$URL")
echo "  [1] anon GET  -> $rc (expect 401)"
case "$rc" in
  401) : ;;
  2*) echo "      FAIL: anon can read the public-sharing setting ($rc)"; fail=1 ;;
  *)  echo "      FAIL: expected 401, got $rc"; fail=1 ;;
esac

rc=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H 'Content-Type: application/json' \
     -d '{"enabled":true}' "$URL")
echo "  [2] anon PUT  -> $rc (expect 401)"
case "$rc" in
  401) : ;;
  2*) echo "      FAIL: ANON FLIPPED THE MASTER SWITCH ($rc)"
      PS_LAST=t; ps_restore     # the probe wrote "on": put back what was there, and stop here
      echo "inv29: FAIL"; exit 1 ;;
  *)  echo "      FAIL: expected 401, got $rc"; fail=1 ;;
esac

# ---- [3] authenticated NON-admin (threat 1) ---------------------------------------------------
tv_mint viewer || { echo "inv29: FAIL — no viewer token"; exit 1; }
rc=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer $TV_VIEWER_TOKEN" \
     -H 'Content-Type: application/json' -d '{"enabled":true}' "$URL")
echo "  [3] viewer PUT -> $rc (expect 403)"
case "$rc" in
  403) : ;;
  2*) echo "      FAIL: a NON-ADMIN turned public sharing on ($rc)"
      PS_LAST=t                 # the probe wrote "on": leg_cleanup puts back what was there
      echo "inv29: FAIL"; exit 1 ;;
  *)  echo "      FAIL: expected 403, got $rc"; fail=1 ;;
esac

# ---- admin + fixture --------------------------------------------------------------------------
tv_mint admin || { echo "inv29: FAIL — no admin token"; exit 1; }
ADM="$TV_ADMIN_TOKEN"
tv_init || exit 1

# May this run turn public sharing on? (on / turn / hold — see the block above.)
if ! ps_decide; then
  echo "inv29: FAIL — could not tell whether turning public sharing on here would publish anything; not changing it"
  exit 1
fi
case "$PS_MODE" in
  on)   echo "  ... public sharing is on here: every leg runs; [6]-[11] turn it off for about half a second" ;;
  turn) echo "  ... public sharing is off, never set, and nothing is marked public: every leg runs" ;;
  hold) echo "  ... NOT turning public sharing on: $PS_WHY" ;;
esac
skipped=0
skip_leg(){ echo "  SKIP-LEG $1 — it needs public sharing turned on; $PS_WHY"; skipped=$((skipped + 1)); }

MAP_BODY='{"title":"inv29 public sharing fixture","definition":{"version":1,"basemap":"light","operationalLayers":[],"initialView":{"center":[-83.0,42.3],"zoom":10}}}'
INV29_MAP="$(curl -sS -X POST -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' \
             -d "$MAP_BODY" "$API/web-maps" | jget 'd["id"]')"
if [ -z "$INV29_MAP" ]; then
  echo "inv29: FAIL — could not create the fixture web map (admin POST /web-maps)"
  exit 1
fi
if [ "$PS_MODE" = "hold" ]; then
  echo "  ... fixture web map $INV29_MAP created (kept private: public sharing stays off)"
  skip_leg "[4] admin PUT enabled=true"
  skip_leg "[5] anon GET the public map (toggle ON)"
  skip_leg "[6] admin PUT enabled=false"
  skip_leg "[7] anon GET the SAME map (toggle OFF)"
else
# The toggle must be ON to make the fixture public (the write gate is the thing under test).
PS_LAST=t   # from here this run writes the switch through the api; leg_cleanup undoes it
curl -sS -o /dev/null -X PUT -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' \
  -d '{"enabled":true}' "$URL"
sc=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer $ADM" \
     -H 'Content-Type: application/json' -d '{"organizationOnly":false,"groups":[],"publicAccess":true}' \
     "$API/web-maps/$INV29_MAP/shares")
if [ "$sc" != "200" ]; then
  echo "inv29: FAIL — could not share the fixture map publicly (PUT shares -> $sc)"
  exit 1
fi
echo "  ... fixture public web map $INV29_MAP created + shared"

# ---- [4][5] ON serves ------------------------------------------------------------------------
BODY="$(curl -sS -X PUT -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' \
        -d '{"enabled":true}' "$URL")"
EN="$(printf '%s' "$BODY" | jget 'd["enabled"]')"
echo "  [4] admin PUT enabled=true -> enabled=${EN:-?} (expect True)"
[ "$EN" = "True" ] || { echo "      FAIL: toggle did not turn on ($(printf '%.200s' "$BODY"))"; fail=1; }

rc=$(curl -sS -o /dev/null -w '%{http_code}' "$API/web-maps/$INV29_MAP")
echo "  [5] anon GET the public map (toggle ON) -> $rc (expect 200)"
[ "$rc" = "200" ] || { echo "      FAIL: ON does not actually serve public content ($rc)"; fail=1; }

# ---- [6][7] OFF stops serving (threat 3) ------------------------------------------------------
PS_LAST=f
BODY="$(curl -sS -X PUT -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' \
        -d '{"enabled":false}' "$URL")"
EN="$(printf '%s' "$BODY" | jget 'd["enabled"]')"
echo "  [6] admin PUT enabled=false -> enabled=${EN:-?} (expect False)"
[ "$EN" = "False" ] || { echo "      FAIL: toggle did not turn off ($(printf '%.200s' "$BODY"))"; fail=1; }

rc=$(curl -sS -o /dev/null -w '%{http_code}' "$API/web-maps/$INV29_MAP")
echo "  [7] anon GET the SAME map (toggle OFF) -> $rc (expect 404)"
case "$rc" in
  404) : ;;
  2*) echo "      FAIL: AN ALREADY-PUBLIC ITEM IS STILL SERVED AFTER THE ADMIN TURNED SHARING OFF ($rc)"; fail=1 ;;
  *)  echo "      FAIL: expected 404, got $rc"; fail=1 ;;
esac
fi   # end of the legs that need public sharing turned on

# ---- [8] the anon bootstrap agrees ------------------------------------------------------------
# [8], [9] and [10] check the OFF state: after [6] on a full run, or the server's own off state
# when the legs above were held back.
PC="$(curl -sS "$API/public/config" | jget 'd["publicAnonAccessEnabled"]')"
echo "  [8] anon /public/config publicAnonAccessEnabled -> ${PC:-?} (expect False)"
[ "$PC" = "False" ] || { echo "      FAIL: the anon bootstrap still advertises a public face"; fail=1; }

# ---- [9] the Open Data half -------------------------------------------------------------------
DS="$(curl -sS "$API/open-data/dcat" | jget 'len(d.get("dataset") or [])')"
echo "  [9] anon /open-data/dcat dataset count -> ${DS:-?} (expect 0)"
[ "$DS" = "0" ] || { echo "      FAIL: the DCAT feed still publishes datasets with sharing OFF"; fail=1; }

# ---- [10] the WRITE gate ----------------------------------------------------------------------
rc=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer $ADM" \
     -H 'Content-Type: application/json' -d '{"organizationOnly":false,"groups":[],"publicAccess":true}' \
     "$API/web-maps/$INV29_MAP/shares")
echo "  [10] admin re-share public while OFF -> $rc (expect 403)"
case "$rc" in
  403) : ;;
  2*) echo "      FAIL: content can be made public while the master toggle is OFF ($rc)"; fail=1 ;;
  *)  echo "      FAIL: expected 403, got $rc"; fail=1 ;;
esac

# ---- [11] the UPGRADE row (threat 4) ----------------------------------------------------------
# Column NULL means "not decided here — use the deployment value". Prove the resolution by REQUEST.
if [ "$PS_MODE" = "hold" ]; then
  skip_leg "[11] the stored switch set to 'not set'"
else
ENV_VAL="$(tv_env PUBLIC_ANON_ACCESS_ENABLED)"
case "$ENV_VAL" in
  [Tt]rue|1|[Yy]es|[Oo]n) ENV_ON=1 ;;
  *) ENV_ON=0 ;;
esac
ps_set null
PC="$(curl -sS "$API/public/config" | jget 'd["publicAnonAccessEnabled"]')"
rc=$(curl -sS -o /dev/null -w '%{http_code}' "$API/web-maps/$INV29_MAP")
if [ "$ENV_ON" -eq 1 ]; then
  echo "  [11] column NULL + PUBLIC_ANON_ACCESS_ENABLED='$ENV_VAL' -> resolved=${PC:-?}, anon map GET=$rc"
  echo "       (the doc's UPGRADE row: an existing public deployment must NOT be un-published by V092)"
  [ "$PC" = "True" ] || { echo "      FAIL: V092 silently un-published a live public deployment"; fail=1; }
  [ "$rc" = "200" ] || { echo "      FAIL: public content stopped serving on upgrade ($rc)"; fail=1; }
else
  echo "  [11] column NULL + PUBLIC_ANON_ACCESS_ENABLED='$ENV_VAL' -> resolved=${PC:-?}, anon map GET=$rc"
  echo "       (the doc's FRESH-INSTALL row: closed by default)"
  [ "$PC" = "False" ] || { echo "      FAIL: a fresh install resolves OPEN"; fail=1; }
  [ "$rc" = "404" ] || { echo "      FAIL: public content served on a closed-by-default install ($rc)"; fail=1; }
fi
fi   # end of [11]

# ---- [12] one resolver, no divergence (threat 6) ----------------------------------------------
# Every gate must consult the resolver. A call site that reads the env setting directly could
# resolve differently from the one next to it — the read gate serving what the write gate refuses.
# --include='*.py': the api bind-mount means the container's __pycache__ lands on the host, and
# the resolver's own docstring (which names the setting) survives into its .pyc — without the
# filter this leg flakes on "Binary file ... matches" the moment the api has imported the module.
STRAY="$(grep -rn --include='*.py' "settings\.public_anon_access_enabled" api/app 2>/dev/null \
         | grep -v "^api/app/public_sharing.py:" | grep -v "^api/app/config.py:")"
if [ -n "$STRAY" ]; then
  echo "  [12] direct reads of settings.public_anon_access_enabled outside the resolver:"
  printf '%s\n' "$STRAY" | sed 's/^/       /'
  echo "      FAIL: a gate bypasses the resolver — the read and write gates can diverge"
  fail=1
else
  echo "  [12] no gate reads settings.public_anon_access_enabled directly (one resolver) -> OK"
fi

if [ "$fail" != "0" ]; then echo "inv29: FAIL"; exit 1; fi
if [ "$skipped" -gt 0 ]; then ps_partial inv29 "$skipped"; fi
echo "inv29: PASS"
