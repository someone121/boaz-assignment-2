<#
.SYNOPSIS
  Start the Loomed demo with the right phone address in every QR code, optionally through a public tunnel.

.DESCRIPTION
  Inside Docker the server only sees the container's IP, so this script detects the Windows host's
  LAN address and passes it in:
    1. Security check (see DEMO.md). With -Tunnel it REFUSES while SECRET_KEY is missing, the default
       or shorter than 16 characters, while DEFAULT_LECTURER_PASSWORD is missing or "admin123", or
       while the stored default lecturer account still accepts "admin123". Values are never printed.
    2. Detects the IPv4 address of the adapter with the default route (lowest metric), skipping
       vEthernet / WSL / Docker / Hyper-V / VPN / loopback / 169.254.x.x adapters, and writes
       PUBLIC_BASE_URL=http://<ip>:8000 and HOST_LAN_IPS=<all candidates> to .env (only those two lines).
    3. docker compose up -d, then waits for /api/health.
    4. -Tunnel: starts "cloudflared tunnel --url http://localhost:8000", uses its https URL as
       PUBLIC_BASE_URL while it runs (Ctrl+C stops it and restores the LAN address).
    5. Opens the lecturer dashboard and prints the address phones use.
  Re-run it after a network change (another Wi-Fi, a phone hotspot): everything is detected again.

  If PowerShell blocks scripts:  powershell -ExecutionPolicy Bypass -File .\start.ps1

.EXAMPLE
  .\start.ps1               # LAN demo
  .\start.ps1 -Tunnel       # public HTTPS tunnel (needs cloudflared and non-default secrets)
  .\start.ps1 -NoBrowser    # don't open the browser
#>
param(
    [switch]$Tunnel,
    [switch]$NoBrowser,
    [int]$Port = 8000,
    [int]$HealthTimeoutSeconds = 120
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$EnvPath = Join-Path $PSScriptRoot ".env"
$Local = "http://localhost:$Port"

# ---------------------------------------------------------------- helpers
function Read-DotEnvFile([string]$Path) {
    $values = @{}
    if (-not (Test-Path $Path)) { return $values }
    foreach ($line in [IO.File]::ReadAllLines($Path)) {
        $t = $line.Trim()
        if ($t -eq "" -or $t.StartsWith("#")) { continue }
        if ($t.StartsWith("export ")) { $t = $t.Substring(7).Trim() }
        $i = $t.IndexOf("=")
        if ($i -lt 1) { continue }
        $values[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim().Trim('"').Trim("'")
    }
    return $values
}

function Set-DotEnvValue([string]$Name, [string]$Value) {
    # Rewrites only the "NAME=" line (appends it if missing); every other line stays byte-for-byte.
    $lines = New-Object System.Collections.Generic.List[string]
    if (Test-Path $EnvPath) { $lines.AddRange([IO.File]::ReadAllLines($EnvPath)) }
    $found = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match "^\s*(export\s+)?$([regex]::Escape($Name))\s*=") {
            $lines[$i] = "$Name=$Value"
            $found = $true
        }
    }
    if (-not $found) { $lines.Add("$Name=$Value") }
    [IO.File]::WriteAllLines($EnvPath, $lines, (New-Object System.Text.UTF8Encoding($false)))  # no BOM
}

function Write-Box([string[]]$Lines, [string]$Color) {
    $width = ($Lines | Measure-Object -Property Length -Maximum).Maximum + 4
    Write-Host ("=" * $width) -ForegroundColor $Color
    foreach ($l in $Lines) { Write-Host ("  " + $l) -ForegroundColor $Color }
    Write-Host ("=" * $width) -ForegroundColor $Color
}

function Get-LanCandidates {
    # IPv4 addresses phones can reach, the default-route adapter (lowest metric) first.
    $skip = "vEthernet|WSL|Docker|Hyper-V|VirtualBox|VMware|Loopback|VPN|TAP|Tailscale|ZeroTier|WireGuard|OpenVPN|AnyConnect|Fortinet|GlobalProtect|Npcap|Bluetooth|Pseudo"
    $usable = @{}
    foreach ($adapter in Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq "Up" }) {
        if ("$($adapter.Name) $($adapter.InterfaceDescription)" -match $skip) { continue }
        $usable[[int]$adapter.ifIndex] = $true
    }
    $metric = @{}
    foreach ($route in Get-NetRoute -DestinationPrefix "0.0.0.0/0" -ErrorAction SilentlyContinue) {
        $if = Get-NetIPInterface -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
        $m = [int]$route.RouteMetric + [int]($if.InterfaceMetric)
        if (-not $metric.ContainsKey([int]$route.InterfaceIndex) -or $m -lt $metric[[int]$route.InterfaceIndex]) {
            $metric[[int]$route.InterfaceIndex] = $m
        }
    }
    $rows = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
        $usable.ContainsKey([int]$_.InterfaceIndex) -and
        $_.IPAddress -notmatch "^(127\.|169\.254\.|0\.)" -and
        $_.InterfaceAlias -notmatch $skip
    }
    $sorted = $rows | Sort-Object -Property @{ Expression = {
        if ($metric.ContainsKey([int]$_.InterfaceIndex)) { $metric[[int]$_.InterfaceIndex] } else { 1000000 } } }, IPAddress
    return @($sorted | ForEach-Object { $_.IPAddress } | Select-Object -Unique)
}

