#!/usr/bin/env bash
# Invariant — scheduled web sources.
#
# A web source is a layer the server keeps up to date by fetching a public web address. A publisher
# may set one, and sees and uses only their own. Only an administrator decides whether the server
# fetches web addresses at all and which hosts inside the organization's network it may fetch. An
# address inside the network is fetched only when an administrator has approved that host and port,
# and some addresses are never fetched whatever is approved.
#
# The administrator's doors (the switch, the approved inside hosts):
#
#   [1] no credential at all, on each of the five doors                              -> 401
#   [2] a signed-in viewer, and a signed-in publisher, on each of the five doors     -> 403
#       (a publisher may set a source, but may not approve a host or flip the switch),
#       and neither changed anything
#   [3] an administrator reads the switch                                            -> 200
#   [4] approvals that can never be given, even by an administrator                  -> 422, nothing stored:
#       this deployment's own services by name, loopback, the link-local metadata address,
#       a port below 1024 that is not 443, port 80 without "plain http" ticked, an address
#       typed with https:// or a path
#   [5] a refused approval names the field and the reason and does not repeat what was sent
#       (a pasted certificate must never come back in an answer)
#   [6] an administrator approves a made-up inside host and port                     -> 201, listed;
#       the same host and port again -> 409; the same host on another port is its own approval
#   [7] an administrator removes both                                                -> 204, gone from
#       the list; removing again -> 404
#   [8] the switch: off, read back off, then back as it was; while it is off a publisher can
#       neither check an address nor make a source (409). The switch is turned only on a server
#       with no web source, so a server in use never has its refreshes paused by this script.
#
# The publisher's doors (check an address, make a source, read it, schedule it, refresh it, follow
# and stop a refresh, detach it) and the administrator's list of every source:
#
#   [9]  addresses that can never be a source, asked for at the check door and at the create door
#        -> 422 with the reason, nothing made: loopback, the link-local metadata address, this
#        deployment's own services by name, a user name and password in the address, a key in the
#        address, a query against a layer in place of the layer
#   [10] an address inside the network that no administrator approved -> 422, and the inside server
#        received no connection; an administrator approves that host and port and the same address
#        is read (the control: the fixture answers, so "no connection" above means something); with
#        the approval in place, a key in the address, a query address and another port on the same
#        host are still refused, and the inside server still received no connection for them
#   [11] a publisher makes a source from the approved address; its first refresh copies the features
#        (the control for everything below)
#   [12] no credential on each of the ten doors -> 401; a signed-in viewer -> 403; nothing was made
#        and the source is as it was
#   [13] another publisher: their own list does not show the source; reading it, scheduling it,
#        refreshing it, reading or stopping its refresh and detaching it -> 404; the administrator's
#        list -> 403; the source is as it was
#   [14] an administrator who is not the owner: reading it, scheduling it, refreshing it, reading or
#        stopping its refresh -> 404 (a refresh writes as its owner, so only the owner starts one);
#        the administrator's list shows it with its owner; the source is as it was
#   [15] the owner: a schedule under 60 minutes -> 422, on the schedule door and when making a
#        source; 60 minutes -> 200; a second refresh at once -> 429; turning editing on for the
#        layer -> 409
#   [16] the administrator detaches it -> 204; it is gone for its owner; the layer stays
#   [17] the administrator removes the approval -> the same address is refused again, and the inside
#        server received no connection
#
# The fixture for [10] to [17] is a throwaway container on the stack's own network, started from the
# image the api is running from (nothing is downloaded, no port is published). It serves one small
# GeoJSON document and writes a line for every connection it receives, whatever is sent on it, which
# is how "received no connection" is read. Where a refused address is not the fixture's ([9]), the
# proof is the answer itself: each reason this script expects there is one the server gives before it
# looks the host up or opens a connection.
#
# What it changes, all put back: two approvals for a host name that cannot exist (`*.invalid`),
# removed in [7]; the switch in [8]; one approval for the fixture container, one source and its
# layer, removed in [16] and [17]; the fixture container. leg_cleanup removes them too if a leg
# fails part-way, and says RESIDUE if it cannot. Throwaway accounts come from _principals.sh and are
# removed at the end. Sources and approvals are counted by the names this run gave them, so what
# other people do on the server meanwhile is not mistaken for this script's doing.
#
# Legs that cannot run on this server are named in the output and the script reads PARTIAL: where
# the deployment does not offer web sources or inside hosts, where the feature is switched off,
# where the server already holds web sources (the switch in [8]) or as many sources or approvals as
# it allows, where its refresh worker is busy with other sources, or where the fixture cannot be
# started.
#
# Needs the running stack + .env. bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv64: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
SETTINGS="$API/admin/web-sources/settings"
HOSTS="$API/admin/web-source-hosts"
SRCS="$API/web-sources"
RUNS="$API/web-source-runs"
ALL="$API/admin/web-sources"
jget(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
fail=0
skipped=0
ORIG=""        # the switch as found: true|false
ADM=""
PUBA=""
MADE=""        # ids of the approvals this script made, space-separated
MADE_LID=""    # the layer this script made
FIX=""         # the fixture container's name, from the moment it may exist
LAYER=""       # every layer this script makes has a name that starts with this
NAME="-"       # the made-up host of [6]
FIX_NAME="-"

residue(){ echo "  RESIDUE: $1" >&2; TV_RESIDUE=1; }
fresh_admin(){ # the administrator's first sign-in may have run out by the time the clean-up runs
  [ -n "${TV_ADMIN_USER:-}" ] || return 1
  t="$(printf '%s' "$TV_SECRET" | curl -sS -X POST "$TV_KC/realms/$TV_REALM/protocol/openid-connect/token" -d grant_type=password \
    -d client_id="$TV_CLIENT" --data-urlencode client_secret@- -d username="$TV_ADMIN_USER" --data-urlencode password@<(printf '%s' "$TV_ADMIN_PW") | tv_acc)"
  [ -n "$t" ] && ADM="$t"
}

# per the _principals.sh trap contract: declare leg_cleanup, never an own EXIT trap.
leg_cleanup(){
  if [ -n "$FIX" ]; then docker rm -f "$FIX" >/dev/null 2>&1; fi
  [ -n "$ADM" ] || return 0
  fresh_admin || true
  if [ -n "$LAYER" ]; then
    # Any source whose layer carries this run's name is detached.
    LIST="$(curl -sS -H "Authorization: Bearer $ADM" "$ALL")"
    case "$LIST" in
      "["*) : ;;
      *) residue "the web sources could not be listed; look in Admin for a source on a layer named $LAYER" ;;
    esac
    IDS="$(printf '%s' "$LIST" | LAYER="$LAYER" jget '" ".join(s["id"] for s in d if str(s.get("targetLayerName", "")).startswith(__import__("os").environ["LAYER"]))')"
    for sid in $IDS; do
      rc=$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE -H "Authorization: Bearer $ADM" "$SRCS/$sid")
      case "$rc" in
        204|404) echo "  RESTORED: detached a source a failed leg left behind" ;;
        *) residue "a web source this run made could not be detached ($rc): $sid" ;;
      esac
    done
    # Any layer that carries this run's name is deleted, with or without a source. Read from the
    # database, because a layer whose source was never attached is on no list of sources.
    LIDS="$(docker compose exec -T postgres psql -U "${TV_PGUSER:-talus}" -d "${TV_PGDB:-talusgis}" -tAq \
      -c "SELECT layer_id FROM platform.layers WHERE display_name LIKE '$LAYER%'" < /dev/null 2>/dev/null | tr -d '\r')"
    for lid in $LIDS $MADE_LID; do
      rc=$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE -H "Authorization: Bearer $ADM" "$API/layers/$lid")
      case "$rc" in 2*|404) : ;; *) rc=$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE -H "Authorization: Bearer ${PUBA:-$ADM}" "$API/layers/$lid") ;; esac
      case "$rc" in
        2*) echo "  RESTORED: deleted a layer a failed leg left behind" ;;
        404) : ;;
        *) residue "a layer this run made could not be deleted ($rc): $lid" ;;
      esac
    done
  fi
  for id in $MADE; do
    rc=$(curl -sS -o /dev/null -w '%{http_code}' -X DELETE -H "Authorization: Bearer $ADM" "$HOSTS/$id")
    case "$rc" in
      204) echo "  RESTORED: removed an approval a failed leg left behind ($id)" ;;
      404) : ;;
      *) residue "an approval this run made could not be removed ($rc): $id" ;;
    esac
  done
  if [ -n "$ORIG" ]; then
    now="$(curl -sS -H "Authorization: Bearer $ADM" "$SETTINGS" | jget 'str(d["enabled"]).lower()')"
    if [ -z "$now" ]; then
      residue "the web sources switch could not be read; it was $ORIG when this run began (Admin, Data sources)"
    elif [ "$now" != "$ORIG" ]; then
      rc=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer $ADM" \
        -H 'Content-Type: application/json' -d "{\"enabled\": $ORIG}" "$SETTINGS")
      case "$rc" in
        200) echo "  RESTORED: the switch was left changed by a failed leg; put back to $ORIG" ;;
        *) residue "the web sources switch is $now and could not be put back to $ORIG ($rc)" ;;
      esac
    fi
  fi
}

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh

