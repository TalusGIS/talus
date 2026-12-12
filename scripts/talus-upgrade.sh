#!/usr/bin/env bash
# talus-upgrade.sh — move this Talus server to a newer release with one command, and put the old
# release back by itself if the new one fails its check.
#
#   sudo scripts/talus-upgrade.sh talus-X.Y.Z.tar.gz [options]   an install unpacked from a tarball
#   sudo scripts/talus-upgrade.sh vX.Y.Z [options]               an install that is a git checkout
#   sudo scripts/talus-upgrade.sh --rollback          put back the release the last upgrade replaced
#
# From a release that has no such command yet, run the new release's own copy from the install
# folder. A tarball install: unpack the new release beside it. A git checkout: take the one file.
#
#   mkdir talus-X.Y.Z && tar xzf talus-X.Y.Z.tar.gz -C talus-X.Y.Z --strip-components 1
#   cd talus && sudo ../talus-X.Y.Z/scripts/talus-upgrade.sh
#
#   cd talus && git fetch --tags && git show vX.Y.Z:scripts/talus-upgrade.sh > ../talus-upgrade.sh
#   sudo bash ../talus-upgrade.sh vX.Y.Z
#
# Options:  --plus BUNDLE   the Talus+ bundle for the new release (required on a Talus+ server)
#           --sha256 HEX    refuse unless the release tarball has this SHA-256 (from the release page)
#           --commit HEX    on a git checkout: refuse unless the tag is this commit
#           --with-files    also copy the stored files (photos, rasters, backups) before upgrading
#           --no-rollback   if the new release fails, stop and leave it as it is for inspection
#           --yes           do not ask before starting
#           --install-dir D the install folder, when it is not the folder this is run from
#
# WHAT IT DOES, IN ORDER
#   First, before anything from the release is unpacked or run: the tarball's SHA-256 (or the tag's
#   commit) is shown and must be confirmed, by --sha256 / --commit or by answering the question.
#   Before anything is touched: it must be root; the server must pass talus-doctor now and its
#   sign-in service must answer; the release must be a Talus release newer than the one installed;
#   on Talus+ the bundle must be signed and built for this release; the new images are fetched; the
#   copy must fit on the disk. A refusal at this stage changes nothing and costs no downtime.
#   Then: stop the services; copy the install folder (with .env) and the database, sign-in and
#   authorization volumes into one root-only folder beside the install; put the new release in place;
#   run the installer with the flags this server was installed with; apply the Talus+ bundle; check.
#   The check: talus-doctor passes, the database is at the release's last migration, and the api
#   runs the image the release names. If the installer, the bundle or the check fails, the copy is
#   put back, the old release is started, and the output of the failed run is kept beside the copy.
#
# WHAT GOING BACK LOSES: anything entered between the new release starting and the copy being put
# back. Stored files are not part of the copy unless --with-files is given: a file added in that
# time stays on disk, a file deleted in that time stays deleted.
#
# THE COPY IS NOT A BACKUP. It sits on the same disk as the server. Take a backup first
# (Admin -> Backups & recovery -> "Back up now"), as docs/upgrade-runbook.md says.
#
# WHY IT RUNS IN TWO PARTS: the checks and the question run in your terminal. The part that copies,
# upgrades and goes back runs detached from the terminal and writes to a log, which is shown as it
# grows. Losing the terminal (a dropped SSH session) therefore cannot stop a copy or a restore half
# way: the work finishes on its own and the log says how it ended. Ctrl-C is a request: the step in
# progress finishes, then the old release is put back.
#
# A GIT CHECKOUT is upgraded with git: the tag is fetched from the checkout's own remote if it is not
# there yet, and checked out with every tracked file made the release's (local changes to tracked
# files are replaced; they stay in the safety copy). git runs as the folder's owner, never as root.
#
# WHICH COPY OF THIS SCRIPT RUNS: always the one inside the release being installed. The installed
# copy confirms the release's checksum, unpacks it and hands over. Going back uses the copy saved with the safety copy,
# so it does not depend on the release that failed.
#
# Exit: 0 upgraded (or put back by --rollback) · 1 refused, nothing changed · 2 usage ·
#       3 the new release failed and the old one was put back · 4 the server needs attention
#
# bash 3.2-safe (no declare -A, mapfile, ${var,,}). Needs docker with compose v2, jq, python3,
# rsync, tar, setsid (and git and runuser on a git checkout) — on a Linux server all but rsync and
# jq come with the system or with Docker.

set -u
umask 022

SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
SELF="$SELF_DIR/$(basename "$0")"
MARK_NAME=".talus-upgrade-in-progress"
MAGIC="talus-upgrade-copy 1"

say()  { printf '%s\n' "$*"; }
step() { printf '\n== %s ==\n' "$*"; }
usage() { sed -n '2,25p' "$SELF" | sed 's/^# \{0,1\}//'; }

# A value from an install's .env (first match, quotes stripped). Never printed.
envval() { grep -E "^$2=" "$1/.env" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '"'; }

owner_of() { ls -lnd "$1" 2>/dev/null | awk '{print $3":"$4}'; }
uid_of()   { ls -lnd "$1" 2>/dev/null | awk '{print $3}'; }

# git, in the install folder, as the folder's owner. git refuses a repository that belongs to
# someone else, and run as root it would leave root's files inside a checkout its owner must be able
# to use afterwards.
owner_git() {
  o_uid="$(uid_of "$INSTALL")"
  if [ "$o_uid" = "0" ]; then git -C "$INSTALL" "$@"; return $?; fi
  o_name="$(id -nu "$o_uid" 2>/dev/null)" || return 1
  o_home="$(getent passwd "$o_name" 2>/dev/null | cut -d: -f6)"
  if command -v runuser >/dev/null 2>&1; then
    runuser -u "$o_name" -- env HOME="${o_home:-/nonexistent}" git -C "$INSTALL" "$@"
  else
    sudo -n -H -u "$o_name" -- git -C "$INSTALL" "$@"
  fi
}

# ---------------------------------------------------------------------------------------------------
# Part 0 — the entry. Kept small on purpose: an older release's copy of this part hands over to a
# newer release's copy of everything below it, so what it does must stay the same from release to
# release: find the install, confirm the release's checksum or commit, make the work folder, unpack
# safely, hand over. The confirmation lives here and nowhere else, because this is the only part
# that does not come from the release it is judging.
# ---------------------------------------------------------------------------------------------------

# Prints "OK <top folder>" or "ERR <reason>". An archive unpacked by root must not be able to write
# outside its own folder: no absolute path, no "..", no link pointing out, no device files.
tar_is_safe() {
  python3 - "$1" <<'PY'
import posixpath, sys, tarfile
tops, bad = set(), None
try:
    with tarfile.open(sys.argv[1], "r:*") as t:
        for m in t:
            raw = m.name
            if raw.startswith("/") or ".." in raw.split("/"):
                bad = "it holds a path that leaves its folder (%s)" % raw; break
            n = posixpath.normpath(raw)
            if n == ".":
                continue
            if not (m.isfile() or m.isdir() or m.issym() or m.islnk()):
                bad = "it holds a device or other special file (%s)" % raw; break
            if m.issym() or m.islnk():
                base = posixpath.dirname(n) if m.issym() else ""
                dest = posixpath.normpath(posixpath.join(base, m.linkname))
                if m.linkname.startswith("/") or dest == ".." or dest.startswith("../"):
                    bad = "it holds a link that points outside its folder (%s)" % raw; break
            tops.add(n.split("/")[0])
except Exception as e:
    print("ERR it cannot be read as a tar archive (%s)" % e); sys.exit(0)
if bad:
    print("ERR " + bad)
elif len(tops) != 1:
    print("ERR it should hold one top folder and holds %d" % len(tops))
else:
    print("OK " + sorted(tops)[0])
PY
}

