# Talus — Upgrade runbook

**What this is:** the procedure for moving an existing Talus deployment to a newer release.
Upgrades are designed to be boring: back up, put the new version in place, re-run the
installer with the same flags. This document is that procedure plus the per-version notes
that occasionally matter. Read the target release's `CHANGELOG.md` entry **first** — when a
version needs anything beyond the standard procedure, it says so there.

**Hearing about a new release.** On GitHub, choose **Watch → Custom → Releases** on the TalusGIS/talus repository,
or follow `https://github.com/TalusGIS/talus/releases.atom`. Security fixes go to the latest release only.

> **Rule zero: a backup must visibly complete before any upgrade.** Use **Admin → Backups & recovery →
> "Back up now"** and wait for the new `ok` row — or take the dumps by hand (see
> `dr-restore-runbook.md`). If your host is a VM, a hypervisor snapshot on top costs one
> click and makes the whole upgrade trivially reversible. Do this even for "trivial"
> upgrades; the one you skip is the one that bites.

---

## The upgrade command

Releases after v1.2.0 carry a command that does the upgrade for you and puts the old release back if the new
one fails its check. Take the backup first (rule zero), then run it from the install folder:

```
sudo scripts/talus-upgrade.sh /path/to/talus-X.Y.Z.tar.gz
```

If you installed with `git clone`, give it the release's tag in place of a tarball:

```
sudo scripts/talus-upgrade.sh vX.Y.Z
```

On a server with Talus+, add the bundle for the new release to either form:

```
sudo scripts/talus-upgrade.sh /path/to/talus-X.Y.Z.tar.gz --plus /path/to/talus-plus-X.Y.Z.tar.gz
```

**The first time.** A server on v1.2.0 or earlier does not have the command yet, so run the new release's copy
from the install folder (`talus/` is your install folder). This once, you are running the new release's own
script before anything has checked it, so check it yourself first: compare `sha256sum talus-X.Y.Z.tar.gz`, or on
a git checkout `git rev-parse vX.Y.Z^{commit}`, with the value on the release's page. From a tarball, unpack the
new release beside the install:

```
mkdir talus-X.Y.Z && tar xzf talus-X.Y.Z.tar.gz -C talus-X.Y.Z --strip-components 1
cd talus && sudo ../talus-X.Y.Z/scripts/talus-upgrade.sh
```

On a git checkout, take the one file from the new tag:

```
cd talus && git fetch --tags && git show vX.Y.Z:scripts/talus-upgrade.sh > ../talus-upgrade.sh
sudo bash ../talus-upgrade.sh vX.Y.Z
```

**What it does, in order:**

1. **Asks whether the release is the real one.** Before anything from the release is unpacked or run, it shows
   the tarball's SHA-256 (on a git checkout, the tag's commit) and asks you to confirm it against the release's
   page, which shows the checksum beside `talus-X.Y.Z.tar.gz` and the commit beside the tag. Give
   `--sha256 <checksum>` or `--commit <commit>` and it compares for you and refuses on a mismatch.
2. **Checks, changing nothing.** The server must pass `scripts/talus-doctor.sh` as it is, and its sign-in page
   must answer. The release must be
   newer than the one installed. On Talus+ the bundle must be signed, intact and built for that release. The
   release's images are fetched while the old release keeps serving. The safety copy must fit on the disk. It
   then shows its plan and asks before it starts.
3. **Stops the services and takes a safety copy:** the install folder with `.env`, and the database, sign-in and
   authorization volumes, into one folder beside the install that only root can read.
4. **Upgrades:** puts the release in place, runs the installer with the flags the server was installed with, and
   applies the Talus+ bundle.
5. **Checks the result:** the doctor passes, the sign-in service answers, the database is at the release's last
   migration, and the api runs the image the release names.
6. **If the installer, the bundle or the check fails,** it puts the copy back, starts the old release, tells you
   why the new one was not kept, and keeps the failed run's output for a support request.

**What to know before you run it:**

- **The portal is down from step 3 until the end.** On a small server that is about a minute. A large database
  takes longer to copy, and a release that fails its check is given up to five minutes to come up before the
  old one is put back.
- **The safety copy is not a backup.** It is on the same disk as the server. Rule zero still applies.
- **Going back loses what was entered in between:** anything saved after the new release started and before the
  copy was put back.
- **Stored files (photos, rasters, backups) are not copied.** An upgrade does not change them. A file added in
  between stays on disk, and a file deleted in between stays deleted. Add `--with-files` to copy them too, if
  you have the disk. Going back then puts the files back as they were: every photo, raster and **backup** added since is
  deleted from this server, and on Talus+ the license goes back to the one that was there. Keep any backup you want off
  this server first.