code(){ # <method> <url> <token|-> [body]
  if [ "$3" = "-" ]; then
    curl -sS -o /dev/null -w '%{http_code}' -X "$1" -H 'Content-Type: application/json' ${4:+-d "$4"} "$2"
  else
    curl -sS -o /dev/null -w '%{http_code}' -X "$1" -H "Authorization: Bearer $3" \
      -H 'Content-Type: application/json' ${4:+-d "$4"} "$2"
  fi
}
# The HTTP status and the refusal's stable reason, as "<status> <reason>" ("-" when there is none).
REASON_PY='import json, sys
raw = sys.stdin.read()
body, _, status = raw.rpartition("\n")
reason = "-"
try:
    detail = json.loads(body).get("detail")
    if isinstance(detail, dict) and detail.get("reason"):
        reason = str(detail["reason"])
except Exception:
    pass
print(status, reason)'
ask(){ # <method> <url> <token> [body]
  curl -sS -w '\n%{http_code}' -X "$1" -H "Authorization: Bearer $3" -H 'Content-Type: application/json' \
    ${4:+-d "$4"} "$2" | python3 -c "$REASON_PY"
}
expect(){ # <label> <got> <want>
  echo "  $1 -> $2 (expect $3)"
  if [ "$2" != "$3" ]; then
    case "$2" in 2*) echo "      FAIL: allowed ($2)";; *) echo "      FAIL: expected $3, got $2";; esac
    fail=1
  fi
}
skip(){ # <legs> <why>
  echo "  $1 NOT RUN: $2"
  skipped=$((skipped+1))
}
in_time(){ # the throwaway sign-ins last about five minutes, and nothing renews them
  [ $((SECONDS - T0)) -le 240 ] && return 0
  echo "inv64: FAIL — this run has taken longer than its sign-ins last, so the legs that remain would be refused for the wrong reason; run it again"
  exit 1
}
switch_now(){ curl -sS -H "Authorization: Bearer $ADM" "$SETTINGS" | jget 'str(d["enabled"]).lower()'; }
# Approvals and sources this run made, told by the names it gave them.
my_approvals(){
  curl -sS -H "Authorization: Bearer $ADM" "$HOSTS" | NAME="$NAME" FIX_NAME="$FIX_NAME" \
    jget 'len([h for h in d if h["host"] in (__import__("os").environ["NAME"], __import__("os").environ["FIX_NAME"], "gis.cityhall.invalid", "localhost", "postgres", "keycloak", "127.0.0.1", "169.254.169.254", "::1")])'
}
my_sources(){
  curl -sS -H "Authorization: Bearer $ADM" "$ALL" | LAYER="$LAYER" \
    jget 'len([s for s in d if str(s.get("targetLayerName", "")).startswith(__import__("os").environ["LAYER"])])'
}
hits(){ # connections the fixture has received so far, or "gone" when it is no longer running
  sleep 0.2
  docker inspect "$FIX" >/dev/null 2>&1 || { echo gone; return 0; }
  docker logs "$FIX" 2>&1 | grep -c '^HIT'
}
# The source as its owner reads it: "<schedule>|<next time>|<its last refresh>|<its owner>".
source_state(){
  curl -sS -H "Authorization: Bearer $PUBA" "$SRCS/$SRC" \
    | jget '"|".join([d["schedule"]["kind"], str(d["nextRunAt"]), str((d["lastRun"] or {}).get("id")), d["ownerId"]])'
}
same_source(){ # <after which legs>
  now="$(source_state)"; n="$(my_sources)"
  echo "      after $1: the source reads $now, sources made by this run $n"
  [ "$now" = "$STATE0" ] && [ "$n" = "1" ] || { echo "      FAIL: expected $STATE0 and 1 source: something was changed or made"; fail=1; }
}