# Is this the release its publisher made? Asked HERE, by the copy of this script that is already on
# the server (or that the administrator chose to run), before anything from the release is unpacked
# or run. A check made by the release's own copy would be the release vouching for itself.
#   <what it is> <its value> <the value given on the command line, or ""> <the option's name>
confirm_source() {
  if [ -n "$3" ]; then
    given="$(printf '%s' "$3" | tr 'A-F' 'a-f')"
    ok=0
    if [ "$4" = "--commit" ]; then
      # a commit may be given shortened, but not so short that it could match by chance
      [ "${#given}" -ge 12 ] && case "$2" in "$given"*) ok=1 ;; esac
    else
      [ "$given" = "$2" ] && ok=1
    fi
    [ "$ok" -eq 1 ] || entry_die "REFUSED: $1 is not the one given with $4. Nothing from the release was unpacked or run."
    echo "  it matches the one given with $4"
  elif [ "$E_YES" -eq 1 ]; then
    echo "  (--yes: not asked. Compare it with the release page yourself.)"
  else
    [ -t 0 ] || entry_die "this was not run at a terminal, so the question cannot be asked. Give $4 with the value from the release page, or --yes."
    printf '  Compare it with the release page. Nothing from the release has been run yet.\n  Is it the same? [y/N] '
    read -r ans || ans=""
    case "$ans" in y|Y|yes|YES|Yes) : ;; *) entry_die "you answered no. Nothing from the release was unpacked or run." ;; esac
  fi
}

entry_die() { echo "talus-upgrade: $*" >&2; [ -n "${WORK:-}" ] && [ -d "$WORK" ] && rm -rf "$WORK"; exit 1; }

# The newest safety copy that belongs to an install: a real folder (not a link), written by root,
# whose record names this install folder.
copy_is_ours() { # <copy dir> <install dir>
  [ -d "$1" ] && [ ! -L "$1" ] && [ -f "$1/MANIFEST" ] || return 1
  [ "$(uid_of "$1/MANIFEST")" = "0" ] || return 1
  [ "$(sed -n 1p "$1/MANIFEST")" = "$MAGIC" ] || return 1
  [ "$(sed -n 's/^install_dir=//p' "$1/MANIFEST" | head -1)" = "$2" ]
}
newest_copy() { # <install dir>
  found=""
  for d in "$(dirname "$1")/$(basename "$1")".upgrade-*; do
    # Only a copy that still holds its volumes can be put back; a folder left by a run that already
    # went back holds logs only.
    if copy_is_ours "$d" "$1" && [ -d "$d/volumes" ]; then found="$d"; fi
  done
  printf '%s' "$found"
}

# Is this a work folder this command made for an install? A real folder (not a link), root's, beside
# the install and named the way this command names them. The mark is a file in the install folder,
# so the folder it names is looked at before anything is said about it.
work_is_ours() { # <folder> <install dir>
  [ "$(dirname "$1")" = "$(dirname "$2")" ] || return 1
  case "$(basename "$1")" in "$(basename "$2")".upgrade-*) : ;; *) return 1 ;; esac
  [ -d "$1" ] && [ ! -L "$1" ] && [ "$(uid_of "$1")" = "0" ]
}

# Is the detached part that a work folder belongs to still running? Its process number alone does not
# say so: after a power cut or a restart the same number is soon some other program's, and an upgrade
# that died would be called one that is running, with no way to put the old release back. So the
# program behind the number must be this folder's own copy of this script.
work_is_running() { # <folder>
  wp="$(cat "$1/PID" 2>/dev/null)"
  case "$wp" in ''|*[!0-9]*) return 1 ;; esac
  kill -0 "$wp" 2>/dev/null || return 1
  [ -r "/proc/$wp/cmdline" ] || return 0      # cannot be asked: taken at its word
  tr '\0' '\n' < "/proc/$wp/cmdline" 2>/dev/null | grep -qxF "$1/talus-upgrade.sh"
}

# What the folder a mark names says about the upgrade that left the mark. One word:
#   complete   it holds a whole safety copy of this install
#   running    the copy is being taken now
#   unchanged  the copy was never finished. The server is changed only once the copy is whole, so
#              nothing on it had been changed and there is nothing to put back
#   unknown    it is gone, or it is not a folder this command made for this install
mark_says() { # <folder> <install dir>
  work_is_ours "$1" "$2" || { echo unknown; return 0; }
  if [ -f "$1/MANIFEST" ] && [ "$(cat "$1/STATE" 2>/dev/null)" != "copying" ]; then
    if copy_is_ours "$1" "$2"; then echo complete; else echo unknown; fi
    return 0
  fi
  if work_is_running "$1"; then echo running; else echo unchanged; fi
}

# Said when a mark names a copy that was never finished. The mark is removed here: with nothing
# changed there is nothing to put back, and nothing to hold the next upgrade for.
mark_unchanged() { # <folder>
  rm -f "$MARK"
  {
    echo "talus-upgrade: an earlier upgrade stopped while it was taking its safety copy. Nothing on this server was changed."
    echo "  The release that was installed is still installed, and there is nothing to put back."
    echo "  If the services are stopped, start them, in $INSTALL, with:  docker compose --profile edge up -d"
    echo "  The unfinished copy is at $1. It is of no use and can be deleted:  sudo rm -rf $1"
    echo "  When the services are running, the upgrade can be run again."
  } >&2
}

