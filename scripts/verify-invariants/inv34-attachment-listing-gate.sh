#!/usr/bin/env bash
# Invariant (story-maps attachment picker) — the layer-wide attachment LISTING reveals nothing past
# the view gate, is authenticated-only, is bounded by the server, and never crosses layers.
#
# The model (decision-story-maps-attachment-picker.md §4.1/§5): GET /layers/{id}/attachments rides
# the SAME _gate_read as every sibling attachment door, but behind get_current_user (F2: an
# authoring affordance — anon is 401 before the registry lookup, even on a PUBLIC layer; never the
# siblings' anon-when-public). Rows carry id/feature_id/filename/content_type/byte_size/created_at
# ONLY — never object_key or created_by. `limit` ≤ 200 and `feature_id` ≤ 50 are pydantic-enforced.
#
# Setup: throwaway publisher creates two PRIVATE layers with attachments on —
#   A: feature f1 (PNG + PDF), feature f2 (PNG)     B: feature g1 (PNG)
# Legs:
#   1. anon                          -> 401 (authenticated-only; never 2xx, never 404-probe)
#   2. forged `alg:none` token       -> 401
#   3. signed-in wrong-user (viewer) -> 403 (view gate)
#   4. owner on A                    -> 200; 3 rows; every feature_id ∈ {f1,f2} (B's g1 NEVER appears)
#   5. owner limit=201               -> 422; limit=1&kind=image -> numberReturned=1, numberMatched=2
#   6. owner kind=video              -> 422; kind=image -> 2 rows, all image/png (the PDF is gone)
#   7. row shape                     -> no object_key / created_by key on any row
#   -- make A PUBLIC (direct public_shared tuple, inv08 pattern; anon master switch ON) --
#   8. anon on PUBLIC A              -> STILL 401 (F2 holds; catches a copy-pasted get_optional_user)
#   9. the SIBLING per-feature door, anon on PUBLIC A -> 200 with rows, and NO row names its uploader
#      (decision-public-access.md F2, rider 2026-11-06: the anon surface never carries editor identity).
#      Control: the signed-in owner's answer to the same URL DOES carry created_by_name, so the leg
#      cannot pass on a door that simply stopped returning the key to everyone.
#
# Deny rule: any 2xx from anon/forged/wrong-user = leaked allow = FAIL. A row from B under A = FAIL.
#
# THIS SUITE RUNS ON REAL SERVERS. Legs 8 and 9 need public sharing ON, and while it is on every
# item marked public is served. So the leg turns it on only where that publishes nothing: where it
# is off and an administrator turned it off, or items are still marked public, legs 8 and 9 are
# skipped BY NAME and the run reads PARTIAL. Where it is already on, the switch is not written.
# Needs the running stack + .env (throwaways via _principals.sh). bash 3.2-safe; -sS curl.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv34: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
FORGED='eyJhbGciOiJub25lIn0.eyJzdWIiOiJoYWNrZXIifQ.'
fail=0
TMP="$(mktemp -d)"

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
tv_mint publisher || { echo "inv34: FAIL — no owner token"; exit 1; }
OWNER="$TV_PUBLISHER_TOKEN"
tv_mint viewer || { echo "inv34: FAIL — no viewer token"; exit 1; }
WRONG="$TV_VIEWER_TOKEN"
JSON='Content-Type: application/json'

jget() { python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }

mk_layer() { # <name> -> layer_id on stdout
  curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" \
    -d "{\"display_name\":\"$1\",\"geom_type\":\"point\",\"working_srid\":4326,\"native_storage\":false}" \
    "$API/layers" | jget 'd.get("layer_id","")'
}
mk_feature() { # <layer_id> <lon> <lat> -> feature id on stdout
  curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "{\"lon\":$2,\"lat\":$3}" \
    "$API/layers/$1/features" | jget 'd.get("id","")'
}
upload() { # <layer_id> <feature_id> <file> <content-type> -> http code on stdout
  curl -sS -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $OWNER" \
    -F "file=@$3;type=$4" "$API/layers/$1/features/$2/attachments"
}

# Fixtures: a valid 1x1 PNG (~68 B) and a minimal PDF (magic `%PDF`) — python3 keeps the binary writes portable.
python3 -c "import base64,sys; sys.stdout.buffer.write(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='))" > "$TMP/ok.png"
printf '%%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%%%EOF\n' > "$TMP/doc.pdf"

LA="$(mk_layer 'inv34 listing gate A')"; LB="$(mk_layer 'inv34 listing gate B')"
case "$LA:$LB" in tal_*:tal_*) : ;; *) echo "inv34: FAIL — layer create failed (A='$LA' B='$LB')"; exit 1 ;; esac
for L in "$LA" "$LB"; do
  curl -sS -o /dev/null -X PUT -H "Authorization: Bearer $OWNER" -H "$JSON" \
    -d '{"attachmentsEnabled":true}' "$API/layers/$L/attachments-enabled"
