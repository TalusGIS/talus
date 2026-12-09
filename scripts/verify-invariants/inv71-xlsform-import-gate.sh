#!/usr/bin/env bash
# Invariant (forms-and-tasks ft6) — making a layer from an XLSForm. The door is for the people who may make a layer (a
# publisher or an administrator). The file is untrusted: it is read under caps, values only (a formula is never worked
# out), nothing it points to is fetched, and a preview makes nothing. What an import makes belongs to the importer and
# is shared with no one.
#
# Fixtures (built here, standard library only): a small XLSForm F (a point layer: a picklist question, a text
# question shown when it is "poor", two numbers and a calculated difference, a note, a repeat; one question's name is a
# formula whose saved value differs from the formula); a file over 5 MB; a zip whose sheet unpacks past the cap; a
# sheet with a DOCTYPE.
# Legs:
#   1. POST /layers/from-xlsform: anon / forged -> 401 · the viewer -> 403 · the data-editor -> 403
#   2. OWNER previews F -> 200, committed false, the note reported with its row number; no layer made
#   3. a file over 5 MB -> 413 · a sheet that unpacks past the cap -> 422 · a DOCTYPE -> 422, also written in UTF-16
#      (whose bytes a check on the raw bytes would miss); no layer made by any
#   4. OWNER makes F -> 200: the layer has the fields, the formula's saved value as a key (not the formula), the
#      picklist named "Form list condition (<id>)", the show-when rule, the calculation and a relate to the repeat's
#      table; the viewer cannot read the layer
#
# Deny rule: any 2xx where a refusal is expected, a layer made by a preview or a refused file, a formula's text in a
# key, or an imported layer readable by someone it was not shared with = FAIL. bash 3.2-safe; -sS curl; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv71: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
FORGED='eyJhbGciOiJub25lIn0.eyJzdWIiOiJoYWNrZXIifQ.'
fail=0

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh
tv_mint publisher || { echo "inv71: FAIL — no owner token"; exit 1; }
OWNER="$TV_PUBLISHER_TOKEN"
tv_mint editor || { echo "inv71: FAIL — no editor token"; exit 1; }
ED="$TV_EDITOR_TOKEN"
tv_mint viewer || { echo "inv71: FAIL — no viewer token"; exit 1; }
VW="$TV_VIEWER_TOKEN"
JSON='Content-Type: application/json'

code() { curl -sS -o /dev/null -w '%{http_code}' "$@"; }
jget() { python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }
leg() { if [ "$2" = "$3" ]; then echo "  PASS $1 ($3)"; else echo "  FAIL $1 (expected $2, got $3)"; fail=1; fi; }
layers() { docker compose exec -T postgres psql -U "$TV_PGUSER" -d "$TV_PGDB" -Atc "SELECT count(*) FROM platform.layers"; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/inv71.XXXXXX")"
LID=""; TIDS=""; DOMS=""
leg_cleanup() { # the layer, its table and pick list, the files (run by _principals.sh's exit trap)
  for L in $LID $TIDS; do curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/layers/$L"; done
  for D in $DOMS; do curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $OWNER" "$API/custom-domains/$D"; done
  rm -rf "$WORK"
}

# the files, as JSON bodies {"file_base64": ..., "commit": ...}
PYTHONPATH="$ROOT/api/tests" python3 - "$WORK" <<'PY' || { echo "inv71: FAIL — fixtures"; exit 1; }
import base64, json, os, sys
from xlsx_fixture import SURVEY_HEAD, Formula, make_xlsx, survey_row as r
w = sys.argv[1]
survey = [SURVEY_HEAD,
          r("geopoint", "location", "Location"),
          r("select_one condition", "condition", "Condition"),
          r("text", "why", "Why poor?", relevant="${condition} = 'poor'"),
          r("integer", "static", "Static"),
          r("integer", "residual", "Residual"),
          r("calculate", "drop", calculation="${static} - ${residual}"),
          r("note", "read_me", "Check the cap"),
          ["text", Formula("fromcache", '"fromformula"'), "Formula name"],
          r("begin repeat", "flushes", "Flushes"),
          r("integer", "minutes", "Minutes"),
          r("end repeat", "")]
choices = [["list_name", "name", "label"], ["condition", "good", "Good"], ["condition", "poor", "Poor"]]
form = make_xlsx({"survey": survey, "choices": choices, "settings": [["form_title"], ["inv71 form"]]})
def body(name, data, commit):
    with open(os.path.join(w, name), "w") as fh:
        json.dump({"file_base64": base64.b64encode(data).decode(), "commit": commit}, fh)
body("preview.json", form, False)
body("commit.json", form, True)
body("big.json", os.urandom(5 * 1024 * 1024 + 10), False)
bomb = "<worksheet><sheetData>" + " " * (10 * 1024 * 1024 + 10) + "</sheetData></worksheet>"
body("bomb.json", make_xlsx({"survey": [["type", "name"]]}, parts={"xl/worksheets/sheet1.xml": bomb}), False)
dtd = ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]>'
       '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>')