entry() {
  case "${1:-}" in -h|--help) usage; exit 0 ;; esac
  [ "$(id -u)" = "0" ] || { echo "talus-upgrade: run it with sudo (it stops and starts services, and reads .env)" >&2; exit 1; }

  WANT_ROLLBACK=0; TARBALL=""; INSTALL=""
  case "${1:-}" in
    --rollback) WANT_ROLLBACK=1; shift ;;
    -*|"") : ;;
    *) TARBALL="$1"; shift ;;
  esac
  # This part reads --install-dir, and the options that decide whether the release is trusted at
  # all (--sha256, --commit, --yes). Everything is still passed on untouched.
  prev=""; E_SHA=""; E_COMMIT=""; E_YES=0
  for a in "$@"; do
    case "$prev" in
      --install-dir) INSTALL="$a" ;;
      --sha256) E_SHA="$a" ;;
      --commit) E_COMMIT="$a" ;;
    esac
    [ "$a" = "--yes" ] && E_YES=1
    prev="$a"
  done

  if [ -z "$INSTALL" ]; then
    if [ -f "$SELF_DIR/MANIFEST" ] && [ "$(sed -n 1p "$SELF_DIR/MANIFEST")" = "$MAGIC" ]; then
      INSTALL="$(sed -n 's/^install_dir=//p' "$SELF_DIR/MANIFEST" | head -1)"      # run from a safety copy
    elif [ -f "$SELF_DIR/../.env" ] && [ -f "$SELF_DIR/../docker-compose.yml" ]; then
      INSTALL="$(cd "$SELF_DIR/.." && pwd)"                                        # the installed copy
    else
      INSTALL="$(pwd)"                                                             # a release unpacked beside the install
    fi
  fi
  INSTALL="$(cd "$INSTALL" 2>/dev/null && pwd)" || { echo "talus-upgrade: no such install folder" >&2; exit 1; }
  [ -f "$INSTALL/.env" ] && [ -f "$INSTALL/docker-compose.yml" ] && [ -f "$INSTALL/install.sh" ] \
    || { echo "talus-upgrade: $INSTALL is not a Talus install (no .env, docker-compose.yml and install.sh). Run this from the install folder, or give --install-dir." >&2; exit 1; }
  MARK="$INSTALL/$MARK_NAME"

  if [ "$WANT_ROLLBACK" -eq 1 ]; then
    if [ -f "$MARK" ]; then
      # A mark names the copy its own upgrade made, and that is the only copy offered. An older copy
      # is never taken in its place: it would carry the server back past everything entered since
      # the upgrade before, which is not what was asked for.
      COPY="$(sed -n 1p "$MARK")"
      case "$(mark_says "$COPY" "$INSTALL")" in
        complete)  : ;;
        running)   echo "talus-upgrade: an upgrade is running on this server now. Follow it with:  tail -f $COPY/upgrade.log" >&2; exit 1 ;;
        unchanged) mark_unchanged "$COPY"; exit 1 ;;
        *)         echo "talus-upgrade: an earlier upgrade did not finish, and its safety copy is not at $COPY any more, or is not one this command made. An older copy is never put back in its place, and this command changed nothing. If the server is not working, the way back is your backup (docs/dr-restore-runbook.md)." >&2; exit 1 ;;
      esac
    else
      COPY="$(newest_copy "$INSTALL")"
      [ -n "$COPY" ] || { echo "talus-upgrade: no safety copy for $INSTALL was found beside it. There is nothing to go back to; the way back is your backup (docs/dr-restore-runbook.md)." >&2; exit 1; }
    fi
    [ -f "$COPY/talus-upgrade.sh" ] || { echo "talus-upgrade: the safety copy at $COPY has no copy of this script" >&2; exit 1; }
    exec bash "$COPY/talus-upgrade.sh" --part2-rollback --work "$COPY" --install-dir "$INSTALL" -- "$@"
  fi

  if [ -f "$MARK" ]; then
    W="$(sed -n 1p "$MARK")"
    # A copy that was never finished means nothing was changed: there is nothing to put back, so
    # this is said plainly, and the administrator is not sent to --rollback.
    if [ "$(mark_says "$W" "$INSTALL")" = "unchanged" ]; then mark_unchanged "$W"; exit 1; fi
    if work_is_running "$W"; then
      echo "talus-upgrade: an upgrade is running on this server now. Follow it with:  tail -f $W/upgrade.log" >&2
    else
      echo "talus-upgrade: an earlier upgrade did not finish. Put the old release back first:" >&2
      echo "    sudo bash $W/talus-upgrade.sh --rollback" >&2
      echo "Going back puts the server as it was when that upgrade began; anything entered since then is lost." >&2
      echo "If the server was instead repaired by hand and passes scripts/talus-doctor.sh, this notice is the file" >&2
      echo "$MARK: delete it, then run the upgrade again." >&2
    fi
    exit 1
  fi

  for t in python3 tar; do command -v "$t" >/dev/null 2>&1 || { echo "talus-upgrade: $t is needed and was not found" >&2; exit 1; }; done
  STAMP="$(date '+%Y%m%d-%H%M%S')"
  WORK="$(dirname "$INSTALL")/$(basename "$INSTALL").upgrade-$STAMP"
  # A plain mkdir: it fails if anything is already there, so nobody can have prepared this place.
  mkdir "$WORK" 2>/dev/null || { WORK=""; echo "talus-upgrade: cannot create the work folder beside the install ($(dirname "$INSTALL"))" >&2; exit 1; }
  chmod 700 "$WORK"

  UNPACKED_HERE=0; GIT_REF=""
  if [ -n "$TARBALL" ] && [ ! -f "$TARBALL" ] && [ -d "$INSTALL/.git" ]; then
    # A git checkout: the argument is the release's tag. Only a plain version tag is taken, so the
    # word can never be read by git as an option or as some other kind of name.
    GIT_REF="$TARBALL"; TARBALL=""
    printf '%s' "$GIT_REF" | grep -qE '^v[0-9]+\.[0-9]+\.[0-9]+([.+-][0-9A-Za-z.+-]*)?$' \
      || entry_die "'$GIT_REF' is neither a file nor a release tag like v1.2.3"
    command -v git >/dev/null 2>&1 || entry_die "git is needed and was not found"
    if ! owner_git rev-parse -q --verify "refs/tags/$GIT_REF^{commit}" >/dev/null 2>&1; then
      echo "talus-upgrade: the tag $GIT_REF is not in this checkout yet; fetching tags from its remote"
      owner_git fetch --tags --quiet 2>&1 | sed 's/^/    /'
      owner_git rev-parse -q --verify "refs/tags/$GIT_REF^{commit}" >/dev/null 2>&1 \
        || entry_die "there is no tag $GIT_REF in this checkout or at its remote"
    fi
    [ -z "$E_SHA" ] || entry_die "--sha256 checks a tarball; for a tag, give --commit with the commit from the release page"
    commit="$(owner_git rev-parse "refs/tags/$GIT_REF^{commit}" 2>/dev/null)"
    [ -n "$commit" ] || entry_die "the tag $GIT_REF could not be read"
    echo "talus-upgrade: the tag $GIT_REF"
    echo "  commit: $commit"
    confirm_source "the tag's commit" "$commit" "$E_COMMIT" "--commit"
    owner_git archive --format=tar --prefix=release/ "refs/tags/$GIT_REF" > "$WORK/release.tar" 2>/dev/null \
      || entry_die "the tag $GIT_REF could not be read out of the checkout"
    verdict="$(tar_is_safe "$WORK/release.tar")"
    case "$verdict" in "OK release") : ;; *) entry_die "the tag's files are refused: ${verdict#ERR }" ;; esac
    tar -xf "$WORK/release.tar" -C "$WORK" --no-same-owner --no-same-permissions 2>/dev/null \
      && rm -f "$WORK/release.tar" || entry_die "the tag $GIT_REF could not be unpacked"
    RELEASE="$WORK/release"; UNPACKED_HERE=1
  elif [ -n "$TARBALL" ]; then
    [ -f "$TARBALL" ] || entry_die "no such file: $TARBALL"
    TARBALL="$(cd "$(dirname "$TARBALL")" && pwd)/$(basename "$TARBALL")"
    [ -z "$E_COMMIT" ] || entry_die "--commit checks a tag; for a tarball, give --sha256 with the checksum from the release page"
    sum="$( (sha256sum "$TARBALL" 2>/dev/null || shasum -a 256 "$TARBALL" 2>/dev/null) | cut -d' ' -f1)"
    [ -n "$sum" ] || entry_die "the tarball's SHA-256 could not be worked out (sha256sum was not found)"
    echo "talus-upgrade: $(basename "$TARBALL"), $(wc -c < "$TARBALL" | tr -d ' ') bytes"
    echo "  SHA-256: $sum"
    confirm_source "the tarball's SHA-256" "$sum" "$E_SHA" "--sha256"
    verdict="$(tar_is_safe "$TARBALL")"
    case "$verdict" in
      "OK "*) top="${verdict#OK }" ;;
      *) entry_die "this archive is refused: ${verdict#ERR }" ;;
    esac
    mkdir "$WORK/unpack" || entry_die "cannot unpack beside the install"
    tar -xzf "$TARBALL" -C "$WORK/unpack" --no-same-owner --no-same-permissions 2>/dev/null \
      || entry_die "the archive could not be unpacked (a damaged download?)"
    mv "$WORK/unpack/$top" "$WORK/release" && rmdir "$WORK/unpack" || entry_die "the archive's layout is not a release's"
    RELEASE="$WORK/release"; UNPACKED_HERE=1
  else
    # Run from a release the administrator unpacked: by running its script they have already chosen
    # to trust it, and there is nothing left here to compare.
    [ -z "$E_SHA$E_COMMIT" ] || entry_die "--sha256 and --commit check a release this command unpacks itself. This release is already unpacked: check the tarball with sha256sum before unpacking it."
    RELEASE="$(cd "$SELF_DIR/.." && pwd)"
    [ "$RELEASE" != "$INSTALL" ] && [ -f "$RELEASE/install.sh" ] \
      || entry_die "say which release to upgrade to: a tarball (talus-X.Y.Z.tar.gz), or on a git checkout its tag (vX.Y.Z)"
  fi
  [ -f "$RELEASE/scripts/talus-upgrade.sh" ] \
    || entry_die "that release has no upgrade command of its own. Upgrade to it by hand: docs/upgrade-runbook.md."
  cp "$RELEASE/scripts/talus-upgrade.sh" "$WORK/talus-upgrade.sh" && chmod 700 "$WORK/talus-upgrade.sh" \
    || entry_die "cannot write to the work folder"
  exec bash "$WORK/talus-upgrade.sh" --part2 --work "$WORK" --install-dir "$INSTALL" --release-dir "$RELEASE" \
    --tarball "${TARBALL:--}" --git-ref "${GIT_REF:--}" --unpacked-here "$UNPACKED_HERE" -- "$@"
}

# ---------------------------------------------------------------------------------------------------
# Shared by the parts below
# ---------------------------------------------------------------------------------------------------

dc() { ( cd "$INSTALL" && docker compose --profile edge "$@" ); }

json_version() { python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1]))["version"])
except Exception: print("")' "$1/web/package.json" 2>/dev/null; }

