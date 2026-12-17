# NFR-05 on a second machine: procedure

> **NFR-05** (project workbook, Must): *The system shall be buildable and
> executable on another supported machine from versioned code and documented
> instructions.*
> Acceptance: *a clean-machine run succeeds following the instructions*.
> Evidence: *run log on a second machine*.

This page is that run, step by step, for a team member on a machine that has
never built SolarCast. It takes about 15 minutes, most of it Docker
downloading images. The script `validar_nfr05.ps1` does the checking and
writes the run log; you only prepare the machine and start it.

## The one rule

**Do not change any file of the repository to make the run pass**, apart from
creating `.env`. The point is to show that the documented instructions are
enough. If something fails, keep the log (the script writes it even when a
check fails), tell the team, and stop: the fix goes into its own commit, and
then the whole procedure is run again from step 1.

## What counts as a clean machine

- SolarCast was never built on it: no `solarcast` / `projeto` images in
  `docker image ls`. Another member's computer is ideal.
- Python and Node.js are **not** needed. If they are installed, the run does
  not use them.

## 1. Check the machine

Windows 10 or 11, in PowerShell:

| Needed | Check | Expected |
|---|---|---|
| Docker Desktop, running | `docker version --format '{{.Server.Version}}'` | 25 or newer (the healthchecks use `--start-interval`) |
| Docker Compose | `docker compose version --short` | 2.20 or newer |
| Git | `git --version` | any |
| Free ports | `Get-NetTCPConnection -State Listen -LocalPort 8000,8080,3000,9090 -ErrorAction SilentlyContinue` | nothing listed |
| Disk space | Docker Desktop -> Settings -> Resources | about 5 GB free |
| Internet | | the images are downloaded; the shared database and Open-Meteo are online |

If Docker answers with an error, start Docker Desktop and wait until it says
*Engine running*. A port in use is usually another project or an earlier
SolarCast run: stop it before going on.

macOS and Linux are not covered by the script (it is PowerShell): ask the team
for the bash version first.

## 2. Get the code

In a folder outside any other copy of the project:

```powershell
git clone https://github.com/inesluis/IACD_Project.git solarcast-nfr05
cd solarcast-nfr05
git log -1 --format='%h %s'
```

Write down the commit it shows: it must be the one in the log at the end.

## 3. Create `.env`

```powershell
copy .env.example .env
notepad .env
```

Fill in, as described in the README (section *Database*, shared database):

- `DATABASE_URL`: the Supabase *Session pooler* address;
- the `GRAFANA_DB_*` lines: the read-only user `grafana_ro`.

The passwords are in the team's password manager. **Never send them, or the
`.env` file, by chat or email**, and never commit `.env` (git ignores it).
Leave `COMPOSE_DATABASE_URL` commented out: the run uses the shared database.

## 4. Run the check

From the repository folder:

```powershell
powershell -ExecutionPolicy Bypass -File docs\validacao\validar_nfr05.ps1 -NoCache
```

- `-ExecutionPolicy Bypass` lets this one script run (Windows blocks `.ps1`
  files by default); it changes no setting.
- `-NoCache` builds every image layer, as a machine that never built them
  would.
- The first build downloads the base images (Python, Node.js, nginx, Grafana,
  Prometheus): a few minutes, depending on the network.

What the script does, in order: records the machine, Docker and commit;
builds the images (timed); starts the platform and waits until each service
answers its healthcheck (timed); checks it end to end over HTTP (API, web app,
log-in through nginx, data, Prometheus, Grafana); restarts the API and checks
that it recovers and the session survives (timed); writes the run log.

It logs in as the demo account, which adds one session to the database, and
logs out at the end. It changes no other data.

## 5. Check the result

The last lines must say:

```
NFR-05 reproducible on another machine: 12 of 12 checks as required
Run log written to docs\validacao\nfr05\<date>_<computer>.txt
```

and, at the top of the log:

```
code: commit <the commit of step 2>, 0 file(s) changed or untracked
```

`0 file(s) changed` shows the run used only versioned code (the `.env` is
ignored by git, so it does not count). Anything else means a file was changed:
the run is not valid evidence.

Optionally, open http://localhost:8080 and log in with `demo` / `demo`: the
same app as on the other machines.

## 6. Hand in the log

Commit only the log file, so it stays next to the code it tested:

```powershell
git add docs/validacao/nfr05/
git commit -m "NFR-05: execucao numa segunda maquina"
git pull --rebase origin main
git push origin main
```

If you cannot push, send the `.txt` file to the team instead: it holds no
password (the script never prints `.env`).

## 7. Clean up

```powershell
docker compose down
cd ..
Remove-Item -Recurse -Force solarcast-nfr05
docker image rm solarcast-nfr05-backend solarcast-nfr05-frontend
```

## If something fails

The script still writes the log, with `FAIL <check> -> <cause>` or
`ABORTED: <cause>`. Commit or send that log too: a documented failure is a
result. Common causes:

| What you see | Cause | What to do |
|---|---|---|
| `error during connect` / `docker: not found` | Docker Desktop is not running | start it, wait for *Engine running*, run step 4 again |
| `ports are not available` | another program uses 8000, 8080, 3000 or 9090 | stop it (step 1), run step 4 again |
| `.env is missing` / `DATABASE_URL is empty` | step 3 not done | do step 3 |
| `API health -> database down` | the shared database is paused (free plan, a week without use) or `DATABASE_URL` is wrong | restore the project in the Supabase dashboard, or check the address; run step 4 again |
| `unknown flag: --start-interval` | Docker older than 25 | update Docker Desktop |
| `running scripts is disabled` | the command was run without `-ExecutionPolicy Bypass` | use the command of step 4 exactly |

Retrying after fixing the **machine** (Docker, ports, `.env`, the database) is
fine. Any change to the **repository** is not: see *The one rule*.

## Runs so far

| Log | Machine | Kind | Result |
|---|---|---|---|
| `nfr05/2026-12-17_0013_DESKTOP-IJ973AU.txt` | the machine the platform was developed on, fresh clone of commit 9c281b7 | intermediate: only versioned code, but not a second machine (base images were already downloaded) | 12 of 12 |
| *to do* | a second machine | final evidence for NFR-05 | |

Add a row for each new run.