# [control] the server answers, so a refusal below is a refusal and not a dead server.
expect "[control] anonymous GET /public/config" "$(code GET "$API/public/config" -)" 200

tv_mint admin || { echo "inv64: FAIL — no admin token"; exit 1; }
ADM="$TV_ADMIN_TOKEN"
T0=$SECONDS
HEX="$(python3 -c 'import secrets;print(secrets.token_hex(4))')"
NAME="tverify-$HEX.cityhall.invalid"
FIX_NAME="tverify-src-$HEX"
LAYER="tverify-inv64-$HEX"
ORIG="$(switch_now)"
case "$ORIG" in true|false) : ;; *) echo "inv64: FAIL — an administrator could not read the switch"; exit 1 ;; esac
case "$(my_approvals)" in 0) : ;; *) echo "inv64: FAIL — an administrator could not list the approvals"; exit 1 ;; esac
case "$(my_sources)" in 0) : ;; *) echo "inv64: FAIL — an administrator could not list the web sources"; exit 1 ;; esac
AVAIL="$(curl -sS -H "Authorization: Bearer $ADM" "$SETTINGS" | jget 'str(d["available"]).lower()')"
INSIDE="$(curl -sS -H "Authorization: Bearer $ADM" "$SETTINGS" | jget 'str(d["insideHostsAllowed"]).lower()')"
SOURCES0="$(curl -sS -H "Authorization: Bearer $ADM" "$SETTINGS" | jget 'd["sources"]')"
echo "  [3] administrator reads the switch -> $ORIG (offered: $AVAIL, inside hosts: $INSIDE, web sources on this server: ${SOURCES0:-?})"

if [ "$ORIG" = "true" ]; then FLIP=false; else FLIP=true; fi
# Built once, here: JSON with \" inside a command substitution, as a function argument, is mangled by bash 3.2.
FLIP_BODY="{\"enabled\": $FLIP}"
BACK_BODY="{\"enabled\": $ORIG}"
APPROVE_BODY="{\"host\": \"$NAME\", \"port\": 6443, \"note\": \"made by inv64, safe to remove\"}"
APPROVE_BODY_2="{\"host\": \"$NAME\", \"port\": 8443}"
NO_ID="00000000-0000-0000-0000-000000000000"
NOWHERE="https://gis.cityhall.invalid/closures.geojson"
CHECK_NOWHERE="{\"url\": \"$NOWHERE\"}"
CREATE_NOWHERE="{\"name\": \"$LAYER-off\", \"url\": \"$NOWHERE\"}"
MANUAL='{"kind": "manual"}'
HOURLY='{"kind": "interval", "minutes": 60}'

# [1] no credential at all
expect "[1] anon GET the switch" "$(code GET "$SETTINGS" -)" 401
expect "[1] anon PUT the switch" "$(code PUT "$SETTINGS" - "$FLIP_BODY")" 401
expect "[1] anon GET approvals" "$(code GET "$HOSTS" -)" 401
expect "[1] anon POST an approval" "$(code POST "$HOSTS" - "$APPROVE_BODY")" 401
expect "[1] anon DELETE an approval" "$(code DELETE "$HOSTS/$NO_ID" -)" 401

# [2] signed in, without the administrator role
VIEW=""
for shape in viewer publisher; do
  tv_mint "$shape" || { echo "inv64: FAIL — no $shape token"; exit 1; }
  if [ "$shape" = "viewer" ]; then TOK="$TV_VIEWER_TOKEN"; VIEW="$TOK"; else TOK="$TV_PUBLISHER_TOKEN"; PUBA="$TOK"; A_ID="$TV_PUBLISHER_ID"; fi
  expect "[2] $shape GET the switch" "$(code GET "$SETTINGS" "$TOK")" 403
  expect "[2] $shape PUT the switch" "$(code PUT "$SETTINGS" "$TOK" "$FLIP_BODY")" 403
  expect "[2] $shape GET approvals" "$(code GET "$HOSTS" "$TOK")" 403
  expect "[2] $shape POST an approval" "$(code POST "$HOSTS" "$TOK" "$APPROVE_BODY")" 403
  expect "[2] $shape DELETE an approval" "$(code DELETE "$HOSTS/$NO_ID" "$TOK")" 403
done
now="$(switch_now)"; n="$(my_approvals)"
echo "      after [1] and [2]: the switch is $now (expect $ORIG), approvals made $n (expect 0)"
[ "$now" = "$ORIG" ] && [ "$n" = "0" ] || { echo "      FAIL: a caller who is not an administrator changed something"; fail=1; }

