#!/usr/bin/env bash
# create-initial-admin.sh — the CLEAN install's first login (decision-deployment-appliance.md
# §5.2): one admin user with a GENERATED policy-compliant password, printed once.
#
# What it ensures, idempotently (mirrors bootstrap-7b's detect-and-skip discipline):
#   1. The four talus-* realm roles. On a clean install NOTHING else creates them — the
#      shipped realm template carries no roles (they were always bootstrap-created), and
#      without them Admin -> Users onboarding (Talus 27) cannot assign a role.
#   2. The admin user (default username: admin; ADMIN_USERNAME overrides) with a generated
#      password satisfying the realm policy (length(12) + upper + lower + digit).
#      ★ If the user already EXISTS its password is left UNCHANGED — re-running an installer
#      must never silently rotate the admin credential (unlike the dev bootstrap, which
#      resets dev throwaways by design).
#   3. The talus-admin realm-role mapping (realm-role-only admin — no OpenFGA tuple, the
#      same shape as the dev admin-test login).
#   4. The platform.users row (api/app/auth.py 401s a sub with no row).
#   ★ Steps 2 to 4 are a FIRST install's: they run only while nobody is on the server's list of
#     people (a first install that stopped part way is one too, since the row is the last thing
#     written). This script runs again at every upgrade, and by then the list is the
#     organization's own: an administrator account it has removed must not come back by itself,
#     with a working password and the removed person's email, and one it has demoted must not be
#     given its role back. So from then on nothing is made or changed, the run says what it
#     found, and it ends well, because an upgrade is not to fail over it.
#   ★ TALUS_RESTORE_ADMIN_ROLE=1 does it all the same, on purpose: it gives the role back to an
#     account that lost it, and makes the account where there is none. ADMIN_USERNAME given with
#     it makes one under another name, for a server where that of .env cannot be used: after a
#     restore the list of people can name an `admin` whose sign-in account is gone.
#   ★ If nobody is found who can sign in as an administrator, the run says that and what to run.
#
# The password is printed ONCE, to stdout, at the very end — nothing else writes it anywhere.
#
# Guided setup (decision-first-run-setup.md §12, w1) supplies the identity instead:
#   ADMIN_USERNAME / ADMIN_EMAIL / ADMIN_DISPLAY_NAME   from .env (talus-setup wrote them)
#   TALUS_ADMIN_PASSWORD                                from the ENVIRONMENT only, never .env
# A supplied password is checked against the realm policy here (this is the gate; the caller's
# check is a courtesy), is never printed, and — like a generated one — never replaces the
# password of a user that already exists. Typed values reach JSON through jq and SQL through
# psql variables, never by pasting strings: a name can be O'Brien.
#
# bash 3.2-safe. Requires: curl, jq, a healthy Keycloak + postgres (install.sh sequences this).

set -euo pipefail
cd "$(dirname "$0")/.."
ASKED_USERNAME="${ADMIN_USERNAME:-}"; ASKED_EMAIL="${ADMIN_EMAIL:-}"; ASKED_NAME="${ADMIN_DISPLAY_NAME:-}"
# shellcheck disable=SC1091
. ./.env
ASKED="${TALUS_RESTORE_ADMIN_ROLE:-0}"
# A name given with the command is another account than the one .env describes, so none of .env's is used for it.
if [ "$ASKED" = "1" ] && [ -n "$ASKED_USERNAME" ]; then
  ADMIN_USERNAME="$ASKED_USERNAME"; ADMIN_EMAIL="$ASKED_EMAIL"; ADMIN_DISPLAY_NAME="$ASKED_NAME"
fi

command -v jq >/dev/null   || { echo "FAIL: jq not found on host"; exit 1; }
command -v curl >/dev/null || { echo "FAIL: curl not found on host"; exit 1; }

