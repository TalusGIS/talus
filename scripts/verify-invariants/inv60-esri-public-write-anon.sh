#!/usr/bin/env bash
# Invariant — nobody writes through the GeoServices doors without signing in, on EITHER path.
#
# The GeoServices (Esri REST) surface is served twice: at /esri-auth, which challenges every caller
# that sent no credential, and at /esri, which lets anyone read what has been shared with the public.
# The same handlers answer both. So the nine WRITE doors exist on the public path too, behind a
# sign-in that is optional there, and the only thing standing between an anonymous caller and an
# edit is the handler's own refusal. This script proves that refusal on the public path, door by
# door:
#
#   [1]-[5] anonymous POST applyEdits (layer level), applyEdits (service level), addFeatures,
#           updateFeatures, deleteFeatures                                  -> 401 + a Basic challenge
#   [6]     anonymous PUT to the attachment upload door                     -> 401 + a Basic challenge
#   [7]-[9] anonymous POST addAttachment, updateAttachment, deleteAttachments -> 401 + a Basic challenge
#   [10]    a forged `alg:none` bearer on applyEdits                        -> 401 (a credential that is
#           presented and invalid is refused; it is never treated as "no credential")
#   [11]    control: anonymous POST /esri/rest/info -> 200 (the public path is alive, so [1]-[9] are
#           refusals and not a dead route)
#
# Deny rule: ONLY 401 passes. Every request names a layer that does not exist, so a door that let an
# anonymous caller past its sign-in check would answer 404 ("no such layer") — which is therefore a
# FAIL here, not a pass: it would mean the caller got as far as the lookup. For the same reason
# nothing can be written even if a door were open: there is no such layer to write to.
#
# Token-free and fixture-free: it creates nothing, so it leaves nothing behind and never fails on an
# expired token. Needs the running stack. bash 3.2-safe; jq-free.
set -u

API_BASE="${API_BASE:-http://localhost:8000/api/v1}"
ESRI="$API_BASE/esri"                        # the PUBLIC path — never /esri-auth
NOLAYER="tal_00000000"
FS="$ESRI/rest/services/$NOLAYER/FeatureServer"
FORGED='eyJhbGciOiJub25lIn0.eyJzdWIiOiJoYWNrZXIifQ.'
OUT="$(mktemp "${TMPDIR:-/tmp}/inv60.XXXXXX")" || { echo "inv60: FAIL — mktemp"; exit 2; }
trap 'rm -f "$OUT" "$OUT.h"' EXIT

fail=0
echo "inv60: anonymous writes on the public GeoServices path = $ESRI/*"

# refused <label> <METHOD> <url> [curl args...] — the answer must be 401 and carry a Basic challenge
refused(){
  label="$1"; method="$2"; url="$3"; shift 3
  rc=$(curl -sS -o "$OUT" -D "$OUT.h" -w '%{http_code}' -X "$method" "$@" "$url")
  echo "  [$label] -> $rc (expect 401)"
  case "$rc" in
    401)
      if ! grep -qi '^www-authenticate: *Basic' "$OUT.h"; then
        echo "      FAIL: 401 without a Basic challenge (a desktop client would not be asked to sign in)"; fail=1
      fi ;;
    2*)  echo "      FAIL: an anonymous caller reached a write door (leaked allow) — $(head -c 200 "$OUT")"; fail=1 ;;
    404) echo "      FAIL: got past the sign-in check as far as the layer lookup — $(head -c 200 "$OUT")"; fail=1 ;;
    *)   echo "      FAIL: expected 401, got $rc (stack down? wrong API_BASE?) — $(head -c 200 "$OUT")"; fail=1 ;;
  esac
}

EDITS='[{"attributes":{"OBJECTID":1}}]'
refused "1 applyEdits, layer level"   POST "$FS/0/applyEdits"     --data-urlencode 'f=json' --data-urlencode "updates=$EDITS"
refused "2 applyEdits, service level" POST "$FS/applyEdits"       --data-urlencode 'f=json' --data-urlencode "edits=[{\"id\":0,\"updates\":$EDITS}]"
refused "3 addFeatures"               POST "$FS/0/addFeatures"    --data-urlencode 'f=json' --data-urlencode "features=$EDITS"
refused "4 updateFeatures"            POST "$FS/0/updateFeatures" --data-urlencode 'f=json' --data-urlencode "features=$EDITS"
refused "5 deleteFeatures"            POST "$FS/0/deleteFeatures" --data-urlencode 'f=json' --data-urlencode 'objectIds=1'
refused "6 attachment upload (PUT)"   PUT  "$ESRI/layers/$NOLAYER/attachments/1/inv60.txt" --data-binary 'inv60'
refused "7 addAttachment"             POST "$FS/0/1/addAttachment"     -F 'f=json' -F 'attachment=@/dev/null;filename=inv60.txt;type=text/plain'
refused "8 updateAttachment"          POST "$FS/0/1/updateAttachment"  -F 'f=json' -F 'attachmentId=1' -F 'attachment=@/dev/null;filename=inv60.txt;type=text/plain'
refused "9 deleteAttachments"         POST "$FS/0/1/deleteAttachments" --data-urlencode 'f=json' --data-urlencode 'attachmentIds=1'

# [10] a forged token must be refused as a bad credential, never downgraded to "anonymous"
rc=$(curl -sS -o "$OUT" -w '%{http_code}' -X POST -H "Authorization: Bearer $FORGED" \
     --data-urlencode 'f=json' --data-urlencode "updates=$EDITS" "$FS/0/applyEdits")
echo "  [10 forged alg:none bearer on applyEdits] -> $rc (expect 401)"
[ "$rc" = "401" ] || { echo "      FAIL: a forged token must be 401, got $rc — $(head -c 200 "$OUT")"; fail=1; }

# [11] control: the public path answers, so the 401s above are refusals of a live route
rc=$(curl -sS -o "$OUT" -w '%{http_code}' -X POST --data-urlencode 'f=json' "$ESRI/rest/info")
echo "  [11 control: anonymous POST /esri/rest/info] -> $rc (expect 200)"
[ "$rc" = "200" ] || { echo "      FAIL: the public GeoServices path did not answer ($rc) — $(head -c 200 "$OUT")"; fail=1; }

if [ "$fail" -eq 0 ]; then echo "inv60: PASS"; else echo "inv60: FAIL"; fi
exit "$fail"