if [ "$AVAIL" = "true" ] && [ "$INSIDE" = "true" ]; then
  # [4] what even an administrator cannot approve
  i=0
  while IFS= read -r body; do
    [ -n "$body" ] || continue
    i=$((i+1))
    expect "[4.$i] administrator POST $body" "$(code POST "$HOSTS" "$ADM" "$body")" 422
  done <<'BODIES'
{"host": "localhost", "port": 8443}
{"host": "postgres", "port": 5432}
{"host": "keycloak", "port": 8080}
{"host": "127.0.0.1", "port": 8443}
{"host": "169.254.169.254", "port": 443}
{"host": "[::1]", "port": 8443}
{"host": "gis.cityhall.invalid", "port": 22}
{"host": "gis.cityhall.invalid", "port": 80}
{"host": "https://gis.cityhall.invalid", "port": 443}
{"host": "gis.cityhall.invalid/arcgis", "port": 443}
{"host": "gis.cityhall.invalid", "port": 6443, "verify": false}
BODIES
  n="$(my_approvals)"; echo "      approvals made after [4]: $n (expect 0)"
  [ "$n" = "0" ] || { echo "      FAIL: a refused approval was stored"; fail=1; }

  # [5] a refusal does not repeat what was sent
  MARK="INV64MARK$HEX"
  ECHO_BODY="{\"host\": \"gis.cityhall.invalid\", \"port\": 22, \"caPem\": \"-----BEGIN CERTIFICATE-----\\n$MARK\\n-----END CERTIFICATE-----\\n\"}"
  ANSWER="$(curl -sS -w '\n%{http_code}' -X POST -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' -d "$ECHO_BODY" "$HOSTS")"
  rc="$(printf '%s' "$ANSWER" | tail -n 1)"
  expect "[5] administrator POST a bad port with a certificate pasted" "$rc" 422
  case "$ANSWER" in
    *"$MARK"*|*"BEGIN CERTIFICATE"*) echo "      FAIL: the answer repeats the certificate that was sent"; fail=1 ;;
    *) echo "      the answer does not repeat what was sent" ;;
  esac

  # [6] an administrator approves a host and port
  CREATED="$(curl -sS -X POST -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' -d "$APPROVE_BODY" "$HOSTS")"
  ID1="$(printf '%s' "$CREATED" | jget 'd["id"]')"
  WHY="$(printf '%s' "$CREATED" | jget 'd["detail"]["reason"]')"
  if [ "$WHY" = "too_many" ]; then
    skip "[6] and [7]" "this server already holds as many approvals as it allows"
  else
    if [ -n "$ID1" ]; then MADE="$ID1"; fi
    SHAPE="$(printf '%s' "$CREATED" | jget '"ok" if d["port"]==6443 and d["allowHttp"] is False and d["hasCertificate"] is False and "caPem" not in d else "no"')"
    echo "  [6] administrator approves $NAME on 6443 -> id ${ID1:-none}, shape ${SHAPE:-no} (expect ok)"
    [ -n "$ID1" ] && [ "$SHAPE" = "ok" ] || { echo "      FAIL: ($(printf '%.200s' "$CREATED"))"; fail=1; }
    expect "[6] the same host and port again" "$(code POST "$HOSTS" "$ADM" "$APPROVE_BODY")" 409
    CREATED2="$(curl -sS -X POST -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' -d "$APPROVE_BODY_2" "$HOSTS")"
    ID2="$(printf '%s' "$CREATED2" | jget 'd["id"]')"
    if [ -n "$ID2" ]; then MADE="$MADE $ID2"; fi
    echo "  [6] the same host on port 8443 is its own approval -> id ${ID2:-none}"
    [ -n "$ID2" ] && [ "$ID2" != "$ID1" ] || { echo "      FAIL: ($(printf '%.200s' "$CREATED2"))"; fail=1; }
    LISTED="$(curl -sS -H "Authorization: Bearer $ADM" "$HOSTS" | NAME="$NAME" jget 'sorted(h["port"] for h in d if h["host"]==__import__("os").environ["NAME"])')"
    echo "      listed for $NAME: $LISTED (expect [6443, 8443])"
    [ "$LISTED" = "[6443, 8443]" ] || { echo "      FAIL: the list does not show both approvals"; fail=1; }

    # [7] and removes them
    for id in $ID1 $ID2; do
      expect "[7] administrator DELETE the approval" "$(code DELETE "$HOSTS/$id" "$ADM")" 204
    done
    [ -n "$ID1" ] && expect "[7] DELETE it again" "$(code DELETE "$HOSTS/$ID1" "$ADM")" 404
    expect "[7] DELETE an id that is not an id" "$(code DELETE "$HOSTS/not-an-id" "$ADM")" 404
    n="$(my_approvals)"; echo "      approvals made and still there after [7]: $n (expect 0)"
    if [ "$n" = "0" ]; then MADE=""; else echo "      FAIL: an approval was left behind"; fail=1; fi
  fi
else
  # The deployment's own setting comes first: no approval is given here, whoever asks.
  expect "[4] administrator POST an approval where the deployment allows none" "$(code POST "$HOSTS" "$ADM" "$APPROVE_BODY")" 409
  n="$(my_approvals)"
  [ "$n" = "0" ] || { echo "      FAIL: an approval was stored"; fail=1; }
  skip "[4] to [7]" "this deployment does not offer web sources, or fetches no address inside the network"
fi