- **The server still needs to reach the image registry.** Docker fetches the release's images as it does on an
  install. The command downloads nothing else, except on a git checkout, where it fetches the tag from the
  checkout's own remote if the tag is not there yet. It also makes sure that every image the server uses now is there,
  any that your own `docker-compose.override.yml` names among them. If one is missing and cannot be fetched, it names the
  image and does not begin.
- **On a git checkout, every tracked file becomes the release's.** If you changed a tracked file, the command
  lists it before it asks, and your version stays in the safety copy.
- **On a server installed by IP address,** the upgrade replaces `docker-compose.override.yml` with the release's own. If
  you added anything to that file, add it again afterwards; your version is in the safety copy.
- **Ctrl-C asks it to stop:** the step in progress finishes, then the old release is put back. With `--no-rollback`,
  once the installer has started, the new release is left as it is. If your session drops, the work carries on without it,
  and the log beside the copy says how it ended.
- **One run at a time.** If you leave the command waiting at its question, it checks the server again when you answer.
  If the server has changed or no longer passes its check, the command stops and changes nothing. An empty file named
  `.<install folder>.upgrade-lock` stays beside the install folder; it is how two runs are kept apart.
- **If the power fails in the first seconds of an upgrade,** only the services were stopped. Run the command again and
  it says what to do: start the services, check the server, and remove the notice. There is nothing to put back.
- **Going back later.** The copy is kept until the next upgrade. `sudo scripts/talus-upgrade.sh --rollback` puts
  it back, after telling you that everything entered since the upgrade will be lost. The old release's container images
  are needed: the command fetches any that were cleaned up, if the server can reach the registry. On Talus+, keep the
  previous bundle until you are sure of the new release, because its image is in no registry.
- **The copy holds your databases and `.env`.** The command prints where it is and how large. If a backup tool
  copies that part of the disk, it will carry the copy with it. Remove the copy with the `rm` line the command
  prints once you are sure of the new release.
- `--no-rollback` leaves a failed release in place for inspection; `--yes` skips both questions, so use it only
  together with `--sha256` or `--commit`, or after checking the release yourself.
- **After `--no-rollback` and a repair by hand,** every later upgrade stops with *"an earlier upgrade did not
  finish"*. That notice is the file `.talus-upgrade-in-progress` in the install folder. Once the server passes
  `sudo scripts/talus-doctor.sh`, delete that file and run the upgrade again. Going back instead puts the server as it was
  when that upgrade began, and anything entered since is lost.

**When the command does not apply,** it says so and changes nothing. Use the procedure below if the server was
installed without the portal, or if it does not pass the doctor before the upgrade.

---

## The standard procedure, by hand

These are the same steps the command takes, without the safety copy or the way back.

1. **Back up** (rule zero above). Confirm the `ok` row / non-zero dump before proceeding.
2. **Put the new release in place.** Your install directory is a checkout or unpacked
   tarball of the release; `.env` is the one file that is *yours*.
   - **Git checkout:** `git fetch && git checkout vX.Y.Z`. On a server with Talus+, put the community web
     app back first, or the checkout stops on changed files: `git checkout -- web/dist && git fetch && git
     checkout vX.Y.Z`. Step 5 applies the Talus+ bundle again.
   - **Tarball:** unpack the new release beside the old tree, then overlay it (the release
     tarball is named without the `v`, `talus-X.Y.Z.tar.gz`; `talus/` below is your install
     directory, whatever you called it):
     ```
     mkdir talus-X.Y.Z && tar xzf talus-X.Y.Z.tar.gz -C talus-X.Y.Z --strip-components 1
     rsync -a --delete --exclude '.env' --exclude 'docker-compose.override.yml' \
       --exclude 'compose.plus.fragment.yml' talus-X.Y.Z/ talus/
     ```
     `tar -C` needs the directory to exist, hence the `mkdir`.
     All three excludes are load-bearing. `.env` is your secrets and settings.
     `compose.plus.fragment.yml` exists on Talus+ installs: `.env` names it, so without the
     exclude this step deletes it and the installer in step 3 stops with "no such file" (the
     stack keeps running, and re-applying the plus bundle restores it — but the exclude avoids
     the failure altogether). Boxes without the file are unaffected.
     `docker-compose.override.yml` exists on IP-mode installs (the setup script writes it
     when you install without a DNS name, to publish the sign-in service on `:8443`) — it is *yours*, not the
     release's, and without the exclude this step deletes it and the next upgrade breaks
     sign-in. Boxes without the file are unaffected by the exclude.
