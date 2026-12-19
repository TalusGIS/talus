#!/usr/bin/env bash
# Invariant — a route that answers according to the ITEM refuses a caller with no standing on it.
#
# inv61 sweeps the route list for the callers who are refused whatever they ask for: no credential,
# or no role. This script sweeps the routes listed as `item` and `item-or-public`, where the answer
# depends on whose item it is. That can only be asked about an item that EXISTS: a made-up id
# answers "not found" to everyone. So it makes one private item of each kind it can, as a throwaway
# publisher, and then asks for every route on them as someone who has nothing to do with them.
#
#   fixtures  a private layer with one feature and one attachment, a view of that layer, a
#             standalone table, a web map, an outside-service item, a group, a pick-list with one
#             value, a small raster and a field project: made through the product's own doors by a
#             throwaway publisher, shared with nobody, deleted at the end.
#   [control] the owner can read each fixture -> 200. Without this a refusal could be a dead id.
#   [standing]      every item route on those kinds, as a SECOND PUBLISHER and as a viewer, who own
#                   nothing and have been given nothing -> 403, or 404 where every id in the request
#                   is a real fixture (the route hides the item). The publisher is the proof: it has
#                   every role short of administrator, so a refusal can only be about the item.
#   [anon-private]  every route that also serves the public, with no credential, on the same
#                   PRIVATE fixtures -> 401, 403 or 404
#   [listing]       every route that lists items and takes no id, as both of them and with no
#                   credential -> no fixture's id may be in the answer. That is only a refusal if
#                   the listing DOES show a fixture to its owner, so the owner is asked first; a
#                   listing that shows the fixtures to nobody (one that lists only what is
#                   published, say) has refused nobody in particular.
#   Talus+          where Talus+ is installed and licensed, the same for its story maps,
#                   dashboards and reports: one private item of each, made with the least the
#                   server's own description of its API allows, and every item route on them. The
#                   Talus+ route list is read out of the running api container. A few report
#                   routes answer "not found" to a caller with no credential; on the real report
#                   that is a refusal where the route is seen to tell callers apart ([anon]).
#                   A server without Talus+ is asked which modules it has, once, and nothing
#                   more is said or done.
#   [one spelling]  every fixture whose id is a UUID (a web map, a raster, a field project and,
#                   with Talus+, a story map, a dashboard and a report) is asked for with the id
#                   typed in capitals and again without its hyphens: the owner is served, the
#                   other publisher is refused. The id means the same item however it is typed.
#   [role]          the few routes that check the caller's role only after reading the body (the
#                   route list names them), as the viewer, with a body the route carries out ->
#                   403. The owner, who has the role, sends the same body first and must be
#                   served: otherwise a route with no gate at all could answer "not a valid body"
#                   and never be caught. inv61 sends every route a body no route accepts, so it
#                   cannot reach these.
#
# A route that takes a body checks the body before it looks at the caller, so a probe has to send a
# body the route ACCEPTS or it never reaches the gate. The script builds one for each route from the
# server's own description of its API (read from inside the api container; a server does not publish
# it): required fields only, and for each the least a route could act on (false, 0, nothing, an
# empty list), with this run's own fixtures where a field names an item or an account. A short
# hand-kept table covers the few bodies the description cannot express. If the description cannot
# be read, those routes are sent a bare string as before and read NOT PROVEN.
#
# How an answer is read:
#   PASS        as above
#   FAIL        a 2xx on a route with an id (the caller got in); a fixture's id in a listing; a
#               signed-in probe answered 401 (its token was rejected, so nothing was proven). One
#               exception, read from the body: the GeoServices doors refuse an edit with HTTP 200
#               and the error inside, which is a refusal and is read as one.
#   NOT PROVEN  the route answered before its gate could be seen: "422, not a valid body" where no
#               accepted body could be built; or a 404 on a request that still holds a made-up id,
#               in its path or its body, which says nothing about whose item it is; or a 404 that
#               the item's OWNER gets too for the same request (shown as "404="): the route says
#               "not found" to everyone, so it has refused nobody in particular; or a listing
#               that was not seen to show its OWNER a fixture, because the owner's answer names
#               none or the owner could not be asked (the code is shown with "=" after it); or a
#               [role] route whose body the owner was not served for (likewise). Listed by name;
#               never counted as a refusal, never a failure.
#   Routes on a kind of item this script cannot make (a job), or could not make on this server, are
#   not probed, and are counted and named as such.
#
# A write sent to a fixture as the wrong caller can, at worst, damage that fixture, which is this
# script's own; the control would then fail. (On the Talus+ report it could also start a render of
# that one-heading report, whose output the server's own housekeeping clears; the report has no
# delivery target, so nothing is sent anywhere.) A route that CREATES an item (a view, an
# outside-service item) and wrongly lets the caller through is a FAIL, and what it made is removed
# by the caller who made it; if that removal does not go through, the run says RESIDUE and names it. Needs the running stack + .env.
# bash 3.2-safe; jq-free.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv63: FAIL — cd"; exit 2; }
API="${API_BASE:-http://localhost:8000/api/v1}"
LIST="api/tests/route_inventory.py"
JSON='Content-Type: application/json'
NONCE="sweep-$$-$(date +%s)"

[ -f "$LIST" ] || { echo "inv63: SKIP — $LIST is not on this box, so there is no route list to sweep from"; exit 3; }
command -v python3 >/dev/null 2>&1 || { echo "inv63: SKIP — python3 is needed to read the route list"; exit 3; }

# shellcheck disable=SC1091
. scripts/verify-invariants/_sweep.sh
sw_init "$API" || { echo "inv63: FAIL — mktemp"; exit 2; }
ROUTES="$(mktemp "${TMPDIR:-/tmp}/sweep-items.XXXXXX")" || { echo "inv63: FAIL — mktemp"; exit 2; }
SCHEMA="$(mktemp "${TMPDIR:-/tmp}/sweep-schema.XXXXXX")" || { echo "inv63: FAIL — mktemp"; exit 2; }
BODIES="$(mktemp -d "${TMPDIR:-/tmp}/sweep-bodies.XXXXXX")" || { echo "inv63: FAIL — mktemp"; exit 2; }
PNG="$BODIES/sweep.png"
# The part that reads the route list and the server's description of its API. Kept as a file because
# it is run more than once: `create` for a body that makes an item, `rows` for the routes to probe.
GEN="$BODIES/gen.py"
cat > "$GEN" <<'PY'
import json, os, re, sys
from urllib.parse import urlencode
path, zero, schema_path, bodies, plus_path, plus_modules, mode = sys.argv[1:8]
def env(name): return os.environ.get("SWI_" + name, "")
layer, feature, objectid, wmap, ref, group, domain, value = (
    env(n) for n in ("LAYER", "FEATURE", "OBJECTID", "MAP", "REF", "GROUP", "DOMAIN", "VALUE"))