# [8] the switch, only where it pauses nothing
off_legs(){ # with the switch off, a publisher's doors refuse before anything else is looked at
  expect "[8] publisher checks an address while the switch is off" "$(ask POST "$SRCS/check" "$PUBA" "$CHECK_NOWHERE")" "409 switched_off"
  expect "[8] publisher makes a source while the switch is off" "$(ask POST "$SRCS" "$PUBA" "$CREATE_NOWHERE")" "409 switched_off"
  n="$(my_sources)"
  [ "$n" = "0" ] || { echo "      FAIL: a source was made while the switch was off"; fail=1; }
}
if [ "$AVAIL" != "true" ]; then
  off_legs
  skip "[8] turning the switch" "this deployment does not offer web sources, so there is no switch to turn"
elif [ "$SOURCES0" = "0" ]; then
  [ "$ORIG" = "false" ] && off_legs
  expect "[8] administrator PUT the switch to $FLIP" "$(code PUT "$SETTINGS" "$ADM" "$FLIP_BODY")" 200
  now="$(switch_now)"; echo "      the switch reads $now (expect $FLIP)"
  [ "$now" = "$FLIP" ] || { echo "      FAIL: the switch did not change"; fail=1; }
  [ "$now" = "false" ] && off_legs
  expect "[8] administrator PUT the switch back to $ORIG" "$(code PUT "$SETTINGS" "$ADM" "$BACK_BODY")" 200
  now="$(switch_now)"; echo "      the switch reads $now (expect $ORIG)"
  [ "$now" = "$ORIG" ] || { echo "      FAIL: the switch was not put back"; fail=1; }
else
  [ "$ORIG" = "false" ] && off_legs
  skip "[8] turning the switch" "this server has ${SOURCES0:-?} web source(s); the switch is left alone so no refresh is paused"
fi
expect "[8] administrator PUT a switch with an extra field" "$(code PUT "$SETTINGS" "$ADM" '{"enabled": true, "insideHostsAllowed": true}')" 422
now="$(switch_now)"; [ "$now" = "$ORIG" ] || { echo "      FAIL: the switch ends $now, found $ORIG"; fail=1; }

# ---------------------------------------------------------------------------------------------
# The publisher's doors
# ---------------------------------------------------------------------------------------------
tv_mint publisher || { echo "inv64: FAIL — no second publisher token"; exit 1; }
PUBB="$TV_PUBLISHER_TOKEN"
SRC="$NO_ID"; RUN="$NO_ID"      # a made-up id until [11] makes a real source
ROLE_URL="$NOWHERE"
FULL=""                         # "yes" once the create door says the server holds all the sources it allows
in_time

# [9] addresses that can never be a source. The second publisher asks these and the first asks the
# ones further down: a person may check only so many addresses a minute, a create counts as one,
# and each of the two stays well inside that.
if [ "$ORIG" = "true" ]; then
  i=0
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    i=$((i+1))
    want="${line%% *}"; addr="${line#* }"
    body="{\"url\": \"$addr\"}"
    expect "[9.$i] publisher checks $addr" "$(ask POST "$SRCS/check" "$PUBB" "$body")" "422 $want"
    body="{\"name\": \"$LAYER-never-$i\", \"url\": \"$addr\"}"
    got="$(ask POST "$SRCS" "$PUBB" "$body")"
    if [ "$got" = "409 too_many_sources" ]; then FULL=yes; else expect "[9.$i] publisher makes a source from it" "$got" "422 $want"; fi
  done <<'ADDRESSES'
address_denied https://localhost/closures.geojson
address_denied https://127.0.0.1:8443/closures.geojson
address_denied https://169.254.169.254/closures.geojson
address_denied https://postgres:5432/closures.geojson
address_denied https://keycloak:8443/closures.geojson
bad_url https://someone:word@gis.cityhall.invalid/closures.geojson
credential_in_address https://gis.cityhall.invalid/closures.geojson?token=abc
is_a_query https://gis.cityhall.invalid/Roads/FeatureServer/0/query?where=1%3D1
ADDRESSES
  n="$(my_sources)"; echo "      sources made after [9]: $n (expect 0)"
  [ "$n" = "0" ] || { echo "      FAIL: a source was made from a refused address"; fail=1; }
  [ "$FULL" = "yes" ] && skip "[9] at the create door" "this server already holds as many web sources as it allows; the check door was asked"
else
  skip "[9]" "web sources are switched off or not offered here; every address is refused for that reason ([8])"
fi

# The fixture: one small GeoJSON document, served by a throwaway container on the stack's network.
# It answers every path with the same document and writes "HIT" for each connection it receives,
# so a connection that should never have been opened would show.
FIX_PORT=8799
FIX_URL="http://$FIX_NAME:$FIX_PORT/closures.geojson"
read -r -d '' FIXTURE_PY <<'PY'
import http.server, json, socket
DOC = json.dumps({"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"name": "First Street", "lanes": 2},
     "geometry": {"type": "Point", "coordinates": [-100.0, 40.0]}},
    {"type": "Feature", "properties": {"name": "Second Street", "lanes": 4},
     "geometry": {"type": "Point", "coordinates": [-100.1, 40.1]}},
    {"type": "Feature", "properties": {"name": "Third Street", "lanes": 2},
     "geometry": {"type": "Point", "coordinates": [-100.2, 40.2]}},
]}).encode()
class Handler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        print("HIT", flush=True)
        super().setup()
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/geo+json")
        self.send_header("Content-Length", str(len(DOC)))
        self.end_headers()
        self.wfile.write(DOC)
    def log_message(self, *args):
        pass
class BothFamilies(http.server.ThreadingHTTPServer):
    address_family = socket.AF_INET6
    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()
try:
    server = BothFamilies(("::", 8799), Handler)
except OSError:
    server = http.server.ThreadingHTTPServer(("0.0.0.0", 8799), Handler)
