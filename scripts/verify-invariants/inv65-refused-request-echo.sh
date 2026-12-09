#!/usr/bin/env bash
# Invariant — a refused request does not send back what was sent.
#
# When a request does not fit the shape its door declares, the server refuses it before the door
# does anything. The answer says what kind of problem it is, where, and why (`type`, `loc`, `msg`)
# and nothing else. It must never repeat the request: a request can carry a password or a token, and
# a secret that is stored write-only must not come back in an answer. Before the fix the answer
# repeated the refused value, or the WHOLE body when a required member was missing, so a perfectly
# good password came back beside the member that was wrong.
#
#   [control] the server answers                                                        -> 200
#   [1] no credential, a database connection carrying a password                        -> 401,
#       and the answer does not repeat it (the sign-in is asked for before the body is looked at)
#   [2] an administrator, a database connection whose password is itself refused        -> 422
#       (a control character), and whose name is missing
#   [3] an administrator, a database connection with a good password and no name        -> 422
#   [4] an administrator, a geocoding service with a token and no name                  -> 422
#   [5] a signed-in account changing its own password: the current one, and no new one  -> 422
#   [6] Talus+, the AI token door: a token of the wrong shape, and a made-up member     -> 422
#   [7] Talus+, a delivery target: a secret, and no kind or name                        -> 422
#   [8] an administrator testing a backup destination whose address carries a login       -> 422
#       and has a host name the address parser itself refuses
#   [9] Talus+, an administrator testing a mail relay whose host field holds pasted text  -> 422,
#       and the answer, which this door writes itself, does not repeat it
#   [10] nothing was stored: as many database connections and geocoding services as before
#
#   In [2] to [8] the answer is a list of problems, each with `type`, `loc` and `msg` and no other
#   member, and the value that was sent is nowhere in it. [8] and [9] hold one more thing: the
#   reason for refusing an address or a host name is a fixed sentence, never the text typed there,
#   because an address can carry a login.
#
# What it changes: nothing. Every request here is one its door cannot take: [1] to [5] and [7] lack
# a member the door requires, and [6] carries a member that door forbids, beside a token that is not
# the shape of one. The server refuses each before the door runs, so none can be stored. [8] and
# [9] are doors that test a destination and store nothing whatever they are sent. The values
# sent are made up for this run and are no one's password or token. The throwaway administrator
# comes from _principals.sh and is removed at the end.
#
# [6], [7] and [9] are doors of Talus+. On a server where that module is not installed there is nothing
# of theirs to check, and the script says so. Where the module is installed and the door answers
# "not found" (no licence for it here), the leg is skipped by name and the script is listed under
# PARTIAL in the summary, never as a plain pass.
#
# PRE-FIX BASELINE (run on the dev stack before the fix was loaded): [2] to [7] FAIL, each answer
# repeating the value; [1] and the count pass. [8] and [9] were added later, with the change that
# made those two reasons fixed sentences.
#
# Needs the running stack + .env. bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv65: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
fail=0
OUT="$(mktemp "${TMPDIR:-/tmp}/inv65-body.XXXXXX")" || { echo "inv65: FAIL — mktemp"; exit 1; }
# per the _principals.sh trap contract: declare leg_cleanup, never an own EXIT trap.
leg_cleanup(){ rm -f "$OUT"; }

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh
# shellcheck disable=SC1091
. scripts/verify-invariants/_paid.sh
TV_PAID_NAME="inv65"; TV_PAID_MODE="a Talus+ door answered not found"

# What is wrong with the answer in <file>, given the value that was sent; "ok" when nothing is.
CHECK_PY='
import json, sys
raw = open(sys.argv[1], encoding="utf-8", errors="replace").read()
why = []
if sys.argv[2] in raw:
    why.append("the answer repeats the value that was sent")
try:
    items = json.loads(raw)["detail"]
    if not isinstance(items, list) or not items:
        raise ValueError
    more = sorted({k for i in items for k in i} - {"type", "loc", "msg"})
    if more:
        why.append("a problem carries " + ", ".join(more))
    if any(not {"type", "loc", "msg"} <= set(i) for i in items):
        why.append("a problem lacks type, loc or msg")
except Exception:
    why.append("the answer is not a list of problems")
print("; ".join(why) or "ok")
'
COUNT_PY='
import json, sys
try:
    d = json.load(sys.stdin)
    print(len(d if isinstance(d, list) else d["items"]))