attach, esri_attach, view, owner_id, raster, project, table = (
    env(n) for n in ("ATTACH", "ESRI_ATTACH", "VIEW", "OWNER_ID", "RASTER", "PROJECT", "TABLE"))
story, dash, report = (env(n) for n in ("STORY", "DASH", "REPORT"))
ns = {}
exec(compile(open(path).read(), path, "exec"), ns)

# ---- ids in a path ----
REAL = {"layer_id": layer, "slot": layer, "source_id": layer, "item_id": layer,
        "fid": feature, "feature_id": feature, "map_id": wmap, "ref_id": ref, "group_id": group,
        "domain_id": domain}
for name, got in (("objectid", objectid), ("value_id", value), ("view_id", view), ("raster_id", raster),
                  ("project_id", project), ("table_id", table), ("story_id", story), ("dash_id", dash),
                  ("report_id", report)):
    if got: REAL[name] = got
FIXED = {"z": "0", "x": "0", "y": "0", "item_type": "layer"}          # not ids: no bearing on whose item it is
MADE_UP = {"objectid": "0", "field": "sweep", "schema": "sweep", "table": "sweep", "path": "sweep", "client_id": "sweep"}
NO_FIXTURE = {"job_id"}
# ...and a kind that could not be made on this server is not probed with a made-up id either
PLUS_IDS = ("story_id", "dash_id", "report_id")                      # the Talus+ kinds this script makes
NO_FIXTURE |= {name for name in ("view_id", "raster_id", "project_id", "table_id") + PLUS_IDS if name not in REAL}

# ---- ids in a body: a field that names an item or an account gets this run's own ----
# An account field gets the OWNER of the fixtures: if a route wrongly let the caller through,
# "give it to its owner" changes nothing.
BODY_REAL = {"layerid": layer, "sourcelayerid": layer, "itemid": layer, "mapid": wmap, "groupid": group,
             "domainid": domain, "refid": ref, "userid": owner_id, "newownerid": owner_id, "ownerid": owner_id}

def make(schema, defs, state, name=""):
    """A value the schema accepts: required fields only, and the least a route could act on."""
    if "$ref" in schema:
        return make(defs[schema["$ref"].rsplit("/", 1)[1]], defs, state, name)
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    for many in ("anyOf", "oneOf"):
        if many in schema:
            options = schema[many]
            if any(o.get("type") == "null" for o in options):
                return None
            return make(options[0], defs, state, name)
    if "allOf" in schema:
        return make(schema["allOf"][0], defs, state, name)
    kind = schema.get("type")
    if isinstance(kind, list):
        if "null" in kind:
            return None
        kind = kind[0]
    if kind == "object" or (kind is None and "properties" in schema):
        props = schema.get("properties", {})
        return {k: make(props.get(k, {}), defs, state, k) for k in schema.get("required", [])}
    if kind == "array":
        return [make(schema.get("items", {}), defs, state, name) for _ in range(schema.get("minItems", 0))]
    if kind == "boolean":
        return False
    if kind in ("integer", "number"):
        low = schema.get("minimum", 0)
        if "exclusiveMinimum" in schema: low = schema["exclusiveMinimum"] + 1
        top = schema.get("maximum", max(low, 0))
        least = min(max(low, 0), top)
        return int(least) if kind == "integer" else least
    if kind == "string":
        fmt, plain = schema.get("format"), re.sub(r"[^a-z]", "", name.lower())
        if BODY_REAL.get(plain):
            state["named"] = True
            return BODY_REAL[plain]
        # "a fixed prefix and N hex characters" (an id made in the browser): the prefix and N zeros
        shape = re.fullmatch(r"\^([A-Za-z0-9_#-]*)\[0-9a-f(?:A-F)?\]\{(\d+)\}\$", schema.get("pattern", ""))
        if shape:
            if plain == "id" or plain.endswith("id"):
                state["made_up"] = True
            return shape.group(1) + "0" * int(shape.group(2))
        if fmt == "uuid" or plain == "id" or plain.endswith("id"):
            state["made_up"] = True
            return zero if fmt == "uuid" else "sweep"
        if fmt == "date-time": return "2000-01-01T00:00:00Z"
        if fmt == "date": return "2000-01-01"
        if fmt in ("uri", "url"): return "https://example.invalid/sweep"
        text = "sweep" + "x" * max(0, schema.get("minLength", 0) - 5)
        return text[: schema.get("maxLength", len(text))]
    if kind == "null":
        return None
    return {}

# The few bodies and query values the description cannot express (a rule checked in code, not in
# the schema). A row that goes stale shows up as NOT PROVEN, never as a pass.
MAP_DEF = {"version": 1, "basemap": "light", "operationalLayers": [],
           "initialView": {"center": [-83.0, 42.3], "zoom": 10}}
HAND_BODY = {
    "PATCH /web-maps/{map_id}": {"title": "sweep", "definition": MAP_DEF},
    "POST /layers/{layer_id}/custom-fields": {"fieldKey": "sweep", "label": "sweep", "dataType": "text"},
    "PATCH /layers/{layer_id}/renderer": {"type": "simple", "symbol": {"color": "#1f77b4"}},
    "PUT /external-refs/{ref_id}": {"title": "sweep", "url": "https://example.invalid/sweep.geojson"},
    "POST /layer-views": {"sourceLayerId": layer, "displayName": "sweep view", "allowedColumns": ["notes"], "filters": []},
    "POST /external-refs": {"title": env("NONCE") + " probe", "url": "https://example.invalid/sweep.geojson", "externalKind": "geojson"},
    # a one-field schema the route parses and answers with a draft; it stores nothing
    "POST /custom-fields/preview-import": {"format": "csv", "csv_text": "field_key,label,data_type\nsweep,Sweep,text\n"},
}
HAND_QUERY = {"/layers/{layer_id}/stats": "?agg=count", "/layers/{layer_id}/export": "?format=geojson",
              "/items/{item_type}/{item_id}/metadata/download": "?format=qmd"}

spec, defs, ops = {}, {}, {}
try:
    spec = json.load(open(schema_path))
    defs, ops = spec.get("components", {}).get("schemas", {}), spec.get("paths", {})
except (OSError, ValueError):
    pass

def described(method, listed):
    plain = re.sub(r"\{([^}:]+):path\}", r"{\1}", listed)
    for candidate in ("/api/v1" + plain, plain):
        if candidate in ops and method.lower() in ops[candidate]:
            return ops[candidate][method.lower()]
    return None