done
F1="$(mk_feature "$LA" -82.40 27.30)"; F2="$(mk_feature "$LA" -82.41 27.31)"; G1="$(mk_feature "$LB" -82.50 27.40)"
[ -n "$F1" ] && [ -n "$F2" ] && [ -n "$G1" ] || { echo "inv34: FAIL — feature create failed"; exit 1; }
u1="$(upload "$LA" "$F1" "$TMP/ok.png" image/png)"
u2="$(upload "$LA" "$F1" "$TMP/doc.pdf" application/pdf)"
u3="$(upload "$LA" "$F2" "$TMP/ok.png" image/png)"
u4="$(upload "$LB" "$G1" "$TMP/ok.png" image/png)"
[ "$u1$u2$u3$u4" = "201201201201" ] || { echo "inv34: FAIL — fixture uploads ($u1 $u2 $u3 $u4)"; exit 1; }
echo "inv34: private layers A=$LA (f1: png+pdf, f2: png) B=$LB (g1: png), owned by $TV_PUBLISHER_USER"
S="$API/layers/${LA}/attachments"

want() { # <label> <expect> <code>
  echo "  [$1] -> $3 (expect $2)"
  [ "$3" = "$2" ] || { echo "      FAIL"; fail=1; }
}
assert() { # <label> <python-expr over d (the owner GET body)> <url>
  body="$(curl -sS -H "Authorization: Bearer $OWNER" "$3")"
  if printf '%s' "$body" | python3 -c "import sys,json;d=json.load(sys.stdin);sys.exit(0 if ($2) else 1)" 2>/dev/null; then
    echo "  [$1] -> ok"
  else
    echo "  [$1] -> FAIL"; echo "      body: $(printf '%s' "$body" | cut -c1-300)"; fail=1
  fi
}

want "1 anon on private           " 401 \
  "$(curl -sS -o /dev/null -w '%{http_code}' "$S")"
want "2 forged alg:none           " 401 \
  "$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $FORGED" "$S")"
want "3 wrong-user (viewer)       " 403 \
  "$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $WRONG" "$S")"
want "4 owner on A (control)      " 200 \
  "$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $OWNER" "$S")"
assert "4 A lists 3 rows, all f1/f2  " \
  "d['numberMatched']==3 and len(d['attachments'])==3 and {r['feature_id'] for r in d['attachments']}=={'$F1','$F2'}" "$S"
assert "4 B's row never under A      " \
  "all(r['feature_id']!='$G1' for r in d['attachments'])" "$S"
want "5 owner limit=201           " 422 \
  "$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $OWNER" "$S?limit=201")"
assert "5 limit=1 kind=image bound   " \
  "d['numberReturned']==1 and len(d['attachments'])==1 and d['numberMatched']==2" "$S?limit=1&kind=image"
want "6 owner kind=video          " 422 \
  "$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $OWNER" "$S?kind=video")"
assert "6 kind=image drops the PDF   " \
  "len(d['attachments'])==2 and all(r['content_type']=='image/png' for r in d['attachments'])" "$S?kind=image"
assert "6 feature_id filter (f2 only)" \
  "len(d['attachments'])==1 and d['attachments'][0]['feature_id']=='$F2'" "$S?feature_id=$F2"
assert "7 rows carry no storage/actor" \
  "all('object_key' not in r and 'created_by' not in r and 'created_by_name' not in r for r in d['attachments'])" "$S"