function Wait-Healthy([int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $h = Invoke-RestMethod -Uri "$Local/api/health" -TimeoutSec 3
            if ($h.status -eq "ok") { return $true }
        } catch { }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Start-Loomed {
    docker compose up -d
    if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }
    if (-not (Wait-Healthy $HealthTimeoutSeconds)) {
        throw "Loomed did not answer /api/health within $HealthTimeoutSeconds s; see: docker compose logs loomed-app"
    }
}

# ---------------------------------------------------------------- 1. static security check
$envFile = Read-DotEnvFile $EnvPath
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
        "Set both in .env BEFORE the first start (see DEMO.md, 'Security Before the First Start').",
        "SECRET_KEY salts the password hashes: changing it later breaks existing lecturer logins.")) "Red"
    exit 1
}

# ---------------------------------------------------------------- 2. phone address (LAN)
$candidates = @(Get-LanCandidates)  # @(): one address must stay an array, not a string
if ($candidates.Count -eq 0) {
    Write-Box @("No LAN address found (no network, or only virtual/VPN adapters).",
                "Phones will not reach this computer. Connect to Wi-Fi or a phone hotspot and run start.ps1 again.") "Yellow"
    $lanUrl = ""
} else {
    $lanUrl = "http://$($candidates[0]):$Port"
}
Set-DotEnvValue "HOST_LAN_IPS" ($candidates -join ",")
Set-DotEnvValue "PUBLIC_BASE_URL" $lanUrl
Write-Host "LAN addresses: $(if ($candidates.Count) { $candidates -join ', ' } else { 'none' })"

# ---------------------------------------------------------------- 3. start + live security check
Write-Host "Starting Loomed (docker compose up -d)..."
Start-Loomed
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
            "", "The account keeps the password it was created with. Reset it as described in DEMO.md.")) "Red"
        exit 1
    }
    Write-Box (@("WARNING: security defaults are still in place (fine on a private LAN only):") + $problems) "Yellow"
}

# ---------------------------------------------------------------- 4. optional tunnel
$tunnelProcess = $null
$phoneUrl = $lanUrl
if ($Tunnel) {
    $cloudflared = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($null -eq $cloudflared) {
        Write-Box @("cloudflared is not installed, so there is no tunnel. Continuing on the LAN only.",
                    "Install it with:  winget install --id Cloudflare.cloudflared") "Yellow"
    } else {
        $log = Join-Path $env:TEMP "loomed-cloudflared.log"
        Remove-Item $log -ErrorAction SilentlyContinue
        $tunnelProcess = Start-Process -FilePath $cloudflared.Source -ArgumentList @("tunnel", "--url", $Local) `
            -RedirectStandardError $log -PassThru -WindowStyle Hidden
        $tunnelUrl = $null
        for ($i = 0; $i -lt 60 -and -not $tunnelUrl; $i++) {
            Start-Sleep -Seconds 1
            if (Test-Path $log) {
                $m = Select-String -Path $log -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
                if ($m) { $tunnelUrl = $m.Matches[0].Value }
            }
        }
        if (-not $tunnelUrl) {
            Stop-Process -Id $tunnelProcess.Id -ErrorAction SilentlyContinue
            throw "cloudflared did not report a tunnel URL within 60 s (log: $log)"
        }
        Set-DotEnvValue "PUBLIC_BASE_URL" $tunnelUrl
        Start-Loomed  # recreate the container so QR codes use the tunnel address
        $phoneUrl = $tunnelUrl
    }
}

# ---------------------------------------------------------------- 5. open + print
if (-not $NoBrowser) { Start-Process "$Local/lecturer_dashboard" }
$lines = @("Loomed is running.",
           "Lecturer (this computer):  $Local/lecturer_dashboard")
if ($phoneUrl) {
    $lines += "Phones (same network):     $phoneUrl/login"
} else {
    $lines += "Phones: no LAN address found, see the warning above."
}
if ($candidates.Count -gt 1) { $lines += "Other addresses (dashboard > Change address): $($candidates[1..($candidates.Count - 1)] -join ', ')" }
Write-Box $lines "Green"

if ($null -ne $tunnelProcess) {
    Write-Host "Tunnel is running. Press Ctrl+C to stop it (the LAN address is then restored)."
    try {
        Wait-Process -Id $tunnelProcess.Id
    } finally {
        Stop-Process -Id $tunnelProcess.Id -ErrorAction SilentlyContinue
        Set-DotEnvValue "PUBLIC_BASE_URL" $lanUrl
        docker compose up -d | Out-Null
        Write-Host "Tunnel stopped; QR codes use the LAN address again: $lanUrl"
    }
}
