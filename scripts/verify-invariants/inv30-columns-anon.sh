#!/usr/bin/env bash
# Invariant — /layers/{id}/columns is OPTIONAL-auth, and its capability flag cannot be spoofed
# (decision-columns-anon.md).
#
# The route is one of the anon read surfaces (Talus 23): a public layer's schema is readable
# without a credential, and the anon response scrubs editor identity. `c70d53a` broke that by
# reaching for `_validated_claims` (which 401s a missing bearer) to feed `edit_allowed()` a claims
# dict — turning an optional-auth route authenticated-only as a side effect of adding a UI flag.
# Anonymous public maps/embeds carrying a VIEW layer silently lost their popup attributes, and every
# PAT (HTTP Basic, not Bearer) was rejected on a documented PAT surface.
#
# Restoring anon access widens a boundary, so this leg proves the boundary by REQUEST:
#
#   [1]  anon        private layer  -> 404  (existence-hiding — not 401, not 403)
#   [2]  wrong-user  private layer  -> 403
#   [3]  forged alg:none Bearer     -> 401  (THE one: a presented credential must never downgrade
#                                            to anonymous just because it is invalid)
#   [4]  shaped-but-unminted PAT    -> 401  (same posture for the Basic path)
#   -- layer flips public --
#   [5]  anon        public layer   -> 200  (the restoration itself)
#   [6]  anon response canEdit      -> false
#   [7]  anon response omits created_by/updated_by (the scrub branch is REACHABLE, not just present)
#   [8]  anon /columns and anon /features agree on reachability, private AND public — the two share
#        _authorize_read, and this asserts they cannot drift apart
#   [9]  owner Bearer canEdit       -> true (positive control: the flag still works with claims)
#   [10] owner's READ_ONLY PAT      -> 200 but canEdit FALSE. _has_edit_role(None) returns TRUE (a
#        stub-mode convenience), and a PAT carries no Bearer — so without the `claims is not None`
#        guard a read-only credential reports "you may edit". Fail-safe direction is false.
#
# Setup mirrors inv12: owner creates a private layer, probes run, layer flips public, owner deletes.
#
# THIS SUITE RUNS ON REAL SERVERS. [5]-[8b] need public sharing ON, and while it is on every item
# marked public is served. So the leg turns it on only where that publishes nothing: where it is off
# and an administrator turned it off, or items are still marked public, [5], [6], [7] and [8b] are
# skipped BY NAME and the run reads PARTIAL. Where it is already on, the switch is not written.
# Needs the running stack + ./.env (throwaways self-provisioned via _principals.sh).
# bash 3.2-safe; jq-free; -sS curl.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv30: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
[ -n "${OPENFGA_STORE_ID:-}" ] || OPENFGA_STORE_ID=$(grep '^OPENFGA_STORE_ID=' .env | cut -d= -f2)
[ -n "${OPENFGA_MODEL_ID:-}" ] || OPENFGA_MODEL_ID=$(grep '^OPENFGA_MODEL_ID=' .env | cut -d= -f2)
OPENFGA="http://openfga:8080"
fga() { docker compose run --rm -T openfga-cli -c "$1" 2>/dev/null; }
FORGED='eyJhbGciOiJub25lIn0.eyJzdWIiOiJoYWNrZXIifQ.'   # alg:none, unsigned
FAKE_PAT='tpat_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'  # correctly shaped, never minted
jget(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
fail=0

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
# Declared before the first throwaway account, so every early exit and an interrupt run it: the
# switch goes back (ps_restore undoes only this run's own change) and the test layer is removed,
# which also removes its public mark.
OWNER=""; LID=""
leg_cleanup(){
  ps_restore
  if [ -n "$LID" ] && [ -n "$OWNER" ]; then
    curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/${LID}"
  fi
}
tv_mint publisher || { echo "inv30: FAIL — no owner token"; exit 1; }
OWNER="$TV_PUBLISHER_TOKEN"
LID=$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H 'Content-Type: application/json' \
  -d '{"display_name":"inv30 columns anon","geom_type":"point","working_srid":4326,"native_storage":false}' \
  "$API/layers" | jget "d.get('layer_id','')")
[ -n "$LID" ] || { echo "inv30: FAIL — layer create failed"; exit 1; }
curl -sS -o /dev/null -X POST -H "Authorization: Bearer $OWNER" -H 'Content-Type: application/json' \
  -d '{"lon":-82.5,"lat":27.3,"notes":"inv30"}' "$API/layers/${LID}/features"