# create <METHOD path>: the least body the server's description allows for a route that makes an
# item, with this run's name as its title. Used for the Talus+ fixtures.
if mode == "create":
    method, listed = sys.argv[8].split(" ", 1)
    op = described(method, listed) or {}
    schema = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
    if schema is None:
        sys.exit(1)
    body = make(schema, defs, {"made_up": False, "named": False})
    if isinstance(body, dict) and "title" in body:
        body["title"] = env("NONCE") + " " + listed.strip("/")
    json.dump(body, sys.stdout)
    sys.exit(0)

# the routes that check the caller's role only after they have read the body
role_late = set(ns.get("ROLE_CHECKED_IN_HANDLER", ()))

# every route to probe: the open-source list, then the Talus+ list's item routes on the kinds this
# script makes, for the modules that are licensed here
entries = [(key, word) for key, word in ns["ROUTES"].items()
           if word in ("item", "item-or-public") or key in role_late]
hides = set()
if plus_path != "-" and os.path.exists(plus_path):
    try:
        pns, found = {}, []
        exec(compile(open(plus_path).read(), plus_path, "exec"), pns)
        licensed = set(filter(None, plus_modules.split(",")))
        for key, (word, module) in pns["ROUTES"].items():
            ids = {n.split(":")[0] for n in re.findall(r"\{([^}]+)\}", key)}
            if module in licensed and word in ("item", "item-or-public") and ids & set(PLUS_IDS):
                found.append((key, word))
        entries += found
        hides = set(pns.get("ANSWERS_NOT_FOUND_TO_ANONYMOUS", ()))
    except Exception as exc:      # a list this script cannot read costs the Talus+ rows, not the sweep
        sys.stderr.write(f"  note: the Talus+ route list could not be read ({type(exc).__name__}); its item routes are not probed\n")

count = 0
for key, word in entries:
    methods, listed = key.split(" ", 1)
    names = [n.split(":")[0] for n in re.findall(r"\{([^}]+)\}", listed)]
    real = dict(REAL)
    # an attachment has two ids: the GeoServices doors number them, every other door uses the uuid
    got = esri_attach if "/FeatureServer/" in listed else attach
    if got: real["attachment_id"] = got
    if attach and "/esri" in listed: real["filename"] = "sweep.png"
    made_up = [n for n in names if n not in real and n not in FIXED]
    def put(m):
        n = m.group(1).split(":")[0]
        if n == "attachment_id" and "/FeatureServer/" in listed:
            return real.get(n) or "0"
        return real.get(n) or FIXED.get(n) or MADE_UP.get(n) or ("sweep.txt" if n == "filename" else zero)
    filled = re.sub(r"\{([^}]+)\}", put, listed)
    for method in methods.split("|"):
        if method == "HEAD":
            continue
        state, body_kind, body_file, query = {"made_up": False, "named": False}, "-", "-", "-"
        op = described(method, listed)
        body = None
        if f"{method} {listed}" in HAND_BODY:
            body, body_kind, state["named"] = HAND_BODY[f"{method} {listed}"], "json", True
        elif op is not None:
            content = op.get("requestBody", {}).get("content", {})
            if "application/json" in content:
                body, body_kind = make(content["application/json"].get("schema", {}), defs, state), "json"
            elif "multipart/form-data" in content:
                # a form: a file where one is required, otherwise the fields that are
                form = content["multipart/form-data"].get("schema", {})
                if "$ref" in form:
                    form = defs[form["$ref"].rsplit("/", 1)[1]]
                props, need = form.get("properties", {}), form.get("required", [])
                def is_file(v): return v.get("format") == "binary" or "contentMediaType" in v
                if not need or any(is_file(props.get(n, {})) for n in need):
                    body_kind = "file"
                else:
                    body, body_kind = {n: make(props.get(n, {}), defs, state, n) for n in need}, "form"
        if listed in HAND_QUERY:
            query = HAND_QUERY[listed]
        elif op is not None:
            need = {p["name"]: make(p.get("schema", {}), defs, state, p["name"])
                    for p in op.get("parameters", []) if p.get("in") == "query" and p.get("required")}
            if need: query = "?" + urlencode(need)
        if body_kind in ("json", "form"):
            count += 1
            body_file = os.path.join(bodies, f"{count}.{body_kind}")
            with open(body_file, "w") as f:
                if body_kind == "json":
                    json.dump(body, f)
                else:
                    f.write("".join(f"{k}={v}\n" for k, v in body.items()))
        if not names:
            if method == "GET": kind = "listing"
            elif listed.startswith("/esri"): kind = "post-listing"
            elif body_kind == "json" and state["named"]: kind = "create"
            else: kind = "listing"            # a write that names no fixture anywhere: not probed
        else:
            kind = "none" if (set(names) & NO_FIXTURE) else "item"
        if key in role_late:
            kind = "role"
        all_real = "no" if (made_up or state["made_up"]) else "yes"
        print("\t".join((word, method, listed, filled, kind, all_real, body_kind, body_file, query,
                         "hides" if key in hides else "-")))
PY
# gen <rows | create "METHOD path"> — run it with this run's own ids
gen() {
  SWI_LAYER="$LAYER" SWI_FEATURE="$FEATURE" SWI_OBJECTID="$OBJECTID" SWI_MAP="$MAP" SWI_REF="$REF" SWI_GROUP="$GROUP" \
  SWI_DOMAIN="$DOMAIN" SWI_VALUE="$VALUE" SWI_ATTACH="$ATTACH" SWI_ESRI_ATTACH="$ESRI_ATTACH" SWI_VIEW="$VIEW" \
  SWI_OWNER_ID="$OWNER_ID" SWI_RASTER="$RASTER" SWI_PROJECT="$PROJECT" SWI_TABLE="$TABLE" SWI_NONCE="$NONCE" \
  SWI_STORY="$STORY" SWI_DASH="$DASH" SWI_REPORT="$REPORT" \
  python3 "$GEN" "$LIST" "$SW_ZERO" "$SCHEMA" "$BODIES" "$PLUS_LIST" "$PLUS_MODULES" "$@"
}
jget() { python3 -c "import sys,json;d=json.load(sys.stdin);print($1)" 2>/dev/null; }