print("READY", flush=True)
server.serve_forever()
PY
start_fixture(){
  cid="$(docker compose ps -q api 2>/dev/null | head -n 1)"
  [ -n "$cid" ] || return 1
  # The image the api is running from, by its id: it is on this machine already.
  img="$(docker inspect -f '{{.Image}}' "$cid" 2>/dev/null)"
  net="$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$cid" 2>/dev/null | awk '{print $1}')"
  [ -n "$img" ] && [ -n "$net" ] || return 1
  FIX="$FIX_NAME"       # known to the clean-up from before the container exists
  docker run -d --rm --name "$FIX_NAME" --network "$net" --read-only --cap-drop ALL --log-driver json-file \
    --entrypoint python3 "$img" -u -c "$FIXTURE_PY" >/dev/null 2>&1 || return 1
  i=0
  while [ "$i" -lt 40 ]; do
    docker inspect "$FIX" >/dev/null 2>&1 || return 1
    docker logs "$FIX" 2>&1 | grep -q '^READY' && return 0
    sleep 0.5; i=$((i+1))
  done
  return 1
}

GO=""              # "yes" while the legs that need the fixture can go on
OWNER_LEGS=""      # "yes" once a real source exists and its first refresh has copied the features
FIX_ID=""
if [ "$ORIG" != "true" ] || [ "$INSIDE" != "true" ]; then
  skip "[10] to [17], and [12] with a real source" "web sources are switched off or not offered here, or this deployment fetches no address inside the network"
elif ! start_fixture; then
  skip "[10] to [17], and [12] with a real source" "the fixture container could not be started on the stack's network"
else
  GO=yes
  CHECK_FIX="{\"url\": \"$FIX_URL\"}"
  CREATE_FIX="{\"name\": \"$LAYER\", \"url\": \"$FIX_URL\"}"
  CREATE_FAST="{\"name\": \"$LAYER-fast\", \"url\": \"$FIX_URL\", \"schedule\": {\"kind\": \"interval\", \"minutes\": 30}}"
  APPROVE_FIX="{\"host\": \"$FIX_NAME\", \"port\": $FIX_PORT, \"allowHttp\": true, \"note\": \"made by inv64, safe to remove\"}"
  WITH_KEY="{\"url\": \"$FIX_URL?token=abc\"}"
  A_QUERY="{\"url\": \"http://$FIX_NAME:$FIX_PORT/Roads/FeatureServer/0/query\"}"
  OTHER_PORT="{\"url\": \"http://$FIX_NAME:8800/closures.geojson\"}"
fi

if [ "$GO" = "yes" ]; then
  # [10] inside the network: refused until an administrator approves the host and port
  expect "[10] publisher checks an inside address nobody approved" "$(ask POST "$SRCS/check" "$PUBA" "$CHECK_FIX")" "422 inside_not_approved"
  got="$(ask POST "$SRCS" "$PUBA" "$CREATE_FIX")"
  if [ "$got" = "409 too_many_sources" ]; then
    [ "$FULL" = "yes" ] || skip "[10] at the create door" "this server already holds as many web sources as it allows; the check door was asked"
    FULL=yes
  else
    expect "[10] publisher makes a source from it" "$got" "422 inside_not_approved"
  fi
  h="$(hits)"; n="$(my_sources)"
  echo "      the inside server received $h connection(s) (expect 0); sources made $n (expect 0)"
  [ "$h" = "0" ] && [ "$n" = "0" ] || { echo "      FAIL: an address nobody approved was fetched, or a source was made"; fail=1; }

  CREATED="$(curl -sS -X POST -H "Authorization: Bearer $ADM" -H 'Content-Type: application/json' -d "$APPROVE_FIX" "$HOSTS")"
  FIX_ID="$(printf '%s' "$CREATED" | jget 'd["id"]')"
  WHY="$(printf '%s' "$CREATED" | jget 'd["detail"]["reason"]')"
  if [ -n "$FIX_ID" ]; then
    MADE="$MADE $FIX_ID"
    echo "  [10] administrator approves the fixture's host and port -> id $FIX_ID"
  elif [ "$WHY" = "too_many" ]; then
    skip "[10] from the approval on, to [17]" "this server already holds as many approvals as it allows"
    GO=""
  else
    echo "  [10] administrator approves the fixture's host and port -> refused"
    echo "      FAIL: ($(printf '%.200s' "$CREATED"))"; fail=1; GO=""
  fi
fi