KC="${KC_ADMIN_URL:-http://localhost:${KEYCLOAK_PORT:-8080}}"
REALM="talus"
ADMIN_USERNAME="${ADMIN_USERNAME:-admin}"
ADMIN_EMAIL="${ADMIN_EMAIL:-${ADMIN_USERNAME}@talus.local.invalid}"
ADMIN_DISPLAY_NAME="${ADMIN_DISPLAY_NAME:-Talus Administrator}"
SUPPLIED_PW="${TALUS_ADMIN_PASSWORD:-}"
# First/last for the Keycloak console only, split the way the api does (keycloak_admin.create_user);
# platform.users.display_name is the label the portal renders.
ADMIN_FIRST="${ADMIN_DISPLAY_NAME%% *}"
ADMIN_LAST=""
case "$ADMIN_DISPLAY_NAME" in *" "*) ADMIN_LAST="${ADMIN_DISPLAY_NAME#* }" ;; esac
# A one-word name leaves the last name empty. That is fine: install.sh has already made the last
# name optional in the realm (scripts/sync-user-profile.sh, decision-one-word-names.md).

# The realm policy: length(12) + upper + lower + digit + notUsername + notEmail.
policy_ok() {
  [ "${#1}" -ge 12 ] || { echo "at least 12 characters are needed"; return 1; }
  case "$1" in *[[:upper:]]*) : ;; *) echo "an upper-case letter is needed"; return 1 ;; esac
  case "$1" in *[[:lower:]]*) : ;; *) echo "a lower-case letter is needed"; return 1 ;; esac
  case "$1" in *[[:digit:]]*) : ;; *) echo "a digit is needed"; return 1 ;; esac
  lc="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')"
  [ "$lc" != "$(printf '%s' "$ADMIN_USERNAME" | tr '[:upper:]' '[:lower:]')" ] || { echo "the password cannot be the sign-in name"; return 1; }
  [ "$lc" != "$(printf '%s' "$ADMIN_EMAIL" | tr '[:upper:]' '[:lower:]')" ] || { echo "the password cannot be the email address"; return 1; }
  return 0
}

# Policy-compliant generation: base64 alphabet gives upper+lower+digit with overwhelming
# likelihood; loop until all three classes are present so compliance is checked, not hoped.
gen_password() {
  pw=""
  i=0
  while [ "$i" -lt 20 ]; do
    pw="$(openssl rand -base64 18 | tr -d '+/=')"
    if printf '%s' "$pw" | grep -q '[A-Z]' \
       && printf '%s' "$pw" | grep -q '[a-z]' \
       && printf '%s' "$pw" | grep -q '[0-9]' \
       && [ "${#pw}" -ge 16 ]; then
      printf '%s' "$pw"
      return 0
    fi
    i=$((i+1))
  done
  echo "FAIL: could not generate a policy-compliant password in 20 tries" >&2
  return 1
}

# No password, secret or token as an argument: on standard input, and the token through a pipe for curl's header.
TOKEN=""
bearer() { printf 'Authorization: Bearer %s\n' "$TOKEN"; }

# A request to the sign-in service, with the token once there is one. A service that takes a request and never answers
# it would hold an install or an upgrade for ever, so each has an end: five minutes, far beyond any answer that is
# only slow, because the service is on this machine. Then the run stops, and can be run again.
kc() {
  kc_rc=0
  if [ -n "$TOKEN" ]; then curl -m 300 -H @<(bearer) "$@" || kc_rc=$?; else curl -m 300 "$@" || kc_rc=$?; fi
  if [ "$kc_rc" -eq 28 ]; then
    echo "FAIL: the sign-in service did not answer a request within 5 minutes. Its log: sudo docker compose logs keycloak" >&2
    exit 1
  fi
  return "$kc_rc"
}

echo "==> Obtaining Keycloak admin token..."
TOKEN="$(printf '%s' "${KEYCLOAK_ADMIN_PASSWORD}" | kc -sf -X POST "$KC/realms/master/protocol/openid-connect/token" \
  -d grant_type=password -d client_id=admin-cli \
  --data-urlencode "username=${KEYCLOAK_ADMIN_USER:-admin}" --data-urlencode password@- | jq -r .access_token)" || TOKEN=""
[ -n "$TOKEN" ] && [ "$TOKEN" != "null" ] || { echo "FAIL: could not get admin token (check KEYCLOAK_ADMIN_* in .env; is keycloak up?)"; exit 1; }

