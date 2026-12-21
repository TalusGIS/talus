#!/usr/bin/env bash
# Invariant — no account on the server can read the secrets a container runs with.
#
# Without user namespaces a container's user and group ids are the host's. Linux lets one process
# read another's environment, or reach its files through /proc/<pid>/root, only when both its user
# id and its own group id match the other's, or when it is root. A member of a group can make it its
# own, so what counts is who is in group 0: on a normal server, nobody but root. So every process of
# a container that holds a secret must run as root or with group 0, whatever user id it has, since a
# directory can hand any user id to a person; and on Linux, no account that has the user id such a
# process runs as may be in group root. A one-shot container that has finished is held to what it was told
# to run as. The services that hold secrets must be running, or they were not checked.
#
# The three database containers are named exceptions: their start-up takes the password out of the
# environment the database runs with, and they keep their images' own user and group.
#
# Run as root on Linux, two more legs: the databases' running environments really hold no secret,
# and an account with a container's user id, and that id as its own group, is refused the
# container's environment, while the same probe with the process's own ids reads it (so a refusal
# means something). Elsewhere those two are skipped by name and the leg is PARTIAL. It looks at what
# a container holds in its environment, not at files it mounts.
#
# Names of secrets only, never a value. SKIPs when the stack is not up, and on a Docker that remaps user
# ids (rootless, userns-remap): there the ids below are not the ones a container was given. bash 3.2-safe.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || { echo "inv72: FAIL — cd"; exit 2; }

command -v docker >/dev/null 2>&1 || { echo "inv72: SKIP — docker not available on this box"; exit 3; }
IDS="$(docker compose ps -a -q 2>/dev/null || true)"
[ -n "$IDS" ] || { echo "inv72: SKIP — stack not up (docker compose ps returned nothing)"; exit 3; }
# The question scripts/render-realm.sh asks. A Docker that does not answer it is taken as one that does not remap.
case "$(docker info --format '{{json .SecurityOptions}}' 2>/dev/null || true)" in
  *rootless*|*userns*) echo "inv72: SKIP — this Docker remaps user ids (rootless or userns-remap), so this check does not fit and was not made"; exit 3 ;;
esac

SECRET_NAMES='^[A-Z0-9_]*(PASSWORD|SECRET|_KEY|_KEYS|TOKEN|DATABASE_URL|_DB_URL|DATASTORE_URI|DSN)[A-Z0-9_]*='
EXEMPT=" postgres keycloak-postgres openfga-postgres "
REQUIRED="api keycloak openfga pg_tileserv"

PROBE=0
if [ "$(id -u)" = "0" ] && [ "$(uname -s)" = "Linux" ] && command -v setpriv >/dev/null 2>&1; then PROBE=1; fi

fail=0; checked=0; none=""; seen=" "; runas=""
echo "  judged here: every service of this deployment that holds a secret, one you added yourself included"

