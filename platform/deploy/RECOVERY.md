# Recovery guide

What to do when something goes wrong on the server. All commands run on the server, in this folder:

    cd /opt/rea/masterplan_twin/platform/deploy

The three services are `account` (people, credits, subscriptions), `spacio` (REA Spacio projects) and `twin` (Masterplan Twin projects).

## Which command

| What happened | Command |
|---|---|
| A new version has an error | `sudo bash rollback-server.sh` |
| Data was lost or changed by mistake | `sudo bash backup-server.sh restore spacio 2026-12-24` |
| I want to undo that restore | the command it printed at the end |
| The server itself is lost | "A new server" below |
| Is the last backup good? | `sudo bash backup-server.sh list`, then `… verify 2026-12-24` |

**Going back to the version before** changes code only. Data stays as it is. Run it a second time to go forward again.
An update does this by itself when a service does not answer after it.

**A restore replaces all data of that service** with the data of the chosen day: work done since then is gone for every
user of it. So it first saves the present data, and it asks you to type the name of the service. The other services
keep running. If only one person lost one project, ask for help first: a full restore is too much for that.

After a restore of `spacio` or `twin`, accounts that were deleted since that day have data there again. Delete it once more:
`docker compose exec account python -m app.delete_again` (it touches only accounts that are already closed).

## Set up once

1. `sudo bash backup-server.sh install` makes a backup every night at 03:17 Dubai time and checks the services every 5 minutes.
2. **On your own computer**, not on the server, install [age](https://github.com/FiloSottile/age/releases) and run
   `age-keygen -o rea-backup-key.txt`. It prints a public key that starts with `age1`.
   Keep the file in two safe places. **Without it nobody can open the copies, and nobody can make it again.**
3. Make a storage place away from the server, for example an Oracle Object Storage bucket with a pre-authenticated request
   that allows **writing objects, not reading or listing**. Another provider, or at least another region, is better than the same one.
4. `sudo bash set-secret.sh BACKUP` asks for the public key and the upload address. The address is not shown on the screen.
5. `sudo bash backup-server.sh offsite` sends the newest backup now. From then on it happens every night.
6. In the bucket, set a rule that deletes objects older than 30 days (the server cannot delete them, on purpose).
7. Optional: a free check at healthchecks.io, its address in `.env` as `HEALTHCHECK_URL=`. It emails you when the server stops
   answering or when there has been no good backup for 26 hours.

## A new server

1. Install Docker, copy the two repositories to `/opt/rea/masterplan_twin` and `/opt/rea/rea_spacio`, as in `README.md`.
2. On your own computer, download the newest `rea-….tar.age` and open it: `age -d -i rea-backup-key.txt rea-2026-12-24.tar.age > backup.tar`.
   Do the same with the newest one from a Sunday if you need the uploaded models: only Sunday copies hold them.
3. Put it on the server and unpack it in `/opt/rea/backups` (`sudo tar -C /opt/rea/backups -xf backup.tar`). Delete `backup.tar` on both.
4. The settings with the keys are in it: `sudo cp /opt/rea/backups/2026-12-24/env.backup .env && sudo chmod 600 .env`.
5. `sudo docker compose -f docker-compose.small.yml up -d --build`
6. For each service: `sudo bash backup-server.sh restore account 2026-12-24 --files`, then `spacio`, then `twin`.
7. Point the domain to the new address, sign in, open a project. Then do "Set up once", step 1.

## The first update to a version that has these commands

The update script that is on the server today is the old one, without backup and rollback. Start the new one once like this:

    cd /opt/rea/masterplan_twin && sudo git fetch -q --depth 1 origin main
    sudo git show FETCH_HEAD:platform/deploy/update-server.sh > /tmp/update-server.sh
    sudo bash /tmp/update-server.sh account spacio

Afterwards: `sudo bash update-server.sh account spacio`. (After going back from this first update, the server has the old scripts
again; to go forward, run the three lines above again.)

## What is kept

14 nights, 2 Sundays with uploaded files, and the last 6 made before an update or a restore. A backup is opened and counted
before it counts as good; a bad one is kept aside as `….failed` and never replaces a good one.

At most one day of work can be lost (since the last 03:17). To lose less, run `backup-server.sh backup` more often.

## Try it

`bash platform/deploy/tests/recovery_test.sh` tries all of this on a throwaway server on any computer with Docker, in about 4 minutes.
Do a real one every three months: restore the newest copy from the second place on an empty server and open a project.