if [ "$GO" = "yes" ]; then
  in_time
  SEEN="$(curl -sS -X POST -H "Authorization: Bearer $PUBA" -H 'Content-Type: application/json' -d "$CHECK_FIX" "$SRCS/check" \
    | jget 'd["kind"]+" "+str(d["featureCount"])')"
  h="$(hits)"
  echo "  [10] publisher checks the same address, now approved -> ${SEEN:-refused} (expect geojson 3); the inside server received $h connection(s) (expect 1)"
  [ "$SEEN" = "geojson 3" ] && [ "$h" = "1" ] || { echo "      FAIL: the approved address was not read once"; fail=1; }
  expect "[10] approved host, a key in the address" "$(ask POST "$SRCS/check" "$PUBA" "$WITH_KEY")" "422 credential_in_address"
  expect "[10] approved host, a query in place of the layer" "$(ask POST "$SRCS/check" "$PUBA" "$A_QUERY")" "422 is_a_query"
  expect "[10] approved host, another port" "$(ask POST "$SRCS/check" "$PUBA" "$OTHER_PORT")" "422 inside_not_approved"
  h2="$(hits)"; echo "      the inside server received $h2 connection(s) (expect $h)"
  [ "$h2" = "$h" ] || { echo "      FAIL: a connection was opened for an address that was refused"; fail=1; }

  # [11] a publisher makes a source; the first refresh copies it
  CREATED="$(curl -sS -X POST -H "Authorization: Bearer $PUBA" -H 'Content-Type: application/json' -d "$CREATE_FIX" "$SRCS")"
  SID="$(printf '%s' "$CREATED" | jget 'd["id"]')"
  MADE_LID="$(printf '%s' "$CREATED" | jget 'd["targetLayerId"]')"
  RID="$(printf '%s' "$CREATED" | jget 'd["lastRun"]["id"]')"
  WHY="$(printf '%s' "$CREATED" | jget 'd["detail"]["reason"]')"
  echo "  [11] publisher makes a source from the approved address -> source ${SID:-none}, first refresh ${RID:-none}"
  if [ "$WHY" = "too_many_sources" ]; then
    skip "[11] to [16], and [12] with a real source" "this server already holds as many web sources as it allows"
  elif [ -z "$SID" ] || [ -z "$RID" ] || [ -z "$MADE_LID" ]; then
    echo "      FAIL: ($(printf '%.300s' "$CREATED"))"; fail=1
  else
    ST=""; i=0
    while [ "$i" -lt 60 ]; do
      ST="$(curl -sS -H "Authorization: Bearer $PUBA" "$RUNS/$RID" | jget 'd["status"]+" "+str(d["insertedRows"])')"
      case "$ST" in completed*|failed*|canceled*) break ;; esac
      sleep 1; i=$((i+1))
    done
    echo "      the first refresh -> ${ST:-unread} (expect completed 3)"
    # One refresh runs at a time for the whole server. If ours is still waiting its turn and another
    # source's refresh is under way, that is a busy server, not a failed leg.
    BUSY="$(curl -sS -H "Authorization: Bearer $ADM" "$ALL" | SID="$SID" jget 'len([s for s in d if s["id"] != __import__("os").environ["SID"] and (s.get("lastRun") or {}).get("status") in ("pending", "running")])')"
    STATE0="$(SRC="$SID"; source_state)"
    if [ "$ST" = "completed 3" ] && [ "$STATE0" = "manual|None|$RID|$A_ID" ]; then
      OWNER_LEGS=yes; SRC="$SID"; RUN="$RID"; ROLE_URL="$FIX_URL"
      echo "      the source reads $STATE0: by hand only, no next time, its first refresh, its maker as owner"
    else
      case "$ST" in
        pending*)
          if [ "${BUSY:-0}" != "0" ]; then
            skip "[11] the first refresh, and [12] with a real source to [16]" "the server's refresh worker is busy with other sources"
          else
            echo "      FAIL: the first refresh never started"; fail=1
          fi ;;
        "completed 3")
          echo "      FAIL: the new source reads ${STATE0:-nothing} (expect manual|None|$RID|$A_ID)"; fail=1 ;;
        *)
          WHY="$(curl -sS -H "Authorization: Bearer $PUBA" "$RUNS/$RID" | jget 'd["error"]')"
          echo "      FAIL: the first refresh did not copy the three features (${WHY:-no reason given})"; fail=1 ;;
      esac
      # The source is not used further: take it and its layer away now.
      code DELETE "$SRCS/$SID" "$ADM" >/dev/null
      rc="$(code DELETE "$API/layers/$MADE_LID" "$PUBA")"
      case "$rc" in 2*) MADE_LID="" ;; esac
    fi
  fi
fi

# [12] no credential, and a viewer, on each of the ten doors. With a real source and refresh where
# [11] made them, a made-up id otherwise: the answer must not depend on which.
in_time
ROLE_CHECK="{\"url\": \"$ROLE_URL\"}"
ROLE_CREATE="{\"name\": \"$LAYER-role\", \"url\": \"$ROLE_URL\"}"
n0="$(my_sources)"
for who in anon viewer; do
  if [ "$who" = "anon" ]; then TOK="-"; want=401; else TOK="$VIEW"; want=403; fi
  expect "[12] $who POST /web-sources/check" "$(code POST "$SRCS/check" "$TOK" "$ROLE_CHECK")" "$want"
  expect "[12] $who GET /web-sources" "$(code GET "$SRCS" "$TOK")" "$want"
  expect "[12] $who POST /web-sources" "$(code POST "$SRCS" "$TOK" "$ROLE_CREATE")" "$want"
  expect "[12] $who GET /web-sources/{id}" "$(code GET "$SRCS/$SRC" "$TOK")" "$want"
  expect "[12] $who PUT /web-sources/{id}/schedule" "$(code PUT "$SRCS/$SRC/schedule" "$TOK" "$HOURLY")" "$want"
  expect "[12] $who POST /web-sources/{id}/run" "$(code POST "$SRCS/$SRC/run" "$TOK")" "$want"
  expect "[12] $who GET /web-source-runs/{id}" "$(code GET "$RUNS/$RUN" "$TOK")" "$want"
  expect "[12] $who POST /web-source-runs/{id}/cancel" "$(code POST "$RUNS/$RUN/cancel" "$TOK")" "$want"
  expect "[12] $who DELETE /web-sources/{id}" "$(code DELETE "$SRCS/$SRC" "$TOK")" "$want"
  expect "[12] $who GET /admin/web-sources" "$(code GET "$ALL" "$TOK")" "$want"
done
n="$(my_sources)"; echo "      sources made by this run after [12]: $n (expect $n0)"
[ "$n" = "$n0" ] || { echo "      FAIL: a caller who may not use web sources made or removed one"; fail=1; }
expect "[12] a publisher GET /admin/web-sources" "$(code GET "$ALL" "$PUBB")" 403