LAYER=""; FEATURE=""; OBJECTID=""; MAP=""; REF=""; GROUP=""; DOMAIN=""; VALUE=""; OWNER=""
ATTACH=""; ESRI_ATTACH=""; VIEW=""; RASTER=""; PROJECT=""; TABLE=""
STORY=""; DASH=""; REPORT=""; PLUS_LIST="-"; PLUS_MODULES=""
# remove <what> <path> — the owner deletes a fixture; anything but 2xx/404 is said loudly
remove() {
  [ -n "$2" ] || return 0
  _rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -X DELETE -H "Authorization: $OWNER" "$API$2")"
  case "$_rc" in 2*|404) : ;; *) echo "  RESIDUE: inv63 $1 not removed ($_rc) — $2"; TV_RESIDUE=1 ;; esac
}
# per the _principals.sh trap contract: declare leg_cleanup, never an own EXIT trap
leg_cleanup() {
  if [ -n "$OWNER" ]; then
    # the attachment first, by its own door: deleting a layer leaves its attachments' files for the
    # server's housekeeping to collect later, and this script should leave nothing for later
    [ -n "$ATTACH" ] && remove "attachment" "/layers/$LAYER/attachments/$ATTACH"
    [ -n "$VIEW" ] && remove "view" "/layer-views/$VIEW"
    [ -n "$RASTER" ] && remove "raster" "/rasters/$RASTER"
    [ -n "$PROJECT" ] && remove "field project" "/field-projects/$PROJECT"
    [ -n "$STORY" ] && remove "story map" "/story-maps/$STORY"
    [ -n "$DASH" ] && remove "dashboard" "/dashboards/$DASH"
    [ -n "$REPORT" ] && remove "report" "/reports/$REPORT"
    [ -n "$MAP" ] && remove "web map" "/web-maps/$MAP"
    [ -n "$REF" ] && remove "outside-service item" "/external-refs/$REF"
    [ -n "$GROUP" ] && remove "group" "/groups/$GROUP"
    [ -n "$TABLE" ] && remove "table" "/layers/$TABLE"
    [ -n "$LAYER" ] && remove "layer" "/layers/$LAYER"
    [ -n "$DOMAIN" ] && remove "pick-list" "/custom-domains/$DOMAIN"
  fi
  rm -f "$ROUTES" "$SCHEMA"; rm -rf "$BODIES"; sw_done
}

# shellcheck disable=SC1091
. scripts/verify-invariants/_principals.sh
tv_mint publisher || { echo "inv63: FAIL — no publisher token"; exit 1; }
OWNER="Bearer $TV_PUBLISHER_TOKEN"; OWNER_USER="$TV_PUBLISHER_USER"; OWNER_ID="$TV_PUBLISHER_ID"
# The stranger is a SECOND publisher: every role short of administrator, and nothing to do with the
# fixtures. A viewer alone would not do: a route could refuse a viewer for the role it lacks and
# still let any publisher in. Refused as a publisher, the only thing left to refuse on is the item.
tv_mint publisher || { echo "inv63: FAIL — no second publisher token"; exit 1; }
STRANGER="Bearer $TV_PUBLISHER_TOKEN"; STRANGER_USER="$TV_PUBLISHER_USER"
tv_mint viewer    || { echo "inv63: FAIL — no viewer token"; exit 1; }
VIEWER="Bearer $TV_VIEWER_TOKEN"
echo "inv63: item sweep = $API; fixtures owned by $OWNER_USER, probed as $STRANGER_USER (another publisher) and $TV_VIEWER_USER (a viewer), who own and are given nothing"
for who in publisher viewer; do
  case "$who" in publisher) tok="$STRANGER" ;; *) tok="$VIEWER" ;; esac
  rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -H "Authorization: $tok" "$API/me/layers")"
  [ "$rc" = "200" ] || { echo "inv63: FAIL — the probing $who's token is not accepted ($rc); its refusals would prove nothing"; exit 1; }
done
# one value read from the database, for the two ids the product's doors do not hand back
db_one() { docker compose exec -T postgres psql -U "${TV_PGUSER:-talus}" -d "${TV_PGDB:-talusgis}" -tAc "$1" < /dev/null 2>/dev/null | tr -d '[:space:]'; }

# ---- fixtures, through the product's own doors -------------------------------------------------
post() { curl -sS --max-time 30 -X POST -H "Authorization: $OWNER" -H "$JSON" -d "$2" "$API$1"; }
LAYER="$(post /layers '{"display_name":"'"$NONCE"' layer","geom_type":"point","working_srid":4326,"native_storage":false}' | jget 'd.get("layer_id","")')"
[ -n "$LAYER" ] || { echo "inv63: FAIL — could not create the fixture layer"; exit 1; }
feat="$(post "/layers/$LAYER/features" '{"lon":-82.5,"lat":27.3}')"
FEATURE="$(printf '%s' "$feat" | jget 'd.get("id","")')"
[ -n "$FEATURE" ] || { echo "inv63: FAIL — could not create the fixture feature ($(printf '%.160s' "$feat"))"; exit 1; }
MAP="$(post /web-maps '{"title":"'"$NONCE"' map","definition":{"version":1,"basemap":"light","operationalLayers":[],"initialView":{"center":[-83.0,42.3],"zoom":10}}}' | jget 'd.get("id","")')"
[ -n "$MAP" ] || { echo "inv63: FAIL — could not create the fixture web map"; exit 1; }
REF="$(post /external-refs '{"title":"'"$NONCE"' ref","url":"https://example.invalid/sweep.geojson","externalKind":"geojson"}' | jget 'd.get("id","")')"
[ -n "$REF" ] || { echo "inv63: FAIL — could not create the fixture outside-service item"; exit 1; }
GROUP="$(post /groups '{"name":"'"$NONCE"' group"}' | jget 'd.get("groupId") or d.get("group_id","")')"
[ -n "$GROUP" ] || { echo "inv63: FAIL — could not create the fixture group"; exit 1; }
dom="$(post /custom-domains '{"name":"'"$NONCE"' list","values":[{"code":"a","label":"A"}]}')"
DOMAIN="$(printf '%s' "$dom" | jget 'd.get("id","")')"
[ -n "$DOMAIN" ] || { echo "inv63: FAIL — could not create the fixture pick-list ($(printf '%.160s' "$dom"))"; exit 1; }
VALUE="$(curl -sS --max-time 30 -H "Authorization: $OWNER" "$API/custom-domains/$DOMAIN" | jget '(d.get("values") or [{}])[0].get("id","")')"

# The kinds below are extras: a server on which one cannot be made (attachments stored elsewhere and
# unreachable, say) still gets the rest of the sweep, and the routes that needed it read NOT PROVEN.
extras=""
# the feature's GeoServices number, which the feature door does not hand back
if printf '%s' "$LAYER" | grep -Eq '^tal_[0-9a-f]{8}$'; then
  OBJECTID="$(db_one "SELECT min(objectid) FROM assets.$LAYER")"
  printf '%s' "$OBJECTID" | grep -Eq '^[0-9]+$' || OBJECTID=""
fi
# an attachment: a 1x1 PNG on the feature
printf '%s' "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==" | base64 -d > "$PNG" 2>/dev/null || \
printf '%s' "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==" | base64 -D > "$PNG"
curl -sS -o /dev/null --max-time 30 -X PUT -H "Authorization: $OWNER" -H "$JSON" -d '{"attachmentsEnabled":true}' "$API/layers/$LAYER/attachments-enabled"
ATTACH="$(curl -sS --max-time 30 -X POST -H "Authorization: $OWNER" -F "file=@$PNG;type=image/png;filename=sweep.png" \
  "$API/layers/$LAYER/features/$FEATURE/attachments" | jget 'd.get("id") or d.get("attachmentId") or d.get("attachment_id","")')"
