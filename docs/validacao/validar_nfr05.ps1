<#
.SYNOPSIS
    NFR-05 evidence: build and run SolarCast from the versioned code on this
    machine, check it end to end, and write a run log.

.DESCRIPTION
    NFR-05 (project workbook): "The system shall be buildable and executable on
    another supported machine from versioned code and documented instructions."
    Acceptance: a clean-machine run succeeds following the instructions, with
    a run log on a second machine. The procedure is in
    docs/validacao/nfr05_procedimento.md.

    The script only needs Docker Desktop (and Git for the commit id): no
    Python or Node.js, like the README's Docker instructions. It:
      1. records the machine, the Docker version and the commit;
      2. builds the images and measures how long it takes;
      3. starts the platform and measures the time until it is healthy;
      4. checks it end to end over HTTP, as a user and the demo would:
         API health, web app, log-in through nginx, data screens, Prometheus,
         Grafana;
      5. restarts the API and checks that it recovers and that the session,
         kept in the database, is still valid;
      6. writes everything to docs/validacao/nfr05/<date>_<computer>.txt.

    No acceptance threshold was set for the times: they are recorded, not
    judged. Logging in creates one session for the demo account in the
    database; the script logs out at the end.

    Runs on Windows PowerShell 5.1 (included in Windows) and PowerShell 7.

.PARAMETER LocalDb
    Use the local database (profiles local-db and simulator), as set up in
    .env (COMPOSE_DATABASE_URL). By default: the shared database (Supabase).

.PARAMETER NoCache
    Build without Docker's cache, as on a machine that never built the images.
    A clean machine has no cache anyway.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File docs\validacao\validar_nfr05.ps1
#>
param(
    [switch]$LocalDb,
    [switch]$NoCache,
    [int]$HealthyTimeoutSeconds = 300
)

$ErrorActionPreference = 'Stop'
# The repository root, two folders up from this script.
Set-Location (Resolve-Path (Join-Path $PSScriptRoot '..\..'))

$Api = 'http://localhost:8000'
$Web = 'http://localhost:8080'
$Prometheus = 'http://localhost:9090'
$Grafana = 'http://localhost:3000'

$Compose = @('compose')
if ($LocalDb) { $Compose += @('--profile', 'local-db', '--profile', 'simulator') }

$Log = New-Object System.Collections.Generic.List[string]
$Checks = New-Object System.Collections.Generic.List[object]
$Measures = New-Object System.Collections.Generic.List[string]

function Write-Log([string]$Line) {
    Write-Host $Line
    $Log.Add($Line)
}

# A number with one decimal and a decimal POINT on every machine: "-f" would
# use the system's language (2,3 on a Portuguese Windows, 2.3 elsewhere).
function Format-Number([double]$Value) {
    ([math]::Round($Value, 1)).ToString([System.Globalization.CultureInfo]::InvariantCulture)
}

# A measured value: logged now and repeated in the summary.
function Add-Measure([string]$Text) {
    $Measures.Add($Text)
    Write-Log "  $Text"
}

# Run one check: $Block returns a short detail, or throws with the reason.
function Test-Step([string]$Name, [scriptblock]$Block) {
    try {
        $detail = & $Block
        $Checks.Add([pscustomobject]@{ Name = $Name; Ok = $true; Detail = "$detail" })
        Write-Log ("  OK   {0} -> {1}" -f $Name, $detail)
    } catch {
        $reason = $_.Exception.Message -replace '\s+', ' '
        $Checks.Add([pscustomobject]@{ Name = $Name; Ok = $false; Detail = $reason })
        Write-Log ("  FAIL {0} -> {1}" -f $Name, $reason)
    }
}

function Invoke-Docker([string[]]$Arguments) {
    & docker @Arguments
    if ($LASTEXITCODE -ne 0) { throw "docker $($Arguments -join ' ') failed (exit $LASTEXITCODE)" }
}

# Seconds until the service's container reports "healthy" (its healthcheck).
function Wait-Healthy([string]$Service, [datetime]$Since) {
    $deadline = (Get-Date).AddSeconds($HealthyTimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $id = (& docker @Compose ps -q $Service) | Select-Object -First 1
        if ($id) {
            $state = (& docker inspect --format '{{.State.Health.Status}}' $id)
            if ($state -eq 'healthy') { return Format-Number ((Get-Date) - $Since).TotalSeconds }
        }
        Start-Sleep -Seconds 2
    }
    throw "$Service not healthy after $HealthyTimeoutSeconds s"
}