echo "==> Ensuring the four talus-* realm roles (the clean path has no other creator)..."
for r in talus-viewer talus-data-editor talus-publisher talus-admin; do
  if kc -sf -o /dev/null "$KC/admin/realms/$REALM/roles/$r"; then
    echo "    role $r — exists"
  else
    kc -sf -X POST -H 'content-type: application/json' \
      "$KC/admin/realms/$REALM/roles" -d "{\"name\":\"$r\",\"description\":\"Talus role\"}"
    echo "    role $r — created"
  fi
done

user_id() {
  # -G + --data-urlencode: a sign-in name that is an email carries '@' and may carry '+'.
  kc -sf -G "$KC/admin/realms/$REALM/users" \
    --data-urlencode "username=${ADMIN_USERNAME}" --data-urlencode "exact=true" | jq -r '.[0].id // empty'
}

# psql substitutes :'var' only in statements read from stdin (never in -c), hence the heredocs below.
sql() { docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -At -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" "$@"; }

CREATED=0
ADMIN_PW=""
ID="$(user_id)"

# The account's own place on the server's list of people (none, active, disabled, removed), how many people are
# on that list, and whether somebody else on it has this name.
FOUND="$(sql -v id="$ID" -v un="$ADMIN_USERNAME" <<'SQL'
SELECT coalesce((SELECT CASE WHEN removed_at IS NOT NULL THEN 'removed' WHEN disabled_at IS NOT NULL THEN 'disabled' ELSE 'active' END
                   FROM platform.users WHERE id::text = :'id'), 'none'),
       (SELECT count(*) FROM platform.users WHERE principal_type = 'human' AND removed_at IS NULL),
       (SELECT count(*) FROM platform.users WHERE username = :'un' AND removed_at IS NULL AND id::text <> :'id');
SQL
)" || FOUND=""
ROW="${FOUND%%|*}"; PEOPLE="${FOUND#*|}"; NAMESAKES="${PEOPLE#*|}"; PEOPLE="${PEOPLE%%|*}"
case "$PEOPLE.$NAMESAKES" in .*|*.|*[!0-9.]*) echo "FAIL: could not read platform.users (got: ${FOUND:-nothing})"; exit 1 ;; esac

# What to run to have an administrator made on purpose. Under a new name, because that works in every state a
# server can be in: the old name, or its email, may be somebody's, or belong to an account that is off.
how_to_make_one() {
  echo "    sudo env TALUS_RESTORE_ADMIN_ROLE=1 ADMIN_USERNAME=admin2 scripts/create-initial-admin.sh"
  echo "  (admin2 is an example: choose a sign-in name that nobody here has.)"
}

# FINISH=1: make the account, or finish one that a run left without its place on the list.
FINISH=0
if [ "$ROW" = "none" ] && { [ "$PEOPLE" = "0" ] || [ "$ASKED" = "1" ]; }; then FINISH=1; fi
if [ "$ASKED" = "1" ] && { [ "$ROW" = "removed" ] || [ "$NAMESAKES" != "0" ]; }; then
  echo "FAIL: nothing was made or changed. An administrator named ${ADMIN_USERNAME} cannot be made here: that name belongs"
  echo "  to somebody who is on this server's list of people or was removed from it. Give another name, in $(pwd):"
  how_to_make_one
  exit 1
fi

if [ -n "$ID" ]; then
  echo "    user ${ADMIN_USERNAME} — exists ($ID); password UNCHANGED (installer never rotates it)"
elif [ "$FINISH" -eq 0 ]; then
  echo "    user ${ADMIN_USERNAME} — not there, and not made (this server has people already)"