except Exception:
    print("")
'

req(){ # <method> <url> <token|-> <body> -> http code; the answer is left in $OUT
  if [ "$3" = "-" ]; then
    curl -sS -o "$OUT" -w '%{http_code}' -X "$1" -H 'Content-Type: application/json' -d "$4" "$2"
  else
    curl -sS -o "$OUT" -w '%{http_code}' -X "$1" -H "Authorization: Bearer $3" \
      -H 'Content-Type: application/json' -d "$4" "$2"
  fi
}
count(){ # <url> <token> -> how many the list door returns ('' when it cannot be read)
  curl -sS -H "Authorization: Bearer $2" "$1" | python3 -c "$COUNT_PY" 2>/dev/null
}
# refused <label> <code> <value sent>: the code is 422 and the answer in $OUT is clean
refused(){
  echo "  $1 -> $2 (expect 422)"
  case "$2" in
    422)
      v="$(python3 -c "$CHECK_PY" "$OUT" "$3")"
      if [ "$v" = "ok" ]; then echo "      the answer has type, loc and msg only, and not the value"
      else echo "      FAIL: $v"; echo "      answer: $(cut -c1-300 "$OUT")"; fail=1; fi ;;
    2*) echo "      FAIL: ACCEPTED ($2) — a request this door cannot take was taken"
        echo "      answer: $(cut -c1-300 "$OUT")"; fail=1 ;;
    *)  echo "      FAIL: expected 422, got $2"; echo "      answer: $(cut -c1-300 "$OUT")"; fail=1 ;;
  esac
}

echo "inv65: a refused request does not send back what was sent = $API"

# [control] the server answers, so a refusal below is a refusal and not a dead server.
c="$(curl -sS -o /dev/null -w '%{http_code}' "$API/public/config")"
echo "  [control] anonymous GET /public/config -> $c (expect 200)"
[ "$c" = "200" ] || { rm -f "$OUT"; echo "inv65: FAIL — the server did not answer"; exit 1; }

# Which Talus+ modules the api was told to mount, read from the api itself ("?" when it cannot be read).
MODULES="$(docker compose exec -T api sh -c 'printf "MOD|%s" "${TALUS_EXTRA_MODULES:-}"' < /dev/null 2>/dev/null)"
case "$MODULES" in MOD\|*) MODULES="${MODULES#MOD|}" ;; *) MODULES="?" ;; esac
# plus_absent <leg and door> <module>: the door answered 404
plus_absent(){
  case ",$MODULES," in
    *",paid.$2,"*) tv_env_leg "$1" "Talus+ $2 is installed and the door answers not found (no licence for it here), so its refusal was not checked" ;;
    ",?,") tv_env_leg "$1" "the door answers not found, and which Talus+ modules are installed could not be read from the api" ;;
    *) echo "  $1 -> 404: Talus+ $2 is not installed on this server; nothing of its to check" ;;
  esac
}

HEX="$(python3 -c 'import secrets;print(secrets.token_hex(6))')"
MARK="INV65MARK$HEX"
# Built once, here: JSON with \" inside $(…) as a function argument is mangled by bash 3.2.
# None of the bodies can be taken by its door (see the header), so none can be stored.
CONN_BAD_PW="{\"dialect\": \"postgresql\", \"host\": \"db.cityhall.invalid\", \"port\": 5432, \"database\": \"d\", \"username\": \"u\", \"password\": \"$MARK\\u0007\"}"
CONN_GOOD_PW="{\"dialect\": \"postgresql\", \"host\": \"db.cityhall.invalid\", \"port\": 5432, \"database\": \"d\", \"username\": \"u\", \"password\": \"$MARK\"}"
GEOCODER="{\"type\": \"arcgis\", \"url\": \"https://geocode.cityhall.invalid/GeocodeServer\", \"token\": \"$MARK\"}"
OWN_PW="{\"currentPassword\": \"$MARK\"}"
AI_TOKEN="{\"token\": \"$MARK\", \"madeUpMember\": 1}"
DELIVERY="{\"secret\": \"$MARK\"}"
BACKUP_TEST="{\"endpoint\": \"https://user:$MARK@s3\\u2100.cityhall.invalid\", \"accessKey\": \"a\", \"secretKey\": \"s\"}"
RELAY_TEST="{\"kind\": \"email\", \"smtpHost\": \"$MARK pasted here\", \"smtpPort\": 587, \"smtpTls\": \"starttls\", \"smtpUsername\": \"u\", \"secret\": \"s\"}"

