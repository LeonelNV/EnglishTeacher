<#
.SYNOPSIS
    Publishes the app to your own devices over Tailscale, with HTTPS (PLAN_V2.md, section 3).

.DESCRIPTION
    Safari only allows the microphone on HTTPS pages, so a phone cannot use
    http://<pc-ip>:8080. `tailscale serve` gives the PC a valid certificate for its
    *.ts.net name and forwards https://<pc>.<tailnet>.ts.net to the local nginx
    (Docker, port 8080). Only devices signed in to your tailnet can open it, at home
    or away. This script never uses Funnel: the app has no login, so it must not be
    on the public internet.

.PARAMETER Action
    up     - start serving (stays on across reboots until `down`)
    down   - stop serving
    status - show the current configuration and the URL

.PARAMETER Port
    Local port of the web container (docker-compose.yml maps 8080).

.EXAMPLE
    .\scripts\serve-remote.ps1 up
#>
param(
    [ValidateSet('up', 'down', 'status')]
    [string]$Action = 'status',
    [int]$Port = 8080
)

$ErrorActionPreference = 'Stop'

function Get-TailscaleExe {
    $cmd = Get-Command tailscale -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $default = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
    if (Test-Path $default) { return $default }
    throw 'Tailscale is not installed. Get it from https://tailscale.com/download/windows'
}

$tailscale = Get-TailscaleExe

function Get-TailnetName {
    $json = & $tailscale status --json 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $json) {
        throw 'Tailscale is not running. Open the Tailscale app and sign in.'
    }
    $state = $json | ConvertFrom-Json
    if ($state.BackendState -ne 'Running') {
        throw "Tailscale is '$($state.BackendState)'. Open the Tailscale app and connect."
    }
    if (-not $state.CertDomains) {
        throw ('HTTPS certificates are off for your tailnet. Turn on MagicDNS and ' +
            'HTTPS Certificates in https://login.tailscale.com/admin/dns')
    }
    return $state.Self.DNSName.TrimEnd('.')
}

function Test-LocalApp {
    try {
        $null = Invoke-WebRequest "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 5
        return $true
    } catch {
        return $false
    }
}

switch ($Action) {
    'up' {
        $name = Get-TailnetName
        if (-not (Test-LocalApp)) {
            Write-Warning ("Nothing answers on http://127.0.0.1:$Port yet. Start the stack: " +
                'docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d')
        }
        & $tailscale serve --bg --https=443 "http://127.0.0.1:$Port"
        if ($LASTEXITCODE -ne 0) { throw 'tailscale serve failed (see above).' }
        Write-Host ''
        Write-Host "Open on your phone: https://$name/" -ForegroundColor Green
        Write-Host 'The first visit can take a few seconds while Tailscale gets the certificate.'
    }
    'down' {
        & $tailscale serve --https=443 off
        if ($LASTEXITCODE -ne 0) { throw 'tailscale serve off failed (see above).' }
        Write-Host 'Stopped: the app is no longer published on your tailnet.'
    }
    'status' {
        $name = Get-TailnetName
        & $tailscale serve status
        $local = if (Test-LocalApp) { 'answering' } else { 'NOT answering' }
        Write-Host ''
        Write-Host "URL: https://$name/   (local app on port ${Port}: $local)"
    }
}