# ---- anon master switch (decision-public-sharing-reachable.md) — inv31 pattern ----------------
# Leg 8 must be an HONEST public-layer probe: switch ON + a direct public_shared tuple is exactly the
# state in which the SIBLING doors answer anon 200. This door must still answer 401.
# The switch is turned on only where that publishes nothing (ps_decide, above), and is put back
# EXACTLY as found by leg_cleanup. If it cannot be read, the leg FAILs without changing it.
STORE=$(tv_env OPENFGA_STORE_ID); MODEL=$(tv_env OPENFGA_MODEL_ID)
fga_write() { # <writes|deletes>
  docker compose run --rm -T openfga-cli -c "curl -sS -X POST http://openfga:8080/stores/${STORE}/write -H 'content-type: application/json' -d '{\"authorization_model_id\":\"${MODEL}\",\"$1\":{\"tuple_keys\":[{\"user\":\"user:*\",\"relation\":\"public_shared\",\"object\":\"layer:${LA}\"}]}}'" >/dev/null 2>&1
}
leg_cleanup(){
  ps_restore   # undoes only this run's own change to the switch
  fga_write deletes
  curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$LA"
  curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$LB"
  rm -rf "$TMP"
}
if ! ps_decide; then
  echo "inv34: FAIL — could not tell whether turning public sharing on here would publish anything; not changing it"
  exit 1
fi
skipped=0
if [ "$PS_MODE" = "hold" ]; then
  echo "  anon master switch: $(ps_words "$PS_ORIG"); NOT turning it on: $PS_WHY"
  for leg in "[8 anon LISTING on PUBLIC A, with its sibling control]" "[9 anon per-feature on PUBLIC A names no uploader]"; do
    echo "  SKIP-LEG $leg — it needs public sharing turned on; $PS_WHY"
    skipped=$((skipped + 1))
  done
else
if [ "$PS_MODE" = "turn" ]; then
  ps_set t
  echo "  anon master switch: was $(ps_words "$PS_ORIG"), nothing is marked public -> ON (put back by leg_cleanup)"
else
  echo "  anon master switch: already on here; not written"
fi
fga_write writes
echo "  A is public_shared (removed by leg_cleanup)"

want "8 sibling: anon per-feature on PUBLIC A (positive control)" 200 \
  "$(curl -sS -o /dev/null -w '%{http_code}' "$API/layers/$LA/features/$F1/attachments")"
want "8 anon LISTING on PUBLIC A  " 401 \
  "$(curl -sS -o /dev/null -w '%{http_code}' "$S")"

# Leg 9 — the per-feature door answers anon on a public layer by design; what it must not do is say
# WHO uploaded each file. The owner control comes first: a fixture whose rows never had a name would
# make the anon assertion pass on anything.
PF="$API/layers/$LA/features/$F1/attachments"
assert "9 control: owner's rows name the uploader" \
  "len(d['attachments'])==2 and all(r.get('created_by_name') for r in d['attachments'])" "$PF"
curl -sS -o "$TMP/anon_pf.json" "$PF"
# One python read of the saved body prints a verdict line: "ok", or "bad <what was wrong>". No nested
# quoting inside a command substitution (the bash 3.2 trap).
anon_verdict="$(python3 - "$TMP/anon_pf.json" <<'PY'
import json, sys
try:
    rows = json.load(open(sys.argv[1]))["attachments"]
except Exception as exc:  # not JSON, or not the list shape: the leg cannot vouch for anything
    print("bad unreadable body (%s)" % exc.__class__.__name__); sys.exit(0)
leaked = sorted({k for r in rows for k in ("created_by_name", "created_by", "object_key") if k in r})
if len(rows) != 2:
    print("bad expected 2 rows, got %d" % len(rows))
elif leaked:
    print("bad rows carry %s" % ", ".join(leaked))
else:
    print("ok")
PY
)"
if [ "$anon_verdict" = "ok" ]; then
  echo "  [9 anon per-feature on PUBLIC A names no uploader] -> ok"
else
  echo "  [9 anon per-feature on PUBLIC A names no uploader] -> FAIL"; echo "      $anon_verdict"; fail=1
fi
fi   # end of the legs that need public sharing on

if [ "$fail" != 0 ]; then echo "inv34: FAIL"; exit 1; fi
if [ "$skipped" -gt 0 ]; then ps_partial inv34 "$skipped"; fi
echo "inv34: PASS"