# [1] no credential: the sign-in is asked for first, and the answer does not repeat the body
c="$(req POST "$API/sql-connections" - "$CONN_GOOD_PW")"
echo "  [1] anonymous POST /sql-connections with a password -> $c (expect 401)"
[ "$c" = "401" ] || { echo "      FAIL: expected 401, got $c"; fail=1; }
if grep -q "$MARK" "$OUT"; then echo "      FAIL: the answer repeats the value that was sent"; fail=1; fi

tv_mint admin || { echo "inv65: FAIL — no admin token"; exit 1; }
ADM="$TV_ADMIN_TOKEN"
CONNS0="$(count "$API/sql-connections" "$ADM")"
GEOS0="$(count "$API/geocoders" "$ADM")"
case "$CONNS0$GEOS0" in ''|*[!0-9]*) echo "inv65: FAIL — an administrator could not list the connections and geocoding services"; exit 1 ;; esac
[ -n "$CONNS0" ] && [ -n "$GEOS0" ] || { echo "inv65: FAIL — an administrator could not list the connections and geocoding services"; exit 1; }

# [2]–[5] the open-source doors
refused "[2] administrator POST /sql-connections, the password refused and no name" \
  "$(req POST "$API/sql-connections" "$ADM" "$CONN_BAD_PW")" "$MARK"
refused "[3] administrator POST /sql-connections, a good password and no name" \
  "$(req POST "$API/sql-connections" "$ADM" "$CONN_GOOD_PW")" "$MARK"
refused "[4] administrator POST /geocoders, a token and no name" \
  "$(req POST "$API/geocoders" "$ADM" "$GEOCODER")" "$MARK"
refused "[5] a signed-in account POST /me/password, the current password and no new one" \
  "$(req POST "$API/me/password" "$ADM" "$OWN_PW")" "$MARK"

# [6]/[7] the Talus+ doors, where this server has them
c="$(req PUT "$API/ai-settings" "$ADM" "$AI_TOKEN")"
if [ "$c" = "404" ]; then
  plus_absent "[6] administrator PUT /ai-settings" ai
else
  refused "[6] administrator PUT /ai-settings, a token of the wrong shape and a made-up member" "$c" "$MARK"
fi
c="$(req POST "$API/delivery-targets" "$ADM" "$DELIVERY")"
if [ "$c" = "404" ]; then
  plus_absent "[7] administrator POST /delivery-targets" reports
else
  refused "[7] administrator POST /delivery-targets, a secret and no kind or name" "$c" "$MARK"
fi

# [8] the backup destination's test door: an address is refused without being quoted
refused "[8] administrator POST /admin/backups/destination/test, an address with a login in it" \
  "$(req POST "$API/admin/backups/destination/test" "$ADM" "$BACKUP_TEST")" "$MARK"

# [9] Talus+, the delivery test door: it reads the body by hand and writes its own refusal
c="$(req POST "$API/delivery-targets/test" "$ADM" "$RELAY_TEST")"
if [ "$c" = "404" ]; then
  plus_absent "[9] administrator POST /delivery-targets/test" reports
else
  echo "  [9] administrator POST /delivery-targets/test, pasted text as the mail host -> $c (expect 422)"
  if [ "$c" != "422" ]; then
    echo "      FAIL: expected 422, got $c"; echo "      answer: $(cut -c1-300 "$OUT")"; fail=1
  elif grep -q "$MARK" "$OUT"; then
    echo "      FAIL: the answer repeats the value that was sent"; echo "      answer: $(cut -c1-300 "$OUT")"; fail=1
  else
    echo "      the answer does not repeat the value"
  fi
fi

# [10] nothing was stored
CONNS1="$(count "$API/sql-connections" "$ADM")"
GEOS1="$(count "$API/geocoders" "$ADM")"
echo "  [10] database connections $CONNS0 -> $CONNS1, geocoding services $GEOS0 -> $GEOS1 (expect no change)"
if [ "$CONNS1" != "$CONNS0" ] || [ "$GEOS1" != "$GEOS0" ]; then
  echo "      FAIL: a refused request changed what is stored"; fail=1
fi

tv_partial_report
if [ "$fail" = "0" ]; then echo "inv65: PASS"; else echo "inv65: FAIL"; exit 1; fi