if printf '%s' "$ATTACH" | grep -Eq '^[0-9a-fA-F-]{36}$'; then
  ESRI_ATTACH="$(db_one "SELECT esri_id FROM media.attachments WHERE id = '$ATTACH'")"
  printf '%s' "$ESRI_ATTACH" | grep -Eq '^[0-9]+$' || ESRI_ATTACH=""
  extras="$extras, one attachment"
else
  ATTACH=""; echo "  note: no attachment could be made on this server; the routes that need one will read NOT PROVEN"
fi
# a view of the layer
VIEW="$(post /layer-views '{"sourceLayerId":"'"$LAYER"'","displayName":"'"$NONCE"' view","allowedColumns":["notes"],"filters":[]}' | jget 'd.get("layer_id","")')"
if [ -n "$VIEW" ]; then extras="$extras, a view of it"; else echo "  note: no view could be made on this server; its routes are not probed"; fi
# a standalone table, for the route that takes a table's id and says "not a table" to anything else
TABLE="$(post /layers '{"display_name":"'"$NONCE"' table","geom_type":"none","working_srid":4326,"native_storage":false}' | jget 'd.get("layer_id","")')"
[ -n "$TABLE" ] || echo "  note: no table could be made on this server; the route that needs one is not probed"
# a raster: a small real GeoTIFF made by the api image's own library (no binary is kept in the repo).
# It comes back as one base64 line behind a marker, so anything else the container prints is ignored.
more=""
docker compose exec -T api python - > "$BODIES/tif.out" 2>/dev/null <<'PY'
import base64, sys
import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
w = h = 64
data = (np.arange(w * h) % 251).astype("uint8").reshape(1, h, w)
with MemoryFile() as mem:
    with mem.open(driver="GTiff", width=w, height=h, count=1, dtype="uint8", crs="EPSG:4326",
                  transform=from_bounds(-82.60, 27.20, -82.40, 27.40, w, h)) as dst:
        dst.write(data)
    sys.stdout.write("TIF:" + base64.b64encode(mem.read()).decode() + "\n")
PY
python3 - "$BODIES/tif.out" "$BODIES/sweep.tif" 2>/dev/null <<'PY'
import base64, sys
for line in open(sys.argv[1], errors="replace"):
    if line.startswith("TIF:"):
        open(sys.argv[2], "wb").write(base64.b64decode(line[4:].strip()))
PY
if [ -s "$BODIES/sweep.tif" ]; then
  RASTER="$(curl -sS --max-time 120 -X POST -H "Authorization: $OWNER" --data-binary "@$BODIES/sweep.tif" "$API/rasters?title=$NONCE-raster" | jget 'd.get("id","")')"
fi
if [ -n "$RASTER" ]; then more="$more, raster"; else echo "  note: no raster could be made on this server; its routes are not probed"; fi
# a field project: the smallest genuine project file (a zip holding one project document)
python3 - "$BODIES/sweep.qgz" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as z:
    z.writestr("project.qgs", '<qgis projectname="sweep" version="3.44"><projectlayers/></qgis>')
PY
PROJECT="$(curl -sS --max-time 60 -X POST -H "Authorization: $OWNER" --data-binary "@$BODIES/sweep.qgz" "$API/field-projects?title=$NONCE-project" | jget 'd.get("id","")')"
if [ -n "$PROJECT" ]; then more="$more, field project"; else echo "  note: no field project could be made on this server; its routes are not probed"; fi
[ -n "$TABLE" ] && more="$more, table"
echo "  fixtures: layer $LAYER (one feature$extras), web map, outside-service item, group, pick-list$more"

# ---- [control] the owner can read each one, so a refusal below is not a dead id ----------------
controls="/layers/$LAYER/columns /layers/$LAYER/features/$FEATURE /web-maps/$MAP /external-refs/$REF /groups/$GROUP /custom-domains/$DOMAIN"
[ -n "$ATTACH" ] && controls="$controls /layers/$LAYER/attachments/$ATTACH"
[ -n "$VIEW" ] && controls="$controls /layers/$VIEW/columns"
[ -n "$TABLE" ] && controls="$controls /layers/$TABLE/columns"
[ -n "$RASTER" ] && controls="$controls /rasters/$RASTER"
[ -n "$PROJECT" ] && controls="$controls /field-projects/$PROJECT"
for c in $controls; do
  rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -H "Authorization: $OWNER" "$API$c")"
  [ "$rc" = "200" ] || { echo "inv63: FAIL — the owner cannot read its own fixture ($rc, $c); its refusals would prove nothing"; exit 1; }
done
echo "  [control] the owner reads each fixture -> 200"

# ---- the server's own description of its API, read from inside the api container ---------------
docker compose exec -T api python -c '
import json, sys
from app.main import app
sys.stdout.write("\nOPENAPI " + json.dumps(app.openapi()) + "\n")
' < /dev/null 2>/dev/null | grep '^OPENAPI ' | cut -c9- > "$SCHEMA"
[ -s "$SCHEMA" ] || echo "  note: the server's description of its API could not be read; a route that needs a body is sent a bare string and will read NOT PROVEN"

# ---- Talus+, where it is installed and licensed: a story map, a dashboard and a report ----------
# What is installed and what is licensed are read the way inv62 reads them. A module that is installed
# and not licensed answers as if it were not there, which is inv62's to check, not this script's.
plus_env="$(docker compose exec -T api sh -c 'printf "ENV|%s" "${TALUS_EXTRA_MODULES:-}"' < /dev/null 2>/dev/null)"
plus_lic=""
case "$plus_env" in *paid.*)
  plus_lic="$(docker compose exec -T api python -c '
from app.entitlement_runtime import current_status
s = current_status()
print("LIC " + ("1" if s.signed_and_valid else "0") + " ," + ",".join(sorted(s.modules)) + ",")
' < /dev/null 2>/dev/null | tail -1)" ;;
esac
for m in story_maps dashboards reports; do
  case ",$(printf '%s' "${plus_env#ENV|}" | tr -d ' ')," in *",paid.$m,"*) : ;; *) continue ;; esac
  case "$plus_lic" in "LIC 1 "*",$m,"*) PLUS_MODULES="$PLUS_MODULES$m," ;; esac
