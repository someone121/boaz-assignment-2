<#
.SYNOPSIS
  Start the Loomed demo (docker compose) and, with -Tunnel, a public HTTPS tunnel.

.DESCRIPTION
  A public tunnel exposes the lecturer login to the internet. With -Tunnel this script REFUSES to
  start while the security defaults are still in place:
    - SECRET_KEY in .env is missing, the default "supersecret_kiss_key", or shorter than 16 characters;
    - DEFAULT_LECTURER_PASSWORD in .env is missing or "admin123";
    - the stored default lecturer account still accepts "admin123" (checked inside the container,
      because the password is only set when the account is first created).
  Without -Tunnel (local LAN use) the same problems are printed as a warning.
  Secret values are never printed.

.EXAMPLE
  .\start.ps1            # start the demo on http://localhost:8000
  .\start.ps1 -Tunnel    # start it and open a Cloudflare quick tunnel (needs cloudflared)
#>
param([switch]$Tunnel)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Read-DotEnvFile([string]$Path) {
    $values = @{}
    if (-not (Test-Path $Path)) { return $values }
    foreach ($line in Get-Content -Path $Path -Encoding UTF8) {
        $t = $line.Trim()
        if ($t -eq "" -or $t.StartsWith("#")) { continue }
        if ($t.StartsWith("export ")) { $t = $t.Substring(7).Trim() }
        $i = $t.IndexOf("=")
        if ($i -lt 1) { continue }
        $values[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim().Trim('"').Trim("'")
    }
    return $values
}

function Write-Box([string[]]$Lines, [string]$Color) {
    $width = ($Lines | Measure-Object -Property Length -Maximum).Maximum + 4
    Write-Host ("=" * $width) -ForegroundColor $Color
    foreach ($l in $Lines) { Write-Host ("  " + $l) -ForegroundColor $Color }
    Write-Host ("=" * $width) -ForegroundColor $Color
}

$envFile = Read-DotEnvFile ".env"
$problems = @()
$secret = $envFile["SECRET_KEY"]
if (-not $secret -or $secret -eq "supersecret_kiss_key" -or $secret.Length -lt 16) {
    $problems += "SECRET_KEY in .env is missing, the default, or shorter than 16 characters."
}
$password = $envFile["DEFAULT_LECTURER_PASSWORD"]
if (-not $password -or $password -eq "admin123") {
    $problems += "DEFAULT_LECTURER_PASSWORD in .env is missing or 'admin123'."
}

if ($Tunnel -and $problems.Count -gt 0) {
    Write-Box (@("REFUSING to open a public tunnel:") + $problems + @(
        "",
        "Set both in .env BEFORE the first start (see DEMO.md, 'Security before a public tunnel').",
        "SECRET_KEY salts the password hashes: changing it later breaks existing lecturer logins.")) "Red"
    exit 1
}

Write-Host "Starting Loomed (docker compose up -d)..."
docker compose up -d
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

$healthy = $false
for ($i = 0; $i -lt 90; $i++) {
    try {
        $h = Invoke-RestMethod -Uri "http://localhost:8000/api/health" -TimeoutSec 3
        if ($h.status -eq "ok") { $healthy = $true; break }
    } catch { Start-Sleep -Seconds 1 }
}
if (-not $healthy) { throw "Loomed did not become healthy; see: docker compose logs loomed-app" }
Write-Host "Loomed is up: http://localhost:8000"

# Does the stored default lecturer still accept admin123? (No HTTP login, so nothing is created.)
$check = @'
from app.config import settings
from app.database import SessionLocal
from app.main import _hash_password
from app.models import User
u = SessionLocal().get(User, settings.DEFAULT_LECTURER_ID)
print("WEAK" if u is not None and u.password_hash == _hash_password("admin123") else "OK")
'@
$result = ($check | docker compose exec -T loomed-app python - 2>$null | Select-Object -Last 1)
if ($result -eq "WEAK") {
    $problems += "The default lecturer account still accepts the password 'admin123' (it was created with it)."
}

if ($problems.Count -gt 0) {
    if ($Tunnel) {
        Write-Box (@("REFUSING to open a public tunnel:") + $problems + @(
            "",
            "The account keeps the password it was created with. Reset it as described in DEMO.md.")) "Red"
        exit 1
    }
    Write-Box (@("WARNING: security defaults are still in place (fine on a private LAN only):") + $problems) "Yellow"
}

if (-not $Tunnel) { return }

$cloudflared = Get-Command cloudflared -ErrorAction SilentlyContinue
if ($null -eq $cloudflared) {
    Write-Box @("cloudflared is not installed. Install it with:",
                "  winget install --id Cloudflare.cloudflared",
                "then run .\start.ps1 -Tunnel again.") "Yellow"
    exit 1
}
Write-Host "Opening a Cloudflare quick tunnel to http://localhost:8000 (Ctrl+C stops it)."
Write-Host "Open the lecturer dashboard through the https://...trycloudflare.com URL it prints, so the QR codes use it."
& $cloudflared.Source tunnel --url http://localhost:8000