else
  if [ -n "$SUPPLIED_PW" ]; then
    why="$(policy_ok "$SUPPLIED_PW")" || { echo "FAIL: the supplied administrator password does not meet the password policy: $why"; exit 1; }
    ADMIN_PW="$SUPPLIED_PW"
  else
    ADMIN_PW="$(gen_password)"
  fi
  # The body is built by jq (the password from jq's environment, so it is in no argument list) and
  # sent on curl's stdin for the same reason.
  body_json="$(TALUS_PW="$ADMIN_PW" jq -n --arg u "$ADMIN_USERNAME" --arg e "$ADMIN_EMAIL" \
    --arg f "$ADMIN_FIRST" --arg l "$ADMIN_LAST" \
    '{username:$u, email:$e, firstName:$f, lastName:$l, enabled:true, emailVerified:true,
      credentials:[{type:"password", value:env.TALUS_PW, temporary:false}]}')"
  # -sS (not -f): keep the body on a 4xx so a policy rejection is visible, not silent.
  out="$(printf '%s' "$body_json" | kc -sS -X POST -H 'content-type: application/json' \
    "$KC/admin/realms/$REALM/users" -w $'\n%{http_code}' -d @-)"
  body_json=""
  code="${out##*$'\n'}"; body="${out%$'\n'*}"
  if [ "${code#2}" = "$code" ]; then   # not 2xx
    echo "FAIL: create ${ADMIN_USERNAME} -> HTTP $code"
    echo "  body: $body"
    if [ "$code" = "409" ]; then
      echo "  Somebody here has that sign-in name or that email already. Give another name, in $(pwd):"
      how_to_make_one
    fi
    exit 1
  fi
  ID="$(user_id)"
  [ -n "$ID" ] || { echo "FAIL: created ${ADMIN_USERNAME} but could not read its id back"; exit 1; }
  CREATED=1
  echo "    user ${ADMIN_USERNAME} — created ($ID)"
fi

map_admin_role() {   # re-POST is a no-op if already mapped
  roleobj="$(kc -sf "$KC/admin/realms/$REALM/roles/talus-admin")"
  rid="$(printf '%s' "$roleobj" | jq -r .id)"
  kc -sf -X POST -H 'content-type: application/json' \
    "$KC/admin/realms/$REALM/users/$ID/role-mappings/realm" \
    -d "[{\"id\":\"$rid\",\"name\":\"talus-admin\"}]"
}
if [ "$FINISH" -eq 1 ]; then
  map_admin_role
  echo "    role talus-admin — mapped"
  echo "==> Ensuring platform.users row..."
  sql -v id="$ID" -v un="$ADMIN_USERNAME" -v em="$ADMIN_EMAIL" -v dn="$ADMIN_DISPLAY_NAME" >/dev/null <<'SQL'
INSERT INTO platform.users (id, username, email, display_name)
VALUES (:'id', :'un', :'em', :'dn')
ON CONFLICT (id) DO NOTHING;
SQL
  echo "    platform.users <- ${ADMIN_USERNAME} ($ID)"
elif [ "$ROW" = "active" ] || [ "$ROW" = "disabled" ]; then
  has_admin="$(kc -sf "$KC/admin/realms/$REALM/users/$ID/role-mappings/realm" \
    | jq -r '[.[] | select(.name == "talus-admin")] | length')"
  if [ "${has_admin:-0}" != "0" ]; then
    echo "    role talus-admin — already held (unchanged)"
  elif [ "$ASKED" = "1" ]; then
    map_admin_role
    echo "    role talus-admin — granted again (TALUS_RESTORE_ADMIN_ROLE=1)"
  elif [ "$ROW" = "active" ]; then
    echo "    NOTE: ${ADMIN_USERNAME} is no longer an administrator, and this run leaves it that way."
    echo "          To make it one again: Admin -> Users in the portal (as another administrator), or, in $(pwd):"
    echo "          sudo env TALUS_RESTORE_ADMIN_ROLE=1 scripts/create-initial-admin.sh"
  fi
fi

# How many people can sign in as an administrator now: their account is on and holds the role, and they are on the
# server's list and not disabled there. A question that gets no answer fails nothing; it is said that it got none.
# So it waits 30 seconds and no longer: a late answer costs a sentence here, not the install.
ADMINS=""
if ids="$(curl -sf -m 30 -G -H @<(bearer) "$KC/admin/realms/$REALM/roles/talus-admin/users" --data-urlencode "max=1000" \
    | jq -r '[.[] | select(.enabled != false) | .id] | join(" ")')"; then
  ADMINS="$(sql -v ids="$ids" <<'SQL'
SELECT count(*) FROM platform.users
 WHERE principal_type = 'human' AND removed_at IS NULL AND disabled_at IS NULL
   AND :'ids' LIKE '%' || id::text || '%';