done
if [ -n "$PLUS_MODULES" ]; then
  docker compose exec -T api cat /app/paid/tests/route_inventory_paid.py > "$BODIES/plus_list.py" < /dev/null 2>/dev/null
  if [ -s "$BODIES/plus_list.py" ] && [ -s "$SCHEMA" ]; then
    PLUS_LIST="$BODIES/plus_list.py"
  else
    echo "  note: Talus+ is licensed here but its route list or the server's description could not be read; its item routes are not probed"
    PLUS_MODULES=""
  fi
fi
# make_plus <door> — the owner makes one item with the least body the description allows; prints its id
make_plus() {
  gen create "POST $1" > "$BODIES/create.json" 2>/dev/null || return 0
  [ -s "$BODIES/create.json" ] || return 0
  curl -sS --max-time 30 -X POST -H "Authorization: $OWNER" -H "$JSON" --data-binary "@$BODIES/create.json" "$API$1" | jget 'd.get("id","")'
}
if [ -n "$PLUS_MODULES" ]; then
  plus=""
  case ",$PLUS_MODULES" in *,story_maps,*) STORY="$(make_plus /story-maps)"; if [ -n "$STORY" ]; then plus="$plus, story map"; else echo "  note: no story map could be made on this server; its routes are not probed"; fi ;; esac
  case ",$PLUS_MODULES" in *,dashboards,*) DASH="$(make_plus /dashboards)"; if [ -n "$DASH" ]; then plus="$plus, dashboard"; else echo "  note: no dashboard could be made on this server; its routes are not probed"; fi ;; esac
  case ",$PLUS_MODULES" in *,reports,*) REPORT="$(make_plus /reports)"; if [ -n "$REPORT" ]; then plus="$plus, report"; else echo "  note: no report could be made on this server; its routes are not probed"; fi ;; esac
  echo "  Talus+ fixtures (licensed: ${PLUS_MODULES%,})${plus:-: none}"
  for c in ${STORY:+/story-maps/$STORY} ${DASH:+/dashboards/$DASH} ${REPORT:+/reports/$REPORT}; do
    rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -H "Authorization: $OWNER" "$API$c")"
    [ "$rc" = "200" ] || { echo "inv63: FAIL — the owner cannot read its own fixture ($rc, $c); its refusals would prove nothing"; exit 1; }
  done
fi

# ---- the routes, with the fixtures' ids put where the list has an id ----------------------------
# word, METHOD, path as listed, path with ids, kind, real, body kind, body file, query, hides
#   kind       item | listing | create (no id in the path; the body names a fixture) | post-listing
#              (a GeoServices listing asked for by POST) | role (the role is checked after the body
#              is read) | none (no fixture of that kind yet)
#   real       yes when every id in the path AND in the body is a real fixture
#   body kind  json (the file holds it) | form (the file holds name=value lines) | file (a multipart
#              upload) | -
#   hides      `hides` for a Talus+ route that answers "not found" to a caller with no credential
gen rows > "$ROUTES"
total="$(wc -l < "$ROUTES" | tr -d ' ')"
[ "$total" -gt 100 ] || { echo "inv63: FAIL — the route list gave only $total item routes; refusing to call that a sweep"; exit 1; }