function Get-Json([string]$Url, [hashtable]$Headers = @{}) {
    Invoke-RestMethod -Uri $Url -Headers $Headers -TimeoutSec 30 -UseBasicParsing
}

# ---------------------------------------------------------------- 1. environment
$started = Get-Date
Write-Log "# NFR-05 reproducible on another machine - $($started.ToUniversalTime().ToString('yyyy-MM-dd HH:mm')) UTC"
Write-Log ''
Write-Log 'Environment'
try {
    $os = Get-CimInstance Win32_OperatingSystem
    $cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name.Trim()
    Write-Log ("  machine: {0}, {1} {2}, {3}, {4} GB RAM" -f $env:COMPUTERNAME, $os.Caption, $os.Version, $cpu,
        (Format-Number ($os.TotalVisibleMemorySize / 1MB)))
} catch {
    Write-Log "  machine: $env:COMPUTERNAME (details unavailable: $($_.Exception.Message))"
}
Write-Log ("  Docker: engine {0}, compose {1}" -f (& docker version --format '{{.Server.Version}}'), (& docker compose version --short))
# Which code was built: the commit, and whether the checkout has local changes
# (0 on a fresh clone: the run used only versioned code).
if ((Get-Command git -ErrorAction SilentlyContinue) -and (Test-Path '.git')) {
    $commit = (& git rev-parse --short HEAD)
    $changed = @(& git status --porcelain).Count
    Write-Log ("  code: commit {0}, {1} file(s) changed or untracked" -f $commit, $changed)
} else {
    Write-Log '  code: not a git checkout (no commit id)'
}
Write-Log ("  database: {0}" -f $(if ($LocalDb) { 'local (profiles local-db, simulator)' } else { 'shared (Supabase)' }))

# The settings, without printing them (they hold passwords).
if (-not (Test-Path '.env')) { throw '.env is missing: copy .env.example to .env and fill it in (README, Database)' }
if (-not (Select-String -Path '.env' -Pattern '^\s*DATABASE_URL\s*=\s*\S+' -Quiet)) { throw 'DATABASE_URL is empty in .env' }
if ($LocalDb -and -not (Select-String -Path '.env' -Pattern '^\s*COMPOSE_DATABASE_URL\s*=\s*\S+' -Quiet)) {
    throw '-LocalDb needs COMPOSE_DATABASE_URL in .env (README, Database)'
}