# "newer" / "same" / "older" / "unknown": is $2 a later release than $1?
version_order() { python3 -c 'import re,sys
def k(v):
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(.*)$", v)
    return None if not m else (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4) == "", m.group(4))
a, b = k(sys.argv[1]), k(sys.argv[2])
print("unknown" if a is None or b is None else "newer" if b > a else "same" if b == a else "older")' "$1" "$2"; }

api_pin() { awk '$1=="image:" && $2 ~ /talus-api@sha256:/ {print $2; exit}' "$1/docker-compose.yml" 2>/dev/null; }

# The highest migration number a release carries, as a plain integer ("" if it cannot be read).
tree_head() {
  h="$(ls "$1"/db/migrations/V*.sql 2>/dev/null | sed 's|.*/V||; s|__.*||' | grep -E '^[0-9]+$' | sort -n | tail -1)"
  [ -n "$h" ] && printf '%s' "$((10#$h))"
}
db_head() {
  u="$(envval "$INSTALL" POSTGRES_USER)"; d="$(envval "$INSTALL" POSTGRES_DB)"
  h="$(dc exec -T postgres psql -U "${u:-talus}" -d "${d:-talusgis}" -tAX \
        -c "SELECT version FROM public.flyway_schema_history WHERE success ORDER BY installed_rank DESC LIMIT 1" 2>/dev/null | tr -d '[:space:]')"
  case "$h" in ''|*[!0-9]*) printf '%s' "$h" ;; *) printf '%s' "$((10#$h))" ;; esac
}

# A throwaway container off an image this server already has (the database's own), with no network,
# to read and write volumes. No extra image is fetched for it.
helper() { docker run --rm --network none --user 0 --entrypoint sh "$@"; }

# One line that changes if any file in a folder or volume is added, removed, resized, re-owned or
# re-moded. Contents are not read (the copy command's own result is trusted for those), so this is
# quick even on a large database.
fingerprint() { # <volume name or absolute path>
  helper -v "$1":/x:ro "$HELPER_IMG" -c 'cd /x && { stat -c "%u|%g|%a" . ; find . -mindepth 1 \( -type f -printf "%P|%U|%G|%m|f|%s\n" \) -o \( -printf "%P|%U|%G|%m|%y|%l\n" \) | LC_ALL=C sort; } | sha256sum | cut -d" " -f1' 2>/dev/null
}

set_state() { printf '%s\n' "$1" > "$WORK/STATE"; }

# Does the sign-in service answer at its address, asked the way a browser asks it? A name is asked
# for at this machine itself; an address is used as it is. Checked here as well as by the doctor,
# because the release being put back may carry a doctor from before it had this line.
signin_answers() {
  issuer="$(envval "$INSTALL" KEYCLOAK_ISSUER)"
  [ -n "$issuer" ] || return 0
  ihost="$(printf '%s' "$issuer" | sed -E 's|^[a-z]+://([^/:]+).*|\1|')"
  iport="$(printf '%s' "$issuer" | sed -nE 's|^[a-z]+://[^/:]+:([0-9]+).*|\1|p')"
  case "$issuer" in https://*) iport="${iport:-443}" ;; *) iport="${iport:-80}" ;; esac
  if printf '%s' "$ihost" | grep -qE '^[0-9.]+$'; then
    scode="$(curl -sk -o /dev/null -m 8 -w '%{http_code}' "$issuer/.well-known/openid-configuration" 2>/dev/null)"
  else
    scode="$(curl -sk -o /dev/null -m 8 -w '%{http_code}' --resolve "$ihost:$iport:127.0.0.1" "$issuer/.well-known/openid-configuration" 2>/dev/null)"
  fi
  [ "$scode" = "200" ]
}

# talus-doctor and the sign-in service, repeated until both pass or the time is up. Services need a
# minute or two after a start, and nobody can sign in until the sign-in service has finished starting.
doctor_until_ok() { # <seconds>
  t0=$SECONDS
  while :; do
    out="$(cd "$INSTALL" && bash scripts/talus-doctor.sh 2>&1)"; rc=$?
    signin=1; signin_answers && signin=0
    if [ "$rc" -eq 0 ] && [ "$signin" -eq 0 ]; then
      printf '%s\n' "$out" | grep -E '^summary:|^RESULT:'; say "  the sign-in service answers"; return 0
    fi
    if [ $((SECONDS - t0)) -ge "$1" ]; then
      printf '%s\n' "$out"
      [ "$signin" -eq 0 ] || say "  FAIL  the sign-in service does not answer at its address — nobody can sign in"
      return 1
    fi
    if [ "$rc" -eq 0 ]; then say "  the sign-in service is not answering yet; checking again in 10 s"
    else say "  not passing yet ($(printf '%s\n' "$out" | grep -c '^  FAIL ') FAIL lines); checking again in 10 s"; fi
    sleep 10
  done
}

# Show the log as it grows until the detached part ends; pass Ctrl-C on once as a request to stop.
follow() {
  ( trap '' INT; exec tail -n +1 -f "$LOG" 2>/dev/null ) &
  TAILPID=$!
  ASKED=0
  trap 'if [ "$ASKED" -eq 0 ]; then ASKED=1; [ -n "${WPID:-}" ] && kill -TERM "$WPID" 2>/dev/null; echo; echo "(Ctrl-C: the step in progress will finish, then the old release is put back. Closing this window is safe: the work goes on, and the log is $LOG)"; fi' INT
  i=0; while [ ! -s "$WORK/PID" ] && [ "$i" -lt 40 ]; do sleep 0.5; i=$((i+1)); done
  WPID="$(cat "$WORK/PID" 2>/dev/null)"
  while [ -n "$WPID" ] && kill -0 "$WPID" 2>/dev/null; do sleep 1; done
  sleep 1; kill "$TAILPID" 2>/dev/null; wait "$TAILPID" 2>/dev/null
  trap - INT
  rc="$(cat "$WORK/RESULT" 2>/dev/null)"
  case "$rc" in 0|3|4) return "$rc" ;; *) echo "talus-upgrade: the detached part ended without a result — read $LOG" >&2; return 4 ;; esac
}

launch() { # <worker flag>
  : > "$LOG"; chmod 600 "$LOG"
  rm -f "$WORK/PID" "$WORK/RESULT"
  setsid bash "$WORK/talus-upgrade.sh" "$1" "$WORK" </dev/null >>"$LOG" 2>&1 &
  follow
}

# ---------------------------------------------------------------------------------------------------
# Part 2 — the checks and the question, in the terminal. Nothing on the server changes here.
# ---------------------------------------------------------------------------------------------------

refuse() {
  echo >&2; echo "REFUSED — nothing on this server was changed." >&2; echo "  $*" >&2
  [ -n "${WORK:-}" ] && [ -d "$WORK" ] && rm -rf "$WORK"
  exit 1
}