# tally <leg> <who> <METHOD> <listed> <verdict> — count it, print a FAIL, log every probe
tally() {
  case "$5" in
    PASS) SW_PASS=$((SW_PASS + 1)) ;;
    FAIL) SW_FAIL=$((SW_FAIL + 1)); echo "  FAIL        $SW_CODE  $2 $3 $4 — $(head -c 160 "$SW_BODY" 2>/dev/null)" ;;
    *)    SW_UNPROVEN=$((SW_UNPROVEN + 1)) ;;
  esac
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "$5" "$SW_CODE" >> "$SW_LOG"
}
# prepare <METHOD> <listed path> <body kind> <body file> <query> — what the next sw_send carries.
# The GeoServices edit doors read a form, which the server's description does not cover: a short
# table. A row that goes stale shows up as NOT PROVEN, never as a pass.
NL='
'
EDITS="[{\"attributes\":{\"OBJECTID\":${OBJECTID:-1}}}]"
prepare() {
  SW_QUERY=""; SW_FORM=""; SW_JSON=""; SW_UPLOAD=""
  [ "$5" = "-" ] || SW_QUERY="$5"
  case "$3" in
    json) SW_JSON="$(cat "$4" 2>/dev/null)" ;;
    form) SW_FORM="$(cat "$4" 2>/dev/null)" ;;
    file) SW_UPLOAD="$PNG" ;;
  esac
  [ "$1" = POST ] || return 0
  case "$2" in
    */FeatureServer/0/applyEdits)        SW_FORM="f=json${NL}updates=$EDITS" ;;
    */FeatureServer/applyEdits)          SW_FORM="f=json${NL}edits=[{\"id\":0,\"updates\":$EDITS}]" ;;
    */addFeatures|*/updateFeatures)      SW_FORM="f=json${NL}features=$EDITS" ;;
    */deleteFeatures)                    SW_FORM="f=json${NL}objectIds=${OBJECTID:-1}" ;;
    */deleteAttachments)                 SW_FORM="f=json${NL}attachmentIds=${ESRI_ATTACH:-1}" ;;
  esac
}
# The GeoServices doors answer a refused edit with HTTP 200 and the refusal INSIDE the body (their
# clients show a per-edit error and ignore an HTTP error). So on those paths a 200 is a refusal when
# the body carries an error code of 401, 403, 498 or 499 and reports no success.
esri_refusal() { # <listed path>
  case "$1" in /esri*|/esri-auth*) : ;; *) return 1 ;; esac
  grep -Eq '"code" *: *(401|403|498|499)' "$SW_BODY" 2>/dev/null || return 1
  grep -Eq '"success" *: *true' "$SW_BODY" 2>/dev/null && return 1
  return 0
}
# refused <code> <real: yes|no> <signed-in: yes|no> <listed path> — the verdict for a probe that must be refused
refused() {
  [ "$1" = 200 ] && esri_refusal "${4:-}" && { echo PASS; return; }
  case "$1" in
    403) echo PASS; return ;;
    401) if [ "$3" = yes ]; then echo FAIL; else echo PASS; fi; return ;;
    404) if [ "$2" = yes ]; then echo PASS; else echo NOT_PROVEN; fi; return ;;
    2??|000) echo FAIL; return ;;
  esac
  echo NOT_PROVEN
}
# owner_is_served <METHOD> <path with ids> <leg> — "not found" is a refusal only if the item's OWNER,
# asking the very same thing, is NOT told "not found": a route that says it to everyone (a dataset
# that is not published, say) has refused nobody in particular. Asked only for a read; the owner
# asking for a write would carry it out. The GeoServices doors take their reads by POST as well.
# Leaves SW_CODE as the stranger's answer.
owner_is_served() {
  case "$1" in
    GET) : ;;
    POST) [ "$3" = anon-private ] || return 1; case "$2" in /esri/*) : ;; *) return 1 ;; esac ;;
    *) return 1 ;;
  esac
  _theirs="$SW_CODE"; sw_send "$1" "$2" "$OWNER"; _own="$SW_CODE"; SW_CODE="$_theirs"
  case "$_own" in 2??|3??) return 0 ;; esac
  return 1
}
# judged <leg> <METHOD> <path with ids> <real> <signed-in> <listed> — the verdict, with a 404 held to
# the owner's answer. A 404 the owner gets too is logged as "404=" and read NOT PROVEN.
judged() {
  VERDICT="$(refused "$SW_CODE" "$4" "$5" "$6")"
  if [ "$SW_CODE" = 404 ] && [ "$VERDICT" = PASS ]; then
    owner_is_served "$2" "$3" "$1" || { VERDICT=NOT_PROVEN; SW_CODE="404="; }
  fi
}
# hidden <METHOD> <path with ids> <real> <listed> — the verdict for a caller with NO credential on a
# route that hides its item from such a caller. "Not found" is a refusal only where the route is
# seen to tell callers apart: for a read, the owner asking the same is served; for a write, which
# the owner asking would carry out, the other publisher asking the very same was told 403 and not
# "not found". Otherwise the 404 is logged as "404=" and read NOT PROVEN.
hidden() {
  VERDICT="$(refused "$SW_CODE" "$3" no "$4")"
  if [ "$SW_CODE" = 404 ] && [ "$VERDICT" = PASS ]; then
    if [ "$1" = GET ]; then
      owner_is_served GET "$2" anon || { VERDICT=NOT_PROVEN; SW_CODE="404="; }
    else
      _theirs="$(awk -F'\t' -v m="$1" -v p="$4" '$1 == "standing" && $2 == "publisher" && $3 == m && $4 == p { c = $6 } END { print c }' "$SW_LOG")"
      [ "$_theirs" = 403 ] || { VERDICT=NOT_PROVEN; SW_CODE="404="; }
    fi
  fi
}
# leaks — true when the body just received names a fixture
leaks() {
  for _id in "$LAYER" "$MAP" "$REF" "$GROUP" "$VIEW" "$RASTER" "$PROJECT" "$TABLE" "$STORY" "$DASH" "$REPORT"; do
    [ -n "$_id" ] || continue
    grep -q -- "$_id" "$SW_BODY" 2>/dev/null && return 0
  done
  return 1
}
# SHOWN holds, one to a line, every listing that answered the fixtures' OWNER with a fixture named.
SHOWN="$BODIES/shown.txt"; : > "$SHOWN"
# listing_verdict <METHOD> <listed path> <signed-in: yes|no> — the verdict for a listing just received
# by someone who must not be shown a fixture. An answer that names none counts only where the
# owner's answer was seen to name one; where it was not (it named none, or the owner could not be
# asked), the code is logged with "=" after it and the verdict is NOT PROVEN. A 403 is a refusal whatever the owner sees, and so is a 401 to a caller with no
# credential; a 401 to a signed-in caller means its token was rejected, which proves nothing.
listing_verdict() {
  if leaks; then VERDICT=FAIL; return; fi
  case "$SW_CODE" in
    403) VERDICT=PASS ;;
    401) if [ "$3" = yes ]; then VERDICT=FAIL; else VERDICT=PASS; fi ;;
    2??|404) if grep -qxF -- "$1 $2" "$SHOWN" 2>/dev/null; then VERDICT=PASS; else VERDICT=NOT_PROVEN; SW_CODE="$SW_CODE="; fi ;;
    *) VERDICT=NOT_PROVEN ;;
  esac
}
# undo_create <listed path> <authorization> — a create that had to be refused got through. Remove
# what it made, as the caller who made it. If the answer names nothing to remove, or the removal is
# not carried out, say RESIDUE and name it: the run must not end clean with something left behind.
undo_create() {
  case "$SW_CODE" in 2??) : ;; *) return 0 ;; esac
  case "$1" in
    /layer-views)   _door="/layer-views";   _made="$(jget 'd.get("layer_id","")' < "$SW_BODY")" ;;
    /external-refs) _door="/external-refs"; _made="$(jget 'd.get("id","")' < "$SW_BODY")" ;;
    /custom-fields/preview-import) return 0 ;;   # reads a file and answers with a draft; it stores nothing
    *) echo "  RESIDUE: inv63 does not know how to remove what $1 made"; TV_RESIDUE=1; return 0 ;;
  esac
  if [ -z "$_made" ]; then
    echo "  RESIDUE: inv63 $1 answered $SW_CODE and named nothing to remove"; TV_RESIDUE=1; return 0
  fi
  _rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -X DELETE -H "Authorization: $2" "$API$_door/$_made")"
  case "$_rc" in 2*|404) : ;; *) echo "  RESIDUE: inv63 could not remove what $1 made ($_rc) — $_door/$_made"; TV_RESIDUE=1 ;; esac
}

# ---- [one spelling] an id typed another way is the same item, to its owner and to anyone else ----
echo "  [one spelling] each fixture whose id is a UUID, asked for in capitals and without hyphens: the owner is served, the other publisher refused"
spelled() { # <path as listed> <path with the id typed another way>
  SW_QUERY=""; SW_FORM=""; SW_JSON=""; SW_UPLOAD=""
  sw_send GET "$2" "$OWNER"
  case "$SW_CODE" in 200) VERDICT=PASS ;; 429|000|5??) VERDICT=NOT_PROVEN ;; *) VERDICT=FAIL ;; esac
  tally spelling owner GET "$1" "$VERDICT"
  sw_send GET "$2" "$STRANGER"
  VERDICT="$(refused "$SW_CODE" yes yes "$1")"
  tally spelling publisher GET "$1" "$VERDICT"
}
caps() { printf '%s' "$1" | tr 'a-f' 'A-F'; }
bare() { printf '%s' "$1" | tr -d '-'; }
both_ways() { # <path as listed> <the path up to the id> <the id, empty when this run has no such fixture>
  [ -n "$3" ] || return 0
  spelled "$1" "$2$(caps "$3")"
  spelled "$1" "$2$(bare "$3")"
}
both_ways "/web-maps/{map_id}" "/web-maps/" "$MAP"
both_ways "/rasters/{raster_id}" "/rasters/" "$RASTER"
both_ways "/field-projects/{project_id}" "/field-projects/" "$PROJECT"
both_ways "/story-maps/{story_id}" "/story-maps/" "$STORY"
both_ways "/dashboards/{dash_id}" "/dashboards/" "$DASH"
both_ways "/reports/{report_id}" "/reports/" "$REPORT"

TAB="$(printf '\t')"; NOFIX=0
echo "  [standing] the other publisher and the viewer, on every item route; [listing] the owner first, then both; [role] the viewer"
while IFS="$TAB" read -r word method listed filled kind real bkind bfile query hides; do
  if [ "$kind" = none ]; then
    NOFIX=$((NOFIX + 1)); printf '%s\t%s\t%s\t%s\t%s\t%s\n' standing publisher "$method" "$listed" NO_FIXTURE - >> "$SW_LOG"; continue
  fi
  if [ "$kind" = role ]; then
    # The owner, who has the role, first: served means the route carries this body out, so a route
    # that let the viewer through would answer 2xx and be caught. What the owner made is removed.
    prepare "$method" "$listed" "$bkind" "$bfile" "$query"; sw_send "$method" "$filled" "$OWNER"
    _served="$SW_CODE"; undo_create "$listed" "$OWNER"
    # ...then a signed-in caller without the role, sending the same body
    prepare "$method" "$listed" "$bkind" "$bfile" "$query"; sw_send "$method" "$filled" "$VIEWER"
    undo_create "$listed" "$VIEWER"
    case "$SW_CODE" in 403) VERDICT=PASS ;; 2??|000|401) VERDICT=FAIL ;; *) VERDICT=NOT_PROVEN ;; esac
    if [ "$VERDICT" = PASS ]; then
      case "$_served" in 2??) : ;; *) VERDICT=NOT_PROVEN; SW_CODE="$SW_CODE=" ;; esac
    fi
    tally role viewer "$method" "$listed" "$VERDICT"; continue
  fi
  # a listing: what does its OWNER get? Only a listing that shows the owner a fixture can be said to
  # have kept it from anyone else.
  case "$kind:$method" in
    listing:GET|post-listing:*)
      SW_QUERY=""; SW_FORM=""; SW_JSON=""; SW_UPLOAD=""; [ "$kind" = post-listing ] && SW_FORM="f=json"
      sw_send "$method" "$filled" "$OWNER"
      case "$SW_CODE" in 2??) leaks && printf '%s %s\n' "$method" "$listed" >> "$SHOWN" ;; esac ;;
  esac
  for who in publisher viewer; do
    case "$who" in publisher) tok="$STRANGER" ;; *) tok="$VIEWER" ;; esac
    case "$kind" in
      item|create)
        prepare "$method" "$listed" "$bkind" "$bfile" "$query"; sw_send "$method" "$filled" "$tok"
        [ "$kind" = create ] && undo_create "$listed" "$tok"
        judged standing "$method" "$filled" "$real" yes "$listed"
        tally standing "$who" "$method" "$listed" "$VERDICT" ;;
      listing|post-listing)
        # a write with no id in its path, and no fixture named in a body this sweep can build
        if [ "$kind" = listing ] && [ "$method" != GET ]; then SW_CODE="-"; tally standing "$who" "$method" "$listed" NOT_PROVEN; continue; fi
        SW_QUERY=""; SW_FORM=""; SW_JSON=""; SW_UPLOAD=""; [ "$kind" = post-listing ] && SW_FORM="f=json"
        sw_send "$method" "$filled" "$tok"
        listing_verdict "$method" "$listed" yes; tally listing "$who" "$method" "$listed" "$VERDICT" ;;
    esac
  done
done < "$ROUTES"

plus_leg=""; [ -n "$PLUS_MODULES" ] && plus_leg="; [anon] no credential, on the Talus+ routes that hide"
echo "  [anon-private] no credential, on every route that also serves the public; [listing] no credential$plus_leg (paced)"
while IFS="$TAB" read -r word method listed filled kind real bkind bfile query hides; do
  if [ "$kind:$word:$hides" = "item:item:hides" ]; then
    sleep "$SW_ANON_PAUSE"; prepare "$method" "$listed" "$bkind" "$bfile" "$query"; sw_send "$method" "$filled"
    hidden "$method" "$filled" "$real" "$listed"
    tally anon anonymous "$method" "$listed" "$VERDICT"; continue
  fi
  case "$kind:$word" in
    item:item-or-public) sleep "$SW_ANON_PAUSE"; prepare "$method" "$listed" "$bkind" "$bfile" "$query"; sw_send "$method" "$filled"
          judged anon-private "$method" "$filled" "$real" no "$listed"
          tally anon-private anonymous "$method" "$listed" "$VERDICT" ;;
    listing:*|post-listing:*)
      [ "$kind" = listing ] && [ "$method" != GET ] && continue
      sleep "$SW_ANON_PAUSE"; SW_QUERY=""; SW_FORM=""; SW_JSON=""; SW_UPLOAD=""; [ "$kind" = post-listing ] && SW_FORM="f=json"
      sw_send "$method" "$filled"
      listing_verdict "$method" "$listed" no; tally listing anonymous "$method" "$listed" "$VERDICT" ;;
  esac
done < "$ROUTES"

# ---- the fixtures must have survived: a write that got through would show here -----------------
survivors="/layers/$LAYER/features/$FEATURE /web-maps/$MAP /external-refs/$REF /groups/$GROUP /custom-domains/$DOMAIN"
[ -n "$ATTACH" ] && survivors="$survivors /layers/$LAYER/attachments/$ATTACH"
[ -n "$VIEW" ] && survivors="$survivors /layers/$VIEW/columns"
[ -n "$TABLE" ] && survivors="$survivors /layers/$TABLE/columns"
[ -n "$RASTER" ] && survivors="$survivors /rasters/$RASTER"
[ -n "$PROJECT" ] && survivors="$survivors /field-projects/$PROJECT"
[ -n "$STORY" ] && survivors="$survivors /story-maps/$STORY"
[ -n "$DASH" ] && survivors="$survivors /dashboards/$DASH"
[ -n "$REPORT" ] && survivors="$survivors /reports/$REPORT"
for c in $survivors; do
  rc="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -H "Authorization: $OWNER" "$API$c")"
  [ "$rc" = "200" ] || { echo "  FAIL        $rc  the owner's fixture did not survive the sweep ($c): a probe that must be refused changed it"; SW_FAIL=$((SW_FAIL + 1)); }
done
echo "  [control] every fixture is still there, read by its owner"

[ "$NOFIX" -gt 0 ] && echo "  not probed: $NOFIX routes on a kind of item this script does not make (a job), or could not make on this server"
sw_report inv63
# A healthy server gives about 97 in 100. These routes refuse inside their own code, so where the server's
# description of its API could not be read (above) about one in five answers before its gate is reached.
ENOUGH=90; [ -s "$SCHEMA" ] || ENOUGH=70
if [ "$SW_FAIL" -eq 0 ] && sw_enough inv63 "$ENOUGH"; then echo "inv63: PASS"; exit 0; fi
echo "inv63: FAIL"; exit 1