SQL
)" || ADMINS=""
fi
case "$ADMINS" in *[!0-9]*) ADMINS="" ;; esac
nobody_says() {
  echo "  NOBODY WAS FOUND WHO CAN SIGN IN AS AN ADMINISTRATOR."
  echo "  If this server was restored from a backup, restore the sign-in database of the same backup as well: the"
  echo "  accounts are in it (docs/dr-restore-runbook.md). Otherwise have an administrator made, in $(pwd):"
  how_to_make_one
}

# The guided setup asks to be told which it was (talus-setup.sh points this at a private file): its closing words
# differ when the password typed in this run is not the one in force (existed), and when there is no such account
# to sign in with (none).
if [ -n "${TALUS_ADMIN_RESULT_FILE:-}" ]; then
  if [ "$CREATED" -eq 1 ]; then echo created; elif [ "$FINISH" -eq 1 ] || [ "$ROW" = "active" ]; then echo existed; else echo none; fi > "$TALUS_ADMIN_RESULT_FILE"
fi

echo
echo "=============================================================="
if [ "$CREATED" -eq 1 ] && [ -n "$SUPPLIED_PW" ]; then
  echo "  Administrator created"
  echo "    sign in as: ${ADMIN_USERNAME}"
  case "$ADMIN_EMAIL" in *@talus.local.invalid) : ;; *) echo "                (or by email: ${ADMIN_EMAIL})" ;; esac
  echo "    password:   the one you chose (not stored or printed by the installer)"
elif [ "$CREATED" -eq 1 ]; then
  echo "  Initial admin credential — shown ONCE, stored nowhere else"
  echo "    username: ${ADMIN_USERNAME}"
  echo "    password: ${ADMIN_PW}"
  echo "  Change it after first sign-in."
elif [ "$FINISH" -eq 1 ]; then
  echo "  ${ADMIN_USERNAME} was made by an earlier run that did not finish. This run finished it; its password was NOT changed."
  echo "  If nobody knows it (a generated one is shown only by the run that finishes the account it makes), set a new"
  echo "  one: see admin-password recovery in docs/install-runbook.md."
  [ "$ADMINS" != "0" ] || nobody_says
elif [ "$ROW" = "active" ]; then
  # A re-run is the COMMON path, not the edge case: the installer is idempotent precisely so a
  # failed install can be resumed by running it again. A bare "no credential to show" at the very
  # end of that run reads like a broken install to someone who is already recovering from one.
  # Say plainly that nothing was rotated, and where the original came from.
  echo "  ${ADMIN_USERNAME} already exists — password NOT changed."
  echo "  Keep using the credential from the first install."
  echo "  Lost it? See admin-password recovery in docs/install-runbook.md."
  [ "$ADMINS" != "0" ] || nobody_says
else
  [ "$ROW" = "disabled" ] || echo "  No administrator account was made or changed."
  case "$ROW" in
    disabled) echo "  ${ADMIN_USERNAME} is disabled on this server, and this run leaves it that way; its password was NOT changed."
              echo "  An administrator can enable it in Admin -> Users." ;;
    removed)  echo "  ${ADMIN_USERNAME} was removed from this server, and this run leaves it that way. A sign-in account of that"
              echo "  name is still there, but Talus lets nobody in with it." ;;
    *) if [ "$NAMESAKES" != "0" ]; then
         echo "  This server has people already (${PEOPLE} on its list). ${ADMIN_USERNAME} is one of them, but the sign-in account that"
         echo "  belongs to it is not on this server."
       else
         echo "  This server has people already (${PEOPLE} on its list), and ${ADMIN_USERNAME} is not one of them."
         [ -z "$ID" ] || echo "  A sign-in account of that name is there, but Talus lets nobody in with it."
       fi ;;
  esac
  case "$ADMINS" in
    0)  nobody_says ;;
    "") echo "  Who can sign in as an administrator could not be read. If nobody can, have one made, in $(pwd):"; how_to_make_one ;;
    *)  echo "  People who can sign in as an administrator: ${ADMINS}. Nothing needs doing." ;;
  esac
fi
echo "=============================================================="