COLS="$API/layers/${LID}/columns"
FEAT="$API/layers/${LID}/features?limit=1"
echo "  layer $LID (private, owned by $TV_PUBLISHER_USER)"

# ---- [1][2][3][4] while PRIVATE ---------------------------------------------------------------
rc=$(curl -sS -o /dev/null -w '%{http_code}' "$COLS")
echo "  [1] anon private /columns            -> $rc (expect 404)"
case "$rc" in
  404) : ;;
  2*) echo "      FAIL: anon read a PRIVATE layer's schema (leaked allow)"; fail=1 ;;
  403) echo "      FAIL: 403 tells an anon caller the layer EXISTS — must be 404"; fail=1 ;;
  401) echo "      FAIL: 401 means the route is authenticated-only again; the anon contract"
       echo "            (shared with /features via _authorize_read) is 404 here"; fail=1 ;;
  *)  echo "      FAIL: expected 404, got $rc"; fail=1 ;;
esac

tv_mint editor || { echo "inv30: FAIL — no stranger token"; exit 1; }
rc=$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TV_EDITOR_TOKEN" "$COLS")
echo "  [2] wrong-user private /columns      -> $rc (expect 403)"
case "$rc" in
  403) : ;;
  2*) echo "      FAIL: a non-shared user read a private layer's schema"; fail=1 ;;
  *)  echo "      FAIL: expected 403, got $rc"; fail=1 ;;
esac

rc=$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $FORGED" "$COLS")
echo "  [3] forged alg:none Bearer           -> $rc (expect 401)"
case "$rc" in
  401) : ;;
  2*) echo "      FAIL: A FORGED TOKEN WAS TREATED AS ANONYMOUS AND SERVED ($rc)"; fail=1 ;;
  404) echo "      FAIL: forged token silently downgraded to anonymous (404 = anon path)"; fail=1 ;;
  *)  echo "      FAIL: expected 401, got $rc"; fail=1 ;;
esac

rc=$(curl -sS -o /dev/null -w '%{http_code}' -u "talus:$FAKE_PAT" "$COLS")
echo "  [4] shaped-but-unminted PAT (Basic)  -> $rc (expect 401)"
case "$rc" in
  401) : ;;
  *)  echo "      FAIL: expected 401 for an unminted PAT, got $rc"; fail=1 ;;
esac

# reachability BEFORE the flip — both routes must agree (private). BOTH fetched fresh and
# anonymously here: reusing $rc from the PAT leg above printed 401 for a call never made.
rc_c=$(curl -sS -o /dev/null -w '%{http_code}' "$COLS")
rc_f=$(curl -sS -o /dev/null -w '%{http_code}' "$FEAT")
echo "  [8a] anon private: /columns=$rc_c  /features=$rc_f (must match)"
if [ "$rc_c" != "$rc_f" ]; then
  echo "      FAIL: /columns ($rc_c) and /features ($rc_f) disagree on a private layer"; fail=1
fi

# ---- flip PUBLIC -------------------------------------------------------------------------------
# ---- anon master switch (decision-public-sharing-reachable.md) ----------------------------
# The public legs below need it ON, and a CLEAN install ships it OFF (PUBLIC_ANON_ACCESS_ENABLED=
# false, switch not set) — found 2026-09-10 when this leg first ran on a clean box and read
# the correct OFF behaviour as a FAIL. So where turning it on publishes nothing (ps_decide, above),
# turn the stored switch ON for the public legs and put it back EXACTLY as found in leg_cleanup;
# the api reads it live per request. Where it would publish something, skip those legs by name.
# If the switch cannot be read, the leg FAILs without changing it.
if ! ps_decide; then
  echo "inv30: FAIL — could not tell whether turning public sharing on here would publish anything; not changing it"
  exit 1
fi
skipped=0
if [ "$PS_MODE" = "hold" ]; then
  echo "  anon master switch: $(ps_words "$PS_ORIG"); NOT turning it on: $PS_WHY"
  for leg in "[5] anon public /columns" "[6] anon canEdit" "[7] anon sees created_by/updated_by" "[8b] anon public: /columns and /features agree"; do
    echo "  SKIP-LEG $leg — it needs public sharing turned on; $PS_WHY"
    skipped=$((skipped + 1))
  done