3. **Re-run the installer as root, with the same flags you installed with.** Forgotten which?
   `.env` records them: `sudo grep TALUS_INSTALL_MODE .env` (e.g. `clean,edge,tls-internal` ⇒
   `sudo ./install.sh --edge --tls-internal`).
   The installer is an upgrader by design: it applies any new database migrations, recreates
   what changed, and **never rotates your admin credential or secrets**.
   The installer also **applies the release's realm settings** to your sign-in
   system (session lifetimes, login theme, password policy — users and clients untouched) and,
   on an IP-mode box, **refreshes the IP-mode overlay** (`docker-compose.override.yml`) from the
   release so it matches the release's Caddyfile. Both are idempotent. If either warns, the
   manual forms are `sudo scripts/apply-realm-settings.sh` and `sudo scripts/talus-setup.sh` (press Enter).
4. **Verify:**
   - `sudo docker compose ps` — everything the release defines is up and healthy, and nothing
     the release *retired* is still running.
   - Sign in; open a layer, a map, and a record with a photo.
   - **Admin → Backups & recovery** loads and shows your existing backup history.
   - Optionally run the shipped verification suite: `sudo scripts/verify-invariants/run.sh` —
     every leg should PASS (a loud SKIP with its reason printed is acceptable; a FAIL is not).

A normal upgrade takes **well under a minute** of installer time; the backup is the slow part.

---

## Per-version notes

### Upgrading to v1.6.0

- **From 1.5.1, 1.5.0, 1.4.0, any 1.3 release, 1.2.0 or any 1.1 release, with `scripts/talus-upgrade.sh` or by the standard procedure above.**
  This release has no database migration of its own. Back up first all the same, as the procedure says; the upgrade command takes its own
  safety copy. Coming from before 1.5.0, read its note below as well, and coming from before 1.3.0, that one too. The upgrade pulls a
  new api image.
- **Talus+ needs the 1.6.0 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused. With the upgrade
  command, keep the bundle outside the install folder: the upgrade replaces what is in it.
- **Talus Field updates itself.** People open it once with a signal, close it fully and open it again.
- **The portal's screens change, so tell the people who use it.** The Catalog's six buttons are now Import and New layer, Manage stays
  open after a save, and Admin's Backups page is Backups & recovery. Nothing has to be set up again. The user guides in `docs/` describe
  the screens as they are now.
- **Offboarding:** Delete is refused while a person still owns anything. Use **Transfer…** on the Users page first.

### Upgrading to v1.5.1

- **From 1.5.0, 1.4.0, any 1.3 release, 1.2.0 or any 1.1 release, with `scripts/talus-upgrade.sh` or by the standard procedure above.**
  This release has no database migration of its own. Back up first all the same, as the procedure says; the upgrade command takes its own
  safety copy. Coming from before 1.5.0, read its note below as well, and coming from before 1.3.0, that one too. The upgrade pulls a
  new api image.
- **Talus+ needs the 1.5.1 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused. With the upgrade
  command, keep the bundle outside the install folder: the upgrade replaces what is in it.
- **Talus Field updates itself.** People open it once with a signal, close it fully and open it again.

### Upgrading to v1.5.0

- **From 1.4.0, any 1.3 release, 1.2.0 or any 1.1 release, with `scripts/talus-upgrade.sh` or by the standard procedure above.** This
  release adds one database migration. It changes no record: it lets a username be used again after its person was removed. Back up
  first, as the procedure says; the upgrade command takes its own safety copy. Coming from before 1.3.0, read its note below as
  well. The upgrade pulls a new api image.
- **Save maps first; reload the portal twice afterwards.** Unsaved changes to a map that the earlier release kept in a browser are not
  offered back, and the first reload can still run the old portal. People who use Talus Field then open it once while they have a signal.
- **If you removed the `admin` account,** this upgrade does not make it again. §8 of `install-runbook.md` says how to make an administrator.
- **Talus+ needs the 1.5.0 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused. With the upgrade
  command, keep the bundle outside the install folder: the upgrade replaces what is in it.

### Upgrading to v1.4.0

- **From 1.3.2, 1.3.1, 1.3.0, 1.2.0 or any 1.1 release, with `scripts/talus-upgrade.sh` or by the standard procedure
  above.** This release adds one database migration. It changes no record: it lets a layer's style color by number
  range. Back up first, as the procedure says; the upgrade command takes its own safety copy. Coming from before
  1.3.0, read its note below as well. The upgrade pulls a new api image.
- **Talus+ needs the 1.4.0 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused.
  With the upgrade command, keep the bundle outside the install folder: the upgrade replaces what is in it.