part2() {
  WORK="" INSTALL="" RELEASE="" TARBALL="-" GIT_REF="-" UNPACKED_HERE=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --work) WORK="$2"; shift 2 ;;
      --install-dir) INSTALL="$2"; shift 2 ;;
      --release-dir) RELEASE="$2"; shift 2 ;;
      --tarball) TARBALL="$2"; shift 2 ;;
      --git-ref) GIT_REF="$2"; shift 2 ;;
      --unpacked-here) UNPACKED_HERE="$2"; shift 2 ;;
      --) shift; break ;;
      *) echo "talus-upgrade: internal argument not understood: $1" >&2; exit 2 ;;
    esac
  done
  PLUS="" WITH_FILES=0 NO_ROLLBACK=0 YES=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --plus)        [ $# -ge 2 ] || { rm -rf "$WORK"; echo "--plus needs the bundle's path" >&2; exit 2; }; PLUS="$2"; shift 2 ;;
      --sha256|--commit) [ $# -ge 2 ] || { rm -rf "$WORK"; echo "$1 needs a value" >&2; exit 2; }; shift 2 ;;   # settled before the hand-over
      --install-dir) shift 2 ;;
      --with-files)  WITH_FILES=1; shift ;;
      --no-rollback) NO_ROLLBACK=1; shift ;;
      --yes)         YES=1; shift ;;
      *) rm -rf "$WORK"; echo "talus-upgrade: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
  done
  MARK="$INSTALL/$MARK_NAME"; LOG="$WORK/upgrade.log"
  trap 'echo; echo "Stopped. Nothing on this server was changed."; rm -rf "$WORK"; exit 1' INT TERM

  step "Checking before anything is touched"
  for t in docker jq python3 rsync tar setsid df curl; do
    command -v "$t" >/dev/null 2>&1 || refuse "$t is needed and was not found on this server."
  done
  docker compose version >/dev/null 2>&1 || refuse "docker compose (the v2 plugin) was not found."

  MODE="$(envval "$INSTALL" TALUS_INSTALL_MODE)"
  case ",$MODE," in
    *,demo,*) refuse "this server was installed with the retired --demo flag and cannot be upgraded in place." ;;
    *,edge,*) : ;;
    *) refuse "this server was installed without the portal (its recorded mode is '${MODE:-none}'), and the check this command relies on needs the portal. Upgrade it by hand: docs/upgrade-runbook.md." ;;
  esac
  FLAGS="--edge"
  case ",$MODE," in *,tls-internal,*) FLAGS="$FLAGS --tls-internal" ;; esac
  [ "$GIT_REF" != "-" ] || GIT_REF=""
  if [ -d "$INSTALL/.git" ]; then
    [ -n "$GIT_REF" ] || refuse "this install is a git checkout, so it is upgraded with git: give the release's tag in place of a tarball, for example  sudo scripts/talus-upgrade.sh v1.2.3"
    command -v runuser >/dev/null 2>&1 || [ "$(uid_of "$INSTALL")" = "0" ] || command -v sudo >/dev/null 2>&1 \
      || refuse "runuser (or sudo) is needed to run git as the owner of the install folder."
  fi
  say "  install: $INSTALL   (installed with: ./install.sh $FLAGS)"

  # The release: is it one, and is it newer?
  for f in install.sh docker-compose.yml scripts/talus-setup.sh scripts/talus-doctor.sh web/dist/index.html web/package.json; do
    [ -f "$RELEASE/$f" ] || refuse "this is not a Talus release ($f is missing from it)."
  done
  NEW_PIN="$(api_pin "$RELEASE")"; OLD_PIN="$(api_pin "$INSTALL")"
  [ -n "$NEW_PIN" ] || refuse "this is not a Talus release (its docker-compose.yml names no api image by digest)."
  OLD_VER="$(json_version "$INSTALL")"; NEW_VER="$(json_version "$RELEASE")"
  [ -n "$NEW_VER" ] || refuse "this is not a Talus release (its version cannot be read)."
  case "$(version_order "${OLD_VER:-0.0.0}" "$NEW_VER")" in
    newer) : ;;
    same)  refuse "this server is already on $OLD_VER." ;;
    older) refuse "this server is on $OLD_VER and the release given is $NEW_VER. Going to an older release is not supported." ;;
    *)     refuse "the versions cannot be compared (installed '$OLD_VER', given '$NEW_VER')." ;;
  esac
  if [ "$TARBALL" != "-" ]; then
    say "  release: $NEW_VER  ($(basename "$TARBALL"))"
  elif [ -n "$GIT_REF" ]; then
    say "  release: $NEW_VER  (the tag $GIT_REF)"
    changed="$(owner_git status --porcelain --untracked-files=no 2>/dev/null)"
    if [ -n "$changed" ]; then
      say "  $(printf '%s\n' "$changed" | wc -l | tr -d ' ') tracked files in this checkout differ from the installed release. The upgrade replaces them"
      say "  with the release's (your versions stay in the safety copy):"
      printf '%s\n' "$changed" | head -12 | sed 's/^/      /'
      [ "$(printf '%s\n' "$changed" | wc -l)" -le 12 ] || say "      …"
    fi
  else
    say "  release: $NEW_VER  (unpacked at $RELEASE)"
  fi
  say "  from $OLD_VER to $NEW_VER"

  # The server as it is now.
  step "The server must pass its own check first"
  out="$(cd "$INSTALL" && bash scripts/talus-doctor.sh 2>&1)"; rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '%s\n' "$out" | grep -E '^  FAIL ' >&2
    refuse "talus-doctor reports the problems above. A server that fails its check before an upgrade cannot be judged after it. Fix them, or upgrade by hand (docs/upgrade-runbook.md)."
  fi
  printf '%s\n' "$out" | grep -E '^summary:'
  # The upgraded server is judged by the doctor and by whether the sign-in service answers, so the
  # server as it is now must pass both. The installed doctor may not ask the second question.
  signin_answers \
    || refuse "the sign-in service does not answer at its address, so nobody can sign in now. The upgrade is judged afterwards by the same question, and would be put back for it. Get sign-in working first, then run this again."
  say "  the sign-in service answers"

  CFG="$(dc config --format json 2>/dev/null)"
  PROJECT="$(printf '%s' "$CFG" | jq -r '.name // empty' 2>/dev/null)"
  [ -n "$PROJECT" ] || refuse "docker compose could not read this install's configuration."
  HEAD_DB="$(db_head)"; HEAD_NEW="$(tree_head "$RELEASE")"
  for h in "$HEAD_DB" "$HEAD_NEW"; do
    case "$h" in
      ''|*[!0-9]*) refuse "the database's migration number or the release's cannot be read (database '$HEAD_DB', release '$HEAD_NEW')." ;;
    esac
  done
  [ "$HEAD_NEW" -ge "$HEAD_DB" ] || refuse "the database is at migration $HEAD_DB and this release ends at $HEAD_NEW: it is older than what is installed."
  say "  database at migration $HEAD_DB; the release ends at $HEAD_NEW"

  # Talus+.
  HAS_PLUS=0; [ -f "$INSTALL/compose.plus.fragment.yml" ] && HAS_PLUS=1
  if [ "$HAS_PLUS" -eq 1 ]; then
    step "Talus+"
    [ -n "$PLUS" ] || refuse "this server has Talus+, and an upgrade replaces its web app, so the Talus+ bundle for $NEW_VER must be given:  --plus /path/to/talus-plus-<version>.tar.gz"
    [ -f "$PLUS" ] || refuse "no such bundle: $PLUS"
    PLUS="$(cd "$(dirname "$PLUS")" && pwd)/$(basename "$PLUS")"
    # Putting a tarball release in place removes everything in the install folder that is not the
    # release's or the server's own settings. A bundle left there would be gone before it was needed.
    if [ -z "$GIT_REF" ]; then
      case "$(cd "$(dirname "$PLUS")" && pwd -P)/" in
        "$(cd "$INSTALL" && pwd -P)"/*) refuse "the Talus+ bundle is inside the install folder, and the upgrade replaces what is in that folder. Move it out first, for example:  mv $PLUS $(dirname "$INSTALL")/   and give its new place to --plus." ;;
      esac
    fi
    ( cd "$INSTALL" && bash scripts/talus-setup.sh --plus "$PLUS" --check ) || refuse "the Talus+ bundle did not pass its signature and checksum check (above)."
    BASE="$(python3 -c 'import sys,tarfile
try:
    with tarfile.open(sys.argv[1], "r:*") as t:
        for m in t:
            if m.name.endswith("/BASE_IMAGE_REF") and m.isfile():
                print(t.extractfile(m).read().decode().strip()); break
except Exception: pass' "$PLUS")"
    [ -n "$BASE" ] || refuse "the bundle does not say which release it was built for."
    [ "${BASE##*@}" = "${NEW_PIN##*@}" ] || refuse "this bundle was built for a different release than $NEW_VER. Use the bundle delivered for $NEW_VER."
    say "  the bundle is signed, intact and built for $NEW_VER"
  elif [ -n "$PLUS" ]; then
    refuse "--plus was given, and this server does not have Talus+. Install Talus+ after the upgrade with scripts/talus-setup.sh --plus."
  fi

  # Fetch the new images while the old release is still serving.
  step "Fetching the new release's images (the old release keeps serving)"
  for ref in $(awk '$1=="image:"{print $2}' "$RELEASE/docker-compose.yml" | sort -u); do
    case "$ref" in *'$'*) continue ;; esac
    if [ "$HAS_PLUS" -eq 1 ]; then case "$ref" in *talus-api@*) continue ;; esac; fi   # Talus+ runs the bundle's image
    if docker image inspect "$ref" >/dev/null 2>&1; then continue; fi
    say "  fetching $ref"
    docker pull -q "$ref" >/dev/null 2>&1 \
      || refuse "could not fetch $ref. The usual causes: this server cannot reach the registry (proxy, egress filter, no internet), or the registry wants a sign-in (docker login ghcr.io)."
  done
  say "  every image the release names is on this server"

  # What will be copied, and will it fit?
  step "The safety copy"
  PGC="$(dc ps -q postgres 2>/dev/null | head -1)"
  HELPER_IMG="$(docker inspect --format '{{.Image}}' "$PGC" 2>/dev/null)"
  [ -n "$HELPER_IMG" ] || refuse "the database's container was not found."
  : > "$WORK/VOLUMES"
  total_kb=0
  printf '%s' "$CFG" | jq -r '.volumes // {} | to_entries[] | "\(.key) \(.value.name)"' > "$WORK/volumes.all"
  while read -r key name; do
    [ -n "$key" ] || continue
    case "$key" in
      servicelogs) continue ;;                                   # logs are not state
      storagedata) [ "$WITH_FILES" -eq 1 ] || continue ;;        # the stored files: only with --with-files
    esac
    docker volume inspect "$name" >/dev/null 2>&1 || continue    # declared but never created on this server
    kb="$(helper -v "$name":/x:ro "$HELPER_IMG" -c 'du -sk /x | cut -f1' 2>/dev/null)"
    case "$kb" in ''|*[!0-9]*) refuse "the size of the volume $name could not be read." ;; esac
    printf '%s %s\n' "$key" "$name" >> "$WORK/VOLUMES"
    total_kb=$((total_kb + kb))
    say "  $key: $((kb / 1024)) MB"
  done < "$WORK/volumes.all"
  rm -f "$WORK/volumes.all"
  [ -s "$WORK/VOLUMES" ] || refuse "no volumes were found for this install."
  tree_kb="$(du -sk "$INSTALL" 2>/dev/null | cut -f1)"; tree_kb="${tree_kb:-0}"
  total_kb=$((total_kb + tree_kb))
  say "  the install folder: $((tree_kb / 1024)) MB"
  [ "$WITH_FILES" -eq 1 ] || say "  the stored files (photos, rasters, backups) stay where they are and are not copied"
  set -- $(df -Pk "$WORK" | awk 'NR==2 {print $3, $4}')
  used_kb="${1:-0}"; avail_kb="${2:-0}"
  need_kb=$((total_kb + total_kb / 10 + 524288))
  say "  the copy needs about $((total_kb / 1024)) MB; $((avail_kb / 1024)) MB are free where it goes ($(dirname "$WORK"))"
  [ "$need_kb" -le "$avail_kb" ] || refuse "not enough free disk for the safety copy: it needs about $((need_kb / 1024)) MB with its margin and $((avail_kb / 1024)) MB are free. Free some space and run this again."
  # "Percent used" the way df and the doctor count it: used over used-plus-free (a filesystem keeps
  # some blocks back, so its size is not the sum of the two).
  if [ $((used_kb + avail_kb)) -gt 0 ] && [ $(( (used_kb + total_kb) * 100 / (used_kb + avail_kb) )) -ge 93 ]; then
    refuse "the safety copy would leave this disk more than 93% full, and the server fails its own check at 95%. Free some space and run this again."
  fi

  step "The plan"
  say "  1. stop the services (the portal is down from here until the upgrade or the way back is finished)"
  say "  2. copy the install folder and the volumes above to $WORK"
  say "  3. put release $NEW_VER in place and run ./install.sh $FLAGS"
  [ "$HAS_PLUS" -eq 1 ] && say "  4. apply the Talus+ bundle"
  say "  then check the server; if the check fails, put release ${OLD_VER:-the old release} back from the copy"
  [ "$NO_ROLLBACK" -eq 1 ] && say "  (--no-rollback: a failed release is left as it is, and nothing is put back)"
  say "  This copy is not a backup. Take one first if you have not: Admin -> Backups & recovery -> Back up now."
  if [ "$YES" -ne 1 ]; then
    [ -t 0 ] || refuse "this was not run at a terminal, so the question cannot be asked. Add --yes to go ahead without it."
    printf '\nGo ahead? [y/N] '
    read -r ans || ans=""
    case "$ans" in y|Y|yes|YES|Yes) : ;; *) refuse "you answered no." ;; esac
  fi

  {
    printf 'INSTALL=%q\nRELEASE=%q\nPLUS=%q\nFLAGS=%q\nGIT_REF=%q\n' "$INSTALL" "$RELEASE" "$PLUS" "$FLAGS" "$GIT_REF"
    printf 'OLD_VER=%q\nNEW_VER=%q\nHEAD_NEW=%q\nPROJECT=%q\nHELPER_IMG=%q\n' "$OLD_VER" "$NEW_VER" "$HEAD_NEW" "$PROJECT" "$HELPER_IMG"
    printf 'HAS_PLUS=%q\nWITH_FILES=%q\nNO_ROLLBACK=%q\nUNPACKED_HERE=%q\n' "$HAS_PLUS" "$WITH_FILES" "$NO_ROLLBACK" "$UNPACKED_HERE"
  } > "$WORK/META"
  chmod 600 "$WORK/META"
  trap - INT TERM
  launch --worker
  exit $?
}

# ---------------------------------------------------------------------------------------------------
# The detached part — copy, upgrade, check, and the way back. Its output is the log.
# ---------------------------------------------------------------------------------------------------

finish() { # <result> — the last thing the detached part does
  # The log may hold what the installer printed; keep it free of anything secret-shaped, with the
  # same filter the doctor's report uses.
  if [ -f "$INSTALL/scripts/talus-doctor.sh" ] && bash "$INSTALL/scripts/talus-doctor.sh" --scrub < "$LOG" > "$LOG.scrubbed" 2>/dev/null; then
    chmod 600 "$LOG.scrubbed"; mv "$LOG.scrubbed" "$LOG"
  else
    rm -f "$LOG.scrubbed"
    echo "(This log could not be passed through the secret filter. Read it before sharing it.)" >> "$LOG"
  fi
  printf '%s\n' "$1" > "$WORK/RESULT"
  exit "$1"
}

stop_stack() {
  ids="$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT")"
  # shellcheck disable=SC2086 — a list of container ids
  [ -z "$ids" ] || docker stop $ids >/dev/null || return 1
  [ -z "$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT")" ]
}

needs_attention() {
  set_state attention
  echo
  echo "RESULT: THIS SERVER NEEDS ATTENTION."
  echo "  $*"
  echo "  The safety copy is untouched at $WORK."
  echo "  To put the old release back:  sudo bash $WORK/talus-upgrade.sh --rollback"
  echo "  This log: $LOG"
  finish 4
}

# Put the copy back and start the old release. Never interrupted: from here a request to stop is
# ignored, because half a restore is the one state worse than either release.
go_back() { # <why>
  trap '' TERM INT HUP
  WHY="$1"
  set_state going-back
  step "Putting the old release back"
  say "  why: $WHY"
  mkdir -p "$WORK/failed"
  ( dc ps -a ; echo ; dc logs --no-color --tail 400 ) > "$WORK/failed/services.txt" 2>&1
  if bash "$INSTALL/scripts/talus-doctor.sh" --scrub < "$WORK/failed/services.txt" > "$WORK/failed/services.scrubbed" 2>/dev/null; then
    mv "$WORK/failed/services.scrubbed" "$WORK/failed/services.txt"
  else
    rm -f "$WORK/failed/services.scrubbed"
    echo "(These logs could not be passed through the secret filter. Read them before sharing them.)" >> "$WORK/failed/services.txt"
  fi
  chmod -R go-rwx "$WORK/failed"
  say "  the service states and logs of the release being replaced are kept at $WORK/failed/services.txt"

  # Everything that can refuse is asked first, while the services are still as they were, so that a
  # refusal leaves the server running whatever it was running. The copy must hold every volume, and
  # still be what was taken, before any service is removed or any volume is emptied.
  docker image inspect "$HELPER_IMG" >/dev/null 2>&1 \
    || needs_attention "The image used to copy volumes is no longer on this server, so nothing was put back and no service was stopped."
  while read -r key name; do
    want="$(sed -n "s/^volume $key $name //p" "$WORK/MANIFEST" | head -1)"
    got=""; [ -d "$WORK/volumes/$key" ] && got="$(fingerprint "$WORK/volumes/$key")"
    [ -n "$want" ] && [ "$got" = "$want" ] \
      || needs_attention "The copy of $key is missing or no longer matches what was recorded when it was taken, so nothing was put back and no service was stopped."
  done < "$WORK/VOLUMES"

  ids="$(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT")"
  # shellcheck disable=SC2086
  [ -z "$ids" ] || docker rm -f $ids >/dev/null 2>&1
  [ -z "$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT")" ] \
    || needs_attention "Some services could not be stopped, so nothing was put back."

  while read -r key name; do
    say "  volume $key"
    helper -v "$name":/to -v "$WORK/volumes/$key":/from:ro "$HELPER_IMG" \
      -c 'find /to -mindepth 1 -maxdepth 1 -exec rm -rf {} + && cp -a /from/. /to/ && chown --reference=/from /to && chmod --reference=/from /to' \
      || needs_attention "Putting back the volume $key failed part way. Run the command below to try again; the copy is intact."
    want="$(sed -n "s/^volume $key $name //p" "$WORK/MANIFEST" | head -1)"
    [ "$(fingerprint "$name")" = "$want" ] \
      || needs_attention "The volume $key does not match its copy after being put back."
  done < "$WORK/VOLUMES"
  say "  the install folder"
  rsync -a --delete --exclude "/$MARK_NAME" "$WORK/tree/" "$INSTALL/" \
    || needs_attention "Putting back the install folder failed."

  step "Starting the old release"
  dc up -d >/dev/null 2>&1 || dc up -d || needs_attention "The old release's services did not start."
  if ! doctor_until_ok 300; then
    needs_attention "The old release was put back and started, but talus-doctor still reports the problems above."
  fi
  rm -f "$MARK"
  # The copy has just been put back whole, so it holds nothing the server does not. Keep the logs.
  rm -rf "$WORK/tree" "$WORK/volumes" "$WORK/release"
  set_state rolled-back
}

worker() {
  WORK="$1"
  # shellcheck disable=SC1090,SC1091
  . "$WORK/META"
  LOG="$WORK/upgrade.log"; MARK="$INSTALL/$MARK_NAME"
  echo $$ > "$WORK/PID"
  STOP=0
  trap 'STOP=1; echo "(asked to stop: this step will finish, then the old release is put back)"' TERM INT
  trap '' HUP
  T0=$SECONDS
  say "talus-upgrade — $(date -u '+%Y-%m-%d %H:%M:%SZ') — $INSTALL — from ${OLD_VER:-?} to $NEW_VER"

  # ---- stop, and take the copy. Nothing is changed yet: a failure here only restarts the services.
  set_state copying
  printf '%s\n' "$WORK" > "$MARK"
  undo_copying() { # <why>
    echo; echo "  $1"
    echo "  Nothing was changed. Removing what was copied, then starting the services again."
    # What was copied goes first. If the copy failed because the disk filled, the part that was made
    # is what fills it, and the services cannot come back healthy on a full disk.
    cd / && rm -rf "$WORK/tree" "$WORK/volumes" "$WORK/release" "$WORK/MANIFEST"
    set_state not-started
    started=1
    dc up -d >/dev/null 2>&1 || dc up -d || started=0
    # Nothing was changed, so there is nothing to put back and nothing to hold the next upgrade for.
    rm -f "$MARK"
    if doctor_until_ok 300; then
      echo; echo "RESULT: NOT UPGRADED — the server is as it was, on ${OLD_VER:-the old release}."
      echo "  $1"
      echo "  This log is all that is left of the attempt: $LOG  (remove it with: sudo rm -rf $WORK)"
      finish 3
    fi
    # These words are this path's own. The general ones speak of a safety copy and of going back,
    # and here there is no copy and nothing to go back to.
    echo
    echo "RESULT: NOT UPGRADED, AND THE SERVICES NEED ATTENTION."
    echo "  $1"
    echo "  The upgrade stopped at the safety copy, so nothing on this server was changed."
    echo "  The release that was installed${OLD_VER:+ ($OLD_VER)} is still installed, and there is nothing to put back."
    if [ "$started" -eq 1 ]; then
      echo "  The services were started again, but the server does not pass its check yet. The lines above say why."
    else
      echo "  The services did not all start again. The lines above say why."
    fi
    echo "  If the services are stopped, start them, in $INSTALL, with:  docker compose --profile edge up -d"
    echo "  Then check the server with:  sudo scripts/talus-doctor.sh"
    echo "  What was copied has been removed. This log is all that is left of the attempt: $LOG  (remove it with: sudo rm -rf $WORK)"
    finish 4
  }

  step "Stopping the services"
  stop_stack || undo_copying "The services could not be stopped."
  say "  stopped"

  step "Taking the safety copy"
  mkdir "$WORK/tree" "$WORK/volumes" || undo_copying "The work folder could not be written."
  cp -a "$INSTALL/." "$WORK/tree/" || undo_copying "The install folder could not be copied (is the disk full?)."
  rm -f "$WORK/tree/$MARK_NAME"
  say "  the install folder"
  {
    printf '%s\n' "$MAGIC"
    printf 'install_dir=%s\ntaken=%s\nfrom_version=%s\nto_version=%s\nwith_files=%s\nhelper_image=%s\n' \
      "$INSTALL" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$OLD_VER" "$NEW_VER" "$WITH_FILES" "$HELPER_IMG"
  } > "$WORK/MANIFEST"
  while read -r key name; do
    mkdir "$WORK/volumes/$key" || undo_copying "The work folder could not be written."
    helper -v "$name":/from:ro -v "$WORK/volumes/$key":/to "$HELPER_IMG" -c 'cp -a /from/. /to/ && chown --reference=/from /to && chmod --reference=/from /to' \
      || undo_copying "The volume $key could not be copied (is the disk full?)."
    a="$(fingerprint "$name")"; b="$(fingerprint "$WORK/volumes/$key")"
    [ -n "$a" ] && [ "$a" = "$b" ] || undo_copying "The copy of the volume $key does not match the volume."
    printf 'volume %s %s %s\n' "$key" "$name" "$a" >> "$WORK/MANIFEST"
    say "  volume $key  (copied and compared)"
    [ "$STOP" -eq 0 ] || undo_copying "Stopped at your request."
  done < "$WORK/VOLUMES"
  chmod 600 "$WORK/MANIFEST"
  say "  the copy is at $WORK  ($(du -sh "$WORK" 2>/dev/null | cut -f1))"
  [ "$STOP" -eq 0 ] || undo_copying "Stopped at your request."

  # ---- from here the server is being changed: any failure puts the copy back.
  failed() { # <why>
    if [ "$NO_ROLLBACK" = "1" ]; then
      set_state attention
      echo; echo "RESULT: THE NEW RELEASE FAILED, AND WAS LEFT AS IT IS (--no-rollback)."
      echo "  $1"
      echo "  To put release ${OLD_VER:-the old release} back:  sudo bash $WORK/talus-upgrade.sh --rollback"
      echo "  This log: $LOG"
      finish 4
    fi
    go_back "$1"
    echo
    echo "RESULT: NOT UPGRADED — this server is back on release ${OLD_VER:-the old release}, as it was before."
    echo "  Why release $NEW_VER was not kept: $1"
    echo "  The copy was put back and then removed. What is kept is the failed run's output:"
    echo "      $LOG"
    echo "      $WORK/failed/"
    echo "  Nothing more needs doing here. When you no longer need those files:  sudo rm -rf $WORK"
    finish 3
  }

  set_state upgrading
  step "Putting release $NEW_VER in place"
  if [ -n "${GIT_REF:-}" ]; then
    # A git checkout: every tracked file becomes the release's. Files git does not track (.env, the
    # IP-mode overlay, the Talus+ fragment, what the installer writes) are left as they are.
    owner_git checkout -f --quiet "refs/tags/$GIT_REF" 2>&1 \
      || failed "git could not check out the tag $GIT_REF."
    say "  done (git checkout of $GIT_REF)"
  else
    own="$(owner_of "$INSTALL")"
    # The three excludes are the server's own files: its secrets and settings, the IP-mode overlay,
    # and the Talus+ fragment. Everything else becomes the release's.
    rsync -a --delete --chown="$own" --exclude "/.env" --exclude "/docker-compose.override.yml" \
      --exclude "/compose.plus.fragment.yml" --exclude "/$MARK_NAME" "$RELEASE/" "$INSTALL/" \
      || failed "The new release's files could not be put in place."
    say "  done"
  fi
  [ "$STOP" -eq 0 ] || failed "Stopped at your request."

  step "Running the installer:  ./install.sh $FLAGS"
  # shellcheck disable=SC2086 — FLAGS is the installer's own flag list
  ( cd "$INSTALL" && ./install.sh $FLAGS ) </dev/null
  rc=$?
  [ "$rc" -eq 0 ] || failed "The installer ended with an error (exit $rc); its output is above."
  [ "$STOP" -eq 0 ] || failed "Stopped at your request."

  if [ "$HAS_PLUS" = "1" ]; then
    step "Applying the Talus+ bundle"
    ( cd "$INSTALL" && bash scripts/talus-setup.sh --plus "$PLUS" ) </dev/null
    rc=$?
    [ "$rc" -eq 0 ] || failed "Applying the Talus+ bundle ended with an error (exit $rc); its output is above."
    [ "$STOP" -eq 0 ] || failed "Stopped at your request."
  fi

  set_state checking
  step "Checking the upgraded server"
  doctor_until_ok 300 || failed "talus-doctor reports the problems above on the new release."
  head_now="$(db_head)"
  [ "$head_now" = "$HEAD_NEW" ] || failed "The database is at migration '$head_now' and the release ends at $HEAD_NEW."
  say "  database at migration $head_now, the release's last"
  want_img="$(dc config --format json 2>/dev/null | jq -r '.services.api.image // empty')"
  want_id="$(docker image inspect --format '{{.Id}}' "$want_img" 2>/dev/null)"
  run_id="$(docker inspect --format '{{.Image}}' "$(dc ps -q api 2>/dev/null | head -1)" 2>/dev/null)"
  [ -n "$want_id" ] && [ "$run_id" = "$want_id" ] || failed "The api is not running the image this release names."
  say "  the api runs the image the release names"
  [ "$STOP" -eq 0 ] || failed "Stopped at your request."

  # ---- kept.
  rm -f "$MARK"
  set_state upgraded
  [ "$UNPACKED_HERE" = "1" ] && rm -rf "$WORK/release"
  for d in "$(dirname "$INSTALL")/$(basename "$INSTALL")".upgrade-*; do
    [ "$d" != "$WORK" ] || continue
    if copy_is_ours "$d" "$INSTALL"; then rm -rf "$d" && say "  removed the copy from the upgrade before this one: $d"; fi
  done
  echo
  echo "RESULT: UPGRADED — this server is on release $NEW_VER.  ($(( (SECONDS - T0) / 60 ))m $(( (SECONDS - T0) % 60 ))s)"
  echo "  Sign in and open a layer, a map and a record with a photo."
  echo "  The safety copy of release ${OLD_VER:-the old release} is kept at $WORK  ($(du -sh "$WORK" 2>/dev/null | cut -f1))."
  echo "  It holds the databases and .env, and only root can read it. It is removed by the next upgrade, or now with:"
  echo "      sudo rm -rf $WORK"
  echo "  To go back to ${OLD_VER:-the old release} later (everything entered from now on would be lost):"
  echo "      sudo scripts/talus-upgrade.sh --rollback"
  finish 0
}

# ---------------------------------------------------------------------------------------------------
# Going back by hand, later
# ---------------------------------------------------------------------------------------------------

part2_rollback() {
  WORK="" INSTALL="" YES=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --work) WORK="$2"; shift 2 ;;
      --install-dir) INSTALL="$2"; shift 2 ;;
      --) shift; break ;;
      *) echo "talus-upgrade: internal argument not understood: $1" >&2; exit 2 ;;
    esac
  done
  while [ $# -gt 0 ]; do
    case "$1" in
      --yes) YES=1; shift ;;
      --install-dir) shift 2 ;;
      *) echo "talus-upgrade: unknown option with --rollback: $1" >&2; exit 2 ;;
    esac
  done
  LOG="$WORK/rollback.log"; MARK="$INSTALL/$MARK_NAME"
  copy_is_ours "$WORK" "$INSTALL" || { echo "talus-upgrade: $WORK is not a safety copy of $INSTALL" >&2; exit 1; }
  if work_is_running "$WORK"; then
    echo "talus-upgrade: an upgrade or a way back is running now. Follow it with:  tail -f $LOG" >&2; exit 1
  fi
  STATE="$(cat "$WORK/STATE" 2>/dev/null)"
  FROM="$(sed -n 's/^from_version=//p' "$WORK/MANIFEST")"; TO="$(sed -n 's/^to_version=//p' "$WORK/MANIFEST")"
  TAKEN="$(sed -n 's/^taken=//p' "$WORK/MANIFEST")"
  case "$STATE" in
    rolled-back|not-started) echo "talus-upgrade: release ${FROM:-the old release} was already put back from this copy; there is nothing to do." >&2; exit 1 ;;
    upgraded|upgrading|checking|going-back|attention) : ;;
    *) echo "talus-upgrade: the copy at $WORK was never completed (its state is '${STATE:-none}'), so it cannot be put back. If the services are stopped, start them with: docker compose --profile edge up -d" >&2; exit 1 ;;
  esac
  for t in docker jq rsync setsid; do command -v "$t" >/dev/null 2>&1 || { echo "talus-upgrade: $t is needed and was not found" >&2; exit 1; }; done

  step "Going back to release ${FROM:-the old release}"
  say "  The copy was taken $TAKEN, before the upgrade to $TO, and is at $WORK."
  say "  It puts back the databases, sign-in, permissions and the install folder exactly as they were then."
  if [ "$STATE" = "upgraded" ]; then
    say "  EVERYTHING ENTERED SINCE THEN WILL BE LOST: edits, new layers and maps, new accounts, shares."
    if [ "$(sed -n 's/^with_files=//p' "$WORK/MANIFEST")" = "1" ]; then
      say "  Stored files (photos, rasters, backups) go back to the copy as well."
    else
      say "  Stored files are not in the copy: a file added since stays on disk, a file deleted since stays deleted."
    fi
    say "  The newer release is not copied first. If you might want it again, take a backup before going on."
  fi
  if [ "$YES" -ne 1 ]; then
    [ -t 0 ] || { echo "talus-upgrade: not run at a terminal; add --yes to go ahead without the question" >&2; exit 1; }
    printf '\nType the word  back  to go ahead: '
    read -r ans || ans=""
    [ "$ans" = "back" ] || { echo "Nothing was changed."; exit 1; }
  fi
  printf '%s\n' "$WORK" > "$MARK"
  launch --worker-rollback
  exit $?
}

worker_rollback() {
  WORK="$1"
  # shellcheck disable=SC1090,SC1091
  . "$WORK/META"
  LOG="$WORK/rollback.log"; MARK="$INSTALL/$MARK_NAME"
  echo $$ > "$WORK/PID"
  trap '' TERM INT HUP
  say "talus-upgrade --rollback — $(date -u '+%Y-%m-%d %H:%M:%SZ') — $INSTALL — back to ${OLD_VER:-the old release}"
  go_back "asked for with --rollback"
  echo
  echo "RESULT: PUT BACK — this server is on release ${OLD_VER:-the old release}, as it was when the copy was taken."
  echo "  The copy was put back and then removed. Its log is kept: $LOG  (remove with: sudo rm -rf $WORK)"
  finish 0
}

# ---------------------------------------------------------------------------------------------------
case "${1:-}" in
  --part2)            shift; part2 "$@" ;;
  --part2-rollback)   shift; part2_rollback "$@" ;;
  --worker)           worker "$2" ;;
  --worker-rollback)  worker_rollback "$2" ;;
  *)                  entry "$@" ;;
esac