# From here on, an unexpected error (e.g. a failed build) does not stop the
# script without a trace: it is logged as ABORTED, with its cause, and the run
# log is still written (section 6).
$aborted = $null
try {

# ---------------------------------------------------------------- 2. build
Write-Log ''
Write-Log 'Build'
Invoke-Docker ($Compose + @('down'))   # measure a start from stopped containers (keeps the data)
$buildArgs = $Compose + @('build')
if ($NoCache) { $buildArgs += '--no-cache' }
$watch = [Diagnostics.Stopwatch]::StartNew()
Invoke-Docker $buildArgs
$watch.Stop()
Add-Measure ("build time ({0}): {1} s" -f $(if ($NoCache) { 'no cache' } else { 'with cache' }),
    (Format-Number $watch.Elapsed.TotalSeconds))

# ---------------------------------------------------------------- 3. start
Write-Log ''
Write-Log 'Start'
$upAt = Get-Date
Invoke-Docker ($Compose + @('up', '-d'))
# A service that does not become healthy is a failed check, not the end of the
# run: the checks below still show what works.
foreach ($service in @('backend', 'frontend')) {
    Test-Step "$service healthy after 'up' (its healthcheck)" {
        $seconds = Wait-Healthy $service $upAt
        Add-Measure "time from 'up' to healthy, ${service}: $seconds s"
        "healthy in $seconds s"
    }
}

# ---------------------------------------------------------------- 4. end to end
Write-Log ''
Write-Log 'Checks'
$script:Token = $null

Test-Step 'API health (GET /api/health)' {
    $health = Get-Json "$Api/api/health"
    if ($health.status -ne 'ok') { throw "status $($health.status)" }
    if ($health.database -ne 'up') { throw "database $($health.database)" }
    'status ok, database up'
}
Test-Step 'web app served by nginx (GET /)' {
    $page = Invoke-WebRequest -Uri "$Web/" -TimeoutSec 30 -UseBasicParsing
    if ($page.Content -notmatch 'id="root"') { throw 'index.html of the app not found' }
    "HTTP $($page.StatusCode), index.html"
}
Test-Step 'screen opened by its link (GET /previsoes)' {
    $page = Invoke-WebRequest -Uri "$Web/previsoes" -TimeoutSec 30 -UseBasicParsing
    if ($page.Content -notmatch 'id="root"') { throw 'not answered with the app' }
    "HTTP $($page.StatusCode), answered with the app (React Router)"
}
Test-Step 'log in through nginx (POST /api/auth/login)' {
    $body = '{"username": "demo", "password": "demo"}'
    $login = Invoke-RestMethod -Method Post -Uri "$Web/api/auth/login" -ContentType 'application/json' `
        -Body $body -TimeoutSec 30 -UseBasicParsing
    if (-not $login.token) { throw 'no session token' }
    $script:Token = $login.token
    'session token received'
}
$auth = @{ Authorization = "Bearer $script:Token" }
Test-Step 'user of the session (GET /api/me)' {
    $me = Get-Json "$Web/api/me" $auth
    "user $($me.username)"
}
Test-Step 'home screen data (GET /api/dashboard)' {
    $dashboard = Get-Json "$Web/api/dashboard" $auth
    $hours = @($dashboard.hourly).Count
    if ($hours -lt 1) { throw 'no hourly values' }
    "$hours hourly values, $($dashboard.num_appliances) appliance(s)"
}
Test-Step 'current week (GET /api/weeks/current)' {
    $week = Get-Json "$Web/api/weeks/current" $auth
    "week $($week.week_start) to $($week.week_end)"
}
Test-Step 'Prometheus reads the API (target backend:8000)' {
    # Prometheus reads every 15 s: give it up to 45 s after the start.
    $deadline = (Get-Date).AddSeconds(45)
    do {
        $targets = Get-Json "$Prometheus/api/v1/targets"
        $backend = @($targets.data.activeTargets | Where-Object { $_.labels.job -eq 'backend' }) | Select-Object -First 1
        if ($backend -and $backend.health -eq 'up') { return "target $($backend.scrapeUrl) up" }
        Start-Sleep -Seconds 5
    } while ((Get-Date) -lt $deadline)
    throw "target backend is $($backend.health): $($backend.lastError)"
}
Test-Step 'Grafana and its database (GET /api/health)' {
    $grafana = Get-Json "$Grafana/api/health"
    if ($grafana.database -ne 'ok') { throw "database $($grafana.database)" }
    "version $($grafana.version), database ok"
}

# ---------------------------------------------------------------- 5. restart
Write-Log ''
Write-Log 'Restart of the API'
Test-Step 'API back after a restart, session kept' {
    $restartAt = Get-Date
    Invoke-Docker ($Compose + @('restart', 'backend'))
    $seconds = Wait-Healthy 'backend' $restartAt
    Add-Measure "API recovery after 'docker compose restart backend': $seconds s"
    $me = Get-Json "$Web/api/me" $auth   # through nginx, which must find the API again
    "healthy again in $seconds s; session still valid (user $($me.username))"
}

} catch {
    $aborted = $_.Exception.Message -replace '\s+', ' '
    Write-Log ''
    Write-Log "ABORTED: $aborted"
}

# Log out: remove the session the checks created.
if ($script:Token) {
    $auth = @{ Authorization = "Bearer $script:Token" }
    try { Invoke-RestMethod -Method Post -Uri "$Web/api/auth/logout" -Headers $auth -TimeoutSec 30 -UseBasicParsing | Out-Null } catch { }
}

# ---------------------------------------------------------------- 6. result
Write-Log ''
Write-Log 'Images'
(& docker @Compose images) | ForEach-Object { Write-Log "  $_" }

$passed = @($Checks | Where-Object { $_.Ok }).Count
$total = $Checks.Count
$verdict = $(if ($aborted) { "NOT as required (run aborted: $aborted)" }
              elseif ($passed -eq $total) { 'as required' }
              else { 'NOT as required' })
Write-Log ''
Write-Log 'Measurements (no acceptance threshold was set: recorded, not judged)'
foreach ($measure in $Measures) { Write-Log "  $measure" }
Write-Log ''
Write-Log ("NFR-05 reproducible on another machine: {0} of {1} checks {2}" -f $passed, $total, $verdict)
Write-Log ("Total time of the run: {0} min" -f (Format-Number ((Get-Date) - $started).TotalMinutes))

$outDir = 'docs\validacao\nfr05'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$outFile = Join-Path $outDir ("{0}_{1}.txt" -f $started.ToString('yyyy-MM-dd_HHmm'), $env:COMPUTERNAME)
$Log | Set-Content -Path $outFile -Encoding UTF8
Write-Host ''
Write-Host "Run log written to $outFile"

if ($aborted -or $passed -ne $total) { exit 1 }