### Upgrading to v1.3.2

- **From 1.3.1, 1.3.0, 1.2.0 or any 1.1 release, with `scripts/talus-upgrade.sh` or by the standard procedure above.**
  This release adds two database migrations. They change no record: they rebuild the index that a lookup calculation
  reads by (under a second for a layer of 300,000 records in our test) and correct three rules of calculations and
  forms. Back up first, as the procedure says; the upgrade command takes its own safety copy. Coming from before
  1.3.0, read its note below as well. The upgrade pulls a new api image.
- **Talus+ needs the 1.3.2 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused.
  With the upgrade command, keep the bundle outside the install folder: the upgrade replaces what is in it.

### Upgrading to v1.3.1

- **From 1.3.0, 1.2.0 or any 1.1 release, with `scripts/talus-upgrade.sh` or by the standard procedure above.** This
  release adds no database migration beyond 1.3.0's. Coming from before 1.3.0, read its note below as well. The
  upgrade pulls a new api image.
- **Talus+ needs the 1.3.1 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused.
  With the upgrade command, keep the bundle outside the install folder: the upgrade replaces what is in it.

### Upgrading to v1.3.0

- **From 1.1.0, 1.1.1, 1.1.2, 1.1.3 or 1.2.0, with `scripts/talus-upgrade.sh` (first time: the new release's copy) or by
  the standard procedure above.** This release adds seven database migrations, applied after the safety copy or the
  backup. The upgrade pulls a new api image.
- **Talus+ needs the 1.3.0 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused.
- **OGC API Features serves each field as its own property.** Re-point anything that read `properties.props`.
- **Edit history rows without a name.** Only for an installation that ran database pulls (see the release notes).
  Both queries only read. Run them in `psql` on the main database
  (`sudo docker compose exec -T postgres psql -U talus -d talusgis`). How many history rows have no name, by table (the
  layer registry's table is left out: its rows lack a name for another reason):

  ```sql
  SELECT t.table_name AS audit_table,
         (xpath('/row/n/text()', query_to_xml(format(
            'SELECT count(*) AS n FROM audit.%I WHERE changed_by IS NULL', t.table_name),
            false, true, '')))[1]::text::bigint AS rows_without_a_name
  FROM information_schema.tables t
  WHERE t.table_schema = 'audit' AND t.table_type = 'BASE TABLE'
    AND t.table_name <> 'layer_registry_audit'
    AND EXISTS (SELECT 1 FROM information_schema.columns c
                WHERE c.table_schema = 'audit' AND c.table_name = t.table_name AND c.column_name = 'changed_by')
  ORDER BY 2 DESC, 1;
  ```

  Then, for a table the first query names (put its name in place of `tal_xxxxxxxx_audit`), the rows, with the editor
  read from the row itself where it has one (an insert or an update; for a delete that name is not kept):

  ```sql
  SELECT a.audit_id, a.changed_at, a.operation, a.asset_id, u.username AS editor_named_by_the_row
  FROM audit.tal_xxxxxxxx_audit a
  LEFT JOIN platform.users u ON u.id::text = a.after_row->>'updated_by'
  WHERE a.changed_by IS NULL
  ORDER BY a.changed_at;
  ```

  Neither query can say which rows this fault caused: a row without a name can also come from a change made outside
  Talus. No history row is rewritten by the upgrade.

### Upgrading to v1.2.0

- **From 1.1.0, 1.1.1, 1.1.2 or 1.1.3, by the standard procedure above.** This release adds a database migration;
  the procedure applies it, after the backup its first step asks for. The upgrade pulls a new api image.
- **Talus+ needs the 1.2.0 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused.
- **After upgrading, Admin → Health asks once whether to turn on release notices.** They stay off until an
  administrator says yes.

### Upgrading to v1.1.3

- **From 1.1.0, 1.1.1 or 1.1.2, by the standard procedure above.** No database migration; the upgrade pulls a new
  api image.
- **Talus+ needs the 1.1.3 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused.

### Upgrading to v1.1.2

- **From 1.1.0 or 1.1.1, by the standard procedure above.** No database migration; the upgrade pulls a new api
  image.
- **Talus+ needs the 1.1.2 bundle.** Apply it as step 2 of **Talus+ installs** below; an earlier bundle is refused.

### Upgrading to v1.1.1

- **From 1.1.0, by the standard procedure above.** No database migration.
- **Talus+ needs the 1.1.1 bundle.** Apply it as step 2 of **Talus+ installs** below; the 1.1.0 bundle is refused.
- **No 1.1.1 bundle was issued.** Talus+ servers go straight to 1.1.2.
- **No manual edge step.** From this release the installer recreates the edge itself, so the extra command in the
  v1.1.0 note is not needed.

### Upgrading to v1.1.0

- **From 1.0.0, by the standard procedure above.** No database migration; the upgrade pulls a new api image.
- **Talus+ needs the 1.1.0 bundle.** Apply it as step 2 of **Talus+ installs** below. Its `BASE_IMAGE_REF` names this
  release's image; the 1.0.0 bundle is refused.
- **Creating a picklist now needs the publisher or administrator role.** Accounts without it keep using existing
  picklists, and nothing already created changes.
- **Recreate the edge after step 3.** The 1.1.0 installer leaves the running edge on the old Caddyfile, so on a
  server with the portal (`--edge`) run this once after the installer finishes:
  ```
  sudo docker compose --profile edge up -d --force-recreate caddy
  ```
  Talus+ servers can skip it, because applying the bundle recreates the edge. If you skip it on a Community server
  the portal works as before, and only the new header that asks search engines not to list two paths is missing.

### Upgrading to v1.0.0 or later

- **1.0.0 is installed fresh.** A server that ran a 0.9.0 beta is not upgraded in place: install 1.0.0 on a
  clean server (`install-runbook.md`). Upgrades in place, by the standard procedure above, begin with 1.0.0.
- **Why.** 1.0.0 moves the database, the sign-in server, the authorization service and the edge to current
  releases. The database's move changes the operating system under it, and a database created under the old
  one cannot simply be started on the new one.
- **Talus+ needs the 1.0.0 bundle.** Its `BASE_IMAGE_REF` names this release's image; an older bundle is
  refused.

### General notes

- **`.env` changes and the api:** if an upgrade's notes ever direct you to edit `.env`,
  recreate the api afterwards (`sudo docker compose up -d --force-recreate api`) — a plain
  `restart` does not re-read `.env`.
- **New `.env` keys:** a new version may need settings your `.env` predates. The installer
  appends the ones it can safely generate, and **prints a warning with remediation steps**
  for any it must not invent (a value that has to match existing state). Read the
  installer's output — a printed warning is an action item, not noise.
- **Downgrades are not supported.** The path backwards is the upgrade command's safety copy while it is
  kept (`--rollback`, above), your pre-upgrade backup, or a hypervisor snapshot if you took one — which is
  why rule zero exists.
- **Before and after:** `sudo scripts/talus-doctor.sh` (read-only) prints a one-page report — services,
  disk, clock, edge, certificate, migration head, last backup. Run it before you start, so you know
  the install was healthy going in, and again at the end; a FAIL line says what to do.

---

## If you apply database migrations by hand

The installer applies migrations for you and recreates the services that need it — prefer
it. If you instead run `sudo docker compose run --rm flyway migrate` directly, two rules:

1. **Back up first** (rule zero), and confirm the new version row in `flyway_schema_history`
   shows `success = t` afterwards.
2. **★ If a migration adds new layer slots** (new `assets.tal_…` tables and their tile
   functions), **restart the tile server**: `sudo docker compose restart pg_tileserv`. It
   discovers its function catalog at startup and never re-scans — brand-new tile functions
   it has never seen return 404s, so features on the new slots **silently never render**
   (no error anywhere; the map is just empty). The installer path is immune — it recreates
   pg_tileserv on every run — but a hand-applied migration is not. (Slots merely changing
   geometry type or CRS are fine; only *new* functions need the re-scan.)

## Talus+ installs

Download the Talus+ bundle for the new release before you start: from the link in the release email, or
at any time from [download.talusgis.com](https://download.talusgis.com) with your license file
(`talus-plus-runbook.md` §3).

A Talus+ install upgrades in two steps, both re-runnable:

1. **Core first** — the standard upgrade above, unchanged. (The release tree carries the
   migrations and compose; your plus fragment pins the api image, so the api keeps running
   the previous Talus+ image until step 2.)
2. **Then the matching plus bundle** — every Talus+ bundle targets exactly one core release
   (`<core-version>-plus`); apply the one that matches the release you just upgraded to:

       sudo ./scripts/talus-setup.sh --plus /path/to/talus-plus-<version>.tar.gz

   Checksums are verified before anything changes; the previous web app is kept beside the
   new one (`web/dist.prev-<stamp>`) for a two-`mv` rollback; your license and data are not
   touched by either step. `--check` dry-runs the verification alone.

**To confirm:** step 2 ends with `Talus+ is installed.  Entitlement: LICENSED: …`, followed by the
modules your license carries (`talus-plus-runbook.md` §4).