if [ "$OWNER_LEGS" = "yes" ]; then
  same_source "[12]"

  # [13] another publisher
  MINE="$(curl -sS -H "Authorization: Bearer $PUBB" "$SRCS" | jget 'len(d["sources"])')"
  echo "  [13] another publisher lists their own sources -> ${MINE:-unread} (expect 0)"
  [ "$MINE" = "0" ] || { echo "      FAIL: a publisher's list shows someone else's source"; fail=1; }
  expect "[13] another publisher GET the source" "$(code GET "$SRCS/$SRC" "$PUBB")" 404
  expect "[13] another publisher PUT its schedule" "$(code PUT "$SRCS/$SRC/schedule" "$PUBB" "$HOURLY")" 404
  expect "[13] another publisher POST a refresh" "$(code POST "$SRCS/$SRC/run" "$PUBB")" 404
  expect "[13] another publisher GET its refresh" "$(code GET "$RUNS/$RUN" "$PUBB")" 404
  expect "[13] another publisher POST stop its refresh" "$(code POST "$RUNS/$RUN/cancel" "$PUBB")" 404
  expect "[13] another publisher DELETE the source" "$(code DELETE "$SRCS/$SRC" "$PUBB")" 404
  same_source "[13]"

  # [14] an administrator who is not the owner
  expect "[14] administrator GET the source" "$(code GET "$SRCS/$SRC" "$ADM")" 404
  expect "[14] administrator PUT its schedule" "$(code PUT "$SRCS/$SRC/schedule" "$ADM" "$HOURLY")" 404
  expect "[14] administrator POST a refresh" "$(code POST "$SRCS/$SRC/run" "$ADM")" 404
  expect "[14] administrator GET its refresh" "$(code GET "$RUNS/$RUN" "$ADM")" 404
  expect "[14] administrator POST stop its refresh" "$(code POST "$RUNS/$RUN/cancel" "$ADM")" 404
  OWNER_SEEN="$(curl -sS -H "Authorization: Bearer $ADM" "$ALL" | SRC="$SRC" jget '[s["ownerId"] for s in d if s["id"]==__import__("os").environ["SRC"]][0]')"
  echo "  [14] the administrator's list shows the source with its owner -> ${OWNER_SEEN:-not listed} (expect $A_ID)"
  [ "$OWNER_SEEN" = "$A_ID" ] || { echo "      FAIL: the administrator's list does not show the source with its owner"; fail=1; }
  same_source "[14]"

  # [15] the owner's own limits
  in_time
  expect "[15] owner PUT a schedule of every 59 minutes" "$(code PUT "$SRCS/$SRC/schedule" "$PUBA" '{"kind": "interval", "minutes": 59}')" 422
  expect "[15] owner PUT a schedule of every minute" "$(code PUT "$SRCS/$SRC/schedule" "$PUBA" '{"kind": "interval", "minutes": 1}')" 422
  expect "[15] owner makes a source that refreshes every 30 minutes" "$(code POST "$SRCS" "$PUBA" "$CREATE_FAST")" 422
  same_source "the refused schedules"
  expect "[15] owner PUT a schedule of every 60 minutes" "$(code PUT "$SRCS/$SRC/schedule" "$PUBA" "$HOURLY")" 200
  KIND="$(curl -sS -H "Authorization: Bearer $PUBA" "$SRCS/$SRC" | jget 'd["schedule"]["kind"]+" "+str(d["schedule"]["minutes"])')"
  echo "      the schedule reads $KIND (expect interval 60)"
  [ "$KIND" = "interval 60" ] || { echo "      FAIL: the schedule the door accepted was not stored"; fail=1; }
  expect "[15] owner PUT the schedule back to by hand" "$(code PUT "$SRCS/$SRC/schedule" "$PUBA" "$MANUAL")" 200
  expect "[15] owner POST a second refresh at once" "$(ask POST "$SRCS/$SRC/run" "$PUBA")" "429 too_soon"
  expect "[15] owner turns editing on for the layer" "$(code PUT "$API/layers/$MADE_LID/editing" "$PUBA" '{"editingEnabled": true}')" 409
  same_source "[15]"

  # [16] the administrator detaches it
  expect "[16] administrator DELETE the source" "$(code DELETE "$SRCS/$SRC" "$ADM")" 204
  expect "[16] owner GET the source" "$(code GET "$SRCS/$SRC" "$PUBA")" 404
  n="$(my_sources)"; echo "      sources made by this run after [16]: $n (expect 0)"
  [ "$n" = "0" ] || { echo "      FAIL: the source was not removed"; fail=1; }
  expect "[16] owner turns editing on for the layer, which stayed" "$(code PUT "$API/layers/$MADE_LID/editing" "$PUBA" '{"editingEnabled": true}')" 200
  rc="$(code DELETE "$API/layers/$MADE_LID" "$PUBA")"
  echo "  [16] owner deletes the layer -> $rc"
  case "$rc" in 2*) MADE_LID="" ;; *) echo "      note: the layer was not deleted ($rc); the clean-up tries again" ;; esac
fi

if [ -n "$FIX_ID" ]; then
  # [17] the approval is removed: the address is refused again
  in_time
  h="$(hits)"
  expect "[17] administrator DELETE the fixture's approval" "$(code DELETE "$HOSTS/$FIX_ID" "$ADM")" 204
  expect "[17] publisher checks the address again" "$(ask POST "$SRCS/check" "$PUBA" "$CHECK_FIX")" "422 inside_not_approved"
  h2="$(hits)"; n="$(my_approvals)"
  echo "      the inside server received $h2 connection(s) in all (expect $h, as before the approval was removed); approvals made and still there $n (expect 0)"
  [ "$h2" = "$h" ] && [ "$h2" != "gone" ] || { echo "      FAIL: the address was fetched after its approval was removed, or the fixture stopped"; fail=1; }
  if [ "$n" = "0" ]; then MADE=""; else echo "      FAIL: an approval was left behind"; fail=1; fi
fi

if [ "$fail" != "0" ]; then echo "inv64: FAIL"; exit 1; fi
if [ "$skipped" -gt 0 ]; then
  echo "PARTIAL: inv64 — $skipped group(s) of legs not run, each named above with its reason"
  [ -n "${TV_PARTIAL_FILE:-}" ] && echo "inv64($skipped)" >> "$TV_PARTIAL_FILE"
fi
echo "inv64: PASS"