for id in $IDS; do
  svc="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$id" 2>/dev/null)"
  [ -n "$svc" ] || continue
  # Names of the secrets in its configured environment, with a value. The values stay in the pipe.
  held="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$id" 2>/dev/null \
          | grep -E "${SECRET_NAMES}." | cut -d= -f1 | sort -u | tr '\n' ' ')"
  held="${held% }"
  if [ -z "$held" ]; then none="$none $svc"; continue; fi
  checked=$((checked+1))
  running="$(docker inspect -f '{{.State.Running}}' "$id" 2>/dev/null)"
  restart="$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' "$id" 2>/dev/null)"

  case "$EXEMPT" in *" $svc "*)
    echo "  $svc: a database, its own user and group (holds in its configuration: $held)"
    if [ "$PROBE" -eq 1 ] && [ "$running" = "true" ]; then
      pid="$(docker inspect -f '{{.State.Pid}}' "$id")"
      names="$(tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | cut -d= -f1)"
      left="$(printf '%s\n' "$names" | grep -E "${SECRET_NAMES%=}\$" | tr '\n' ' ')"
      if [ -z "$names" ]; then
        echo "      FAIL: $svc: its environment could not be read, so the exception is not shown to hold"; fail=1
      elif [ -n "$left" ]; then
        echo "      FAIL: $svc runs with a secret in its environment (${left% }), so the exception does not hold"; fail=1
      else
        echo "      the database runs with none of them in its environment"
      fi
    fi
    continue ;;
  esac

  if [ "$running" != "true" ]; then
    case "$restart" in
      ""|no)
        # A one-shot that has finished: what it was told to run as.
        user="$(docker inspect -f '{{.Config.User}}' "$id" 2>/dev/null)"
        case "$user" in
          ""|0|root|0:*|root:*|*:0) echo "  $svc (finished): runs as '${user:-root}' — root or group 0" ;;
          *) echo "      FAIL: $svc (finished) is told to run as '$user', which is not root or group 0, holding $held"; fail=1 ;;
        esac ;;
      *) echo "  $svc: stopped, so nothing of it runs to be read" ;;
    esac
    continue
  fi
  seen="$seen$svc "

  # One listing, read for both the count and the ids: a listing Docker refuses counts as a failure,
  # never as nothing wrong. (docker top needs the pid column.)
  top="$(docker top "$id" -o pid,ruid,euid,suid,rgid,egid,sgid,comm 2>/dev/null)"
  procs="$(printf '%s\n' "$top" | awk 'NR>1 && $1 ~ /^[0-9]+$/' | wc -l | tr -d ' ')"
  if [ "$procs" -eq 0 ]; then
    echo "      FAIL: $svc: docker top listed no process, so its ids could not be read"; fail=1; continue
  fi
  bad="$(printf '%s\n' "$top" | awk 'NR>1 && $1 ~ /^[0-9]+$/ {
      root = ($2 == 0 && $3 == 0 && $4 == 0); grp0 = ($5 == 0 && $6 == 0 && $7 == 0)
      if (!root && !grp0) printf "%s as user %s, group %s; ", $8, $2, $5 }')"
  if [ -n "$bad" ]; then
    echo "      FAIL: $svc holds $held and runs $bad an account with that id and group could read them"; fail=1
  else
    echo "  $svc: $procs process(es), each root or group 0 (holds: $held)"
  fi
  runas="$runas $(printf '%s\n' "$top" | awk -v s="$svc" 'NR>1 && $1 ~ /^[0-9]+$/ && $2 != 0 {print $2 ":" s}' | sort -u | tr '\n' ' ')"

  if [ "$PROBE" -eq 1 ]; then
    pid="$(docker inspect -f '{{.State.Pid}}' "$id")"
    uid="$(printf '%s\n' "$top" | awk 'NR==2 {print $2}')"
    gid="$(printf '%s\n' "$top" | awk 'NR==2 {print $5}')"
    if [ -n "$uid" ] && [ "$uid" != "0" ]; then
      if ! setpriv --reuid="$uid" --regid="$gid" --clear-groups cat "/proc/$pid/environ" >/dev/null 2>&1; then
        echo "      FAIL: $svc: the probe could not read its environment even with the process's own ids, so a refusal would prove nothing"; fail=1
      elif setpriv --reuid="$uid" --regid="$uid" --clear-groups cat "/proc/$pid/environ" >/dev/null 2>&1; then
        echo "      FAIL: an account with id $uid and group $uid reads $svc's environment"; fail=1
      else
        echo "      an account with id $uid and group $uid is refused its environment (the process's own ids read it)"
      fi
    fi
  fi
done

# An account with the user id such a process runs as, in group root (as its own group or as a member,
# who can make it its own), would read that process's environment. Looked up by id, so a directory's
# people count too.
if [ "$(uname -s)" = "Linux" ] && command -v getent >/dev/null 2>&1; then
  found=0
  for pair in $runas; do
    u="${pair%%:*}"; s="${pair#*:}"
    acct="$(getent passwd "$u" | cut -d: -f1)"
    [ -n "$acct" ] || continue
    case " $(id -G "$acct" 2>/dev/null) " in
      *" 0 "*) echo "      FAIL: the account $acct has the id $s runs as ($u) and is in group root: it can read $s's environment"; fail=1; found=1 ;;
    esac
  done
  [ "$found" -eq 1 ] || echo "  no account with the id of a service that holds a secret is in group root"
fi

for r in $REQUIRED; do
  case "$seen" in *" $r "*) : ;; *) echo "      FAIL: $r is not running with a secret, so it was not checked"; fail=1 ;; esac
done
[ -n "$none" ] && echo "  holding no secret in their configuration:$none"
echo "  containers holding a secret, checked: $checked"
if [ "$PROBE" -eq 0 ]; then
  echo "  not run here (needs root on Linux): the databases' running environments; an account with a container's id refused its environment"
  [ -n "${TV_PARTIAL_FILE:-}" ] && echo "inv72(2)" >> "$TV_PARTIAL_FILE"
fi
if [ "$fail" -eq 0 ]; then echo "inv72: PASS — every running container that holds a secret runs as root or with group 0"; else echo "inv72: FAIL"; fi
exit "$fail"