body("dtd.json", make_xlsx({"survey": [["type", "name"]]}, parts={"xl/worksheets/sheet1.xml": dtd}), False)
u16 = dtd.replace('version="1.0"', 'version="1.0" encoding="UTF-16"').encode("utf-16")
body("u16.json", make_xlsx({"survey": [["type", "name"]]}, parts={"xl/worksheets/sheet1.xml": u16}), False)
PY
DOOR="$API/layers/from-xlsform"
P="@$WORK/preview.json"

echo "inv71 leg 1 — who may import a form"
leg "anon import"        401 "$(code -X POST -H "$JSON" -d "$P" "$DOOR")"
leg "forged import"      401 "$(code -X POST -H "Authorization: Bearer $FORGED" -H "$JSON" -d "$P" "$DOOR")"
leg "viewer import"      403 "$(code -X POST -H "Authorization: Bearer $VW" -H "$JSON" -d "$P" "$DOOR")"
leg "data-editor import" 403 "$(code -X POST -H "Authorization: Bearer $ED" -H "$JSON" -d "$P" "$DOOR")"

echo "inv71 leg 2 — a preview makes nothing"
BEFORE="$(layers)"
R="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "$P" "$DOOR")"
leg "preview, not committed" "False" "$(printf '%s' "$R" | jget 'd["committed"]')"
leg "the note reported with its row number" "8 not_converted" \
  "$(printf '%s' "$R" | jget '" ".join(str(e[k]) for e in d["entries"] if e["name"]=="read_me" for k in ("row","outcome"))')"
leg "every unconverted row has a reason, what to do and a guide section" "yes" \
  "$(printf '%s' "$R" | jget '"yes" if all(e.get("reason") and e.get("instead") and e.get("guide") for e in d["entries"] if e["outcome"]!="converted") else "no"')"

echo "inv71 leg 3 — files refused before anything is made"
leg "a file over 5 MB"                 413 "$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "@$WORK/big.json" "$DOOR")"
leg "a sheet that unpacks past the cap" 422 "$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "@$WORK/bomb.json" "$DOOR")"
leg "a sheet with a DOCTYPE"           422 "$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "@$WORK/dtd.json" "$DOOR")"
leg "a DOCTYPE written in UTF-16"      422 "$(code -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "@$WORK/u16.json" "$DOOR")"
leg "no layer made by a preview or a refused file" "$BEFORE" "$(layers)"

echo "inv71 leg 4 — the import makes the layer, owned by the importer"
R="$(curl -sS -X POST -H "Authorization: Bearer $OWNER" -H "$JSON" -d "@$WORK/commit.json" "$DOOR")"
LID="$(printf '%s' "$R" | jget 'd.get("layerId","")')"
TIDS="$(printf '%s' "$R" | jget '" ".join(d.get("tableIds",[]))')"
case "$LID" in tal_*) echo "  PASS owner makes the layer ($LID, table $TIDS)" ;; *) echo "  FAIL owner makes the layer ($R)"; exit 1 ;; esac
F="$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$LID/custom-fields")"
DOMS="$(printf '%s' "$F" | jget '" ".join(sorted({f["domainId"] for f in d["fields"] if f.get("domainId")}))')"
leg "the fields" "condition,drop,fromcache,residual,static,why" \
  "$(printf '%s' "$F" | jget '",".join(sorted(f["fieldKey"] for f in d["fields"]))')"
leg "the picklist's name carries the list and the layer id" "Form list condition ($LID)" \
  "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/custom-domains/$DOMS" | jget 'd["name"]')"
leg "the calculation" "difference:static,residual" \
  "$(printf '%s' "$F" | jget '[f["calc"]["op"]+":"+",".join(f["calc"]["fields"]) for f in d["fields"] if f.get("calc")][0]')"
leg "the show-when rule" "condition=poor" \
  "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$LID/form" | jget 'd["formConfig"]["fields"]["why"]["visibleIf"]["field"]+"="+d["formConfig"]["fields"]["why"]["visibleIf"]["eq"]')"
leg "a relate to the repeat's table, keyed on the record id" "id>parent_id $TIDS" \
  "$(curl -sS -H "Authorization: Bearer $OWNER" "$API/layers/$LID/relates" | jget '" ".join(r["originFieldKey"]+">"+r["relatedFieldKey"]+" "+r["relatedTableId"] for r in (d if isinstance(d,list) else d.get("relates",[])))')"
VC="$(code -H "Authorization: Bearer $VW" "$API/layers/$LID/features")"
case "$VC" in 403|404) echo "  PASS the viewer cannot read the imported layer ($VC)" ;; *) echo "  FAIL the viewer reads the imported layer ($VC)"; fail=1 ;; esac

[ "$fail" = 0 ] && echo "inv71: PASS" || echo "inv71: FAIL"
exit $fail