else
if [ "$PS_MODE" = "turn" ]; then
  ps_set t
  echo "  anon master switch: was $(ps_words "$PS_ORIG"), nothing is marked public -> ON for this leg (put back by leg_cleanup)"
else
  echo "  anon master switch: already on here; not written"
fi

fga "curl -sS -X POST ${OPENFGA}/stores/${OPENFGA_STORE_ID}/write -H 'content-type: application/json' -d '{\"authorization_model_id\":\"${OPENFGA_MODEL_ID}\",\"writes\":{\"tuple_keys\":[{\"user\":\"user:*\",\"relation\":\"public_shared\",\"object\":\"layer:${LID}\"}]}}'" >/dev/null 2>&1
sleep 1

# ---- [5][6][7][8b] anonymous on a PUBLIC layer -------------------------------------------------
rc_c=$(curl -sS -o /dev/null -w '%{http_code}' "$COLS")
echo "  [5] anon public /columns             -> $rc_c (expect 200 — the restoration)"
case "$rc_c" in
  200) : ;;
  401) echo "      FAIL: still authenticated-only — the regression is back"; fail=1 ;;
  *)   echo "      FAIL: expected 200, got $rc_c"; fail=1 ;;
esac

BODY=$(curl -sS "$COLS")
ce=$(printf '%s' "$BODY" | jget "d.get('canEdit')")
echo "  [6] anon canEdit                     -> ${ce:-<none>} (expect False)"
[ "$ce" = "False" ] || { echo "      FAIL: anon reported canEdit=$ce"; fail=1; }

scrub=$(printf '%s' "$BODY" | jget "('created_by' in [c['name'] for c in d['columns']]) or ('updated_by' in [c['name'] for c in d['columns']])")
echo "  [7] anon sees created_by/updated_by  -> ${scrub:-?} (expect False)"
[ "$scrub" = "False" ] || { echo "      FAIL: anon schema exposes editor identity"; fail=1; }

rc_f=$(curl -sS -o /dev/null -w '%{http_code}' "$FEAT")
echo "  [8b] anon public: /columns=$rc_c  /features=$rc_f (must match)"
[ "$rc_c" = "$rc_f" ] || { echo "      FAIL: /columns and /features disagree on a public layer"; fail=1; }
fi   # end of the legs that need public sharing on

# ---- [9] positive control: claims present -> the flag still works -------------------------------
ce=$(curl -sS -H "Authorization: Bearer $OWNER" "$COLS" | jget "d.get('canEdit')")
echo "  [9] owner Bearer canEdit             -> ${ce:-<none>} (expect True)"
[ "$ce" = "True" ] || { echo "      FAIL: owner lost canEdit — the guard is too aggressive"; fail=1; }

# ---- [10] trap A: a READ_ONLY PAT must not claim edit -------------------------------------------
PAT=$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H 'Content-Type: application/json' \
  -d '{"label":"inv30 read-only","scope":"read_only"}' "$API/me/tokens" | jget "d.get('token','')")
if [ -z "$PAT" ]; then
  echo "  [10] SKIP — could not mint a PAT"
else
  rc=$(curl -sS -o /dev/null -w '%{http_code}' -u "talus:$PAT" "$COLS")
  ce=$(curl -sS -u "talus:$PAT" "$COLS" | jget "d.get('canEdit')")
  echo "  [10] read_only PAT -> $rc, canEdit=${ce:-<none>} (expect 200 / False)"
  [ "$rc" = "200" ] || { echo "      FAIL: a valid PAT was rejected on a documented PAT surface"; fail=1; }
  if [ "$ce" != "False" ]; then
    echo "      FAIL: a READ_ONLY credential reported canEdit=$ce (_has_edit_role(None)=True trap)"; fail=1
  fi
  TID=$(curl -sS -H "Authorization: Bearer $OWNER" "$API/me/tokens" \
    | jget "([t['id'] for t in (d if isinstance(d,list) else d.get('tokens',[])) if t.get('label')=='inv30 read-only'] or [''])[0]")
  [ -n "$TID" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/me/tokens/$TID"
fi

# cleanup (owner deletes -> also scrubs the public_shared tuple)
curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/${LID}"
LID=""

if [ "$fail" -ne 0 ]; then echo "inv30: FAIL"; exit "$fail"; fi
if [ "$skipped" -gt 0 ]; then ps_partial inv30 "$skipped"; fi
echo "inv30: PASS"
exit 0
