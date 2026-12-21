param(
    [int]$Tag = 1,
    [string]$Profile = 'commons',
    [int]$Port = 8096,
    [string]$BaseUrl = 'https://odl.hashemlabs.com',
    [string]$ContextTar = '',
    [switch]$BuildOnly
)
# Deploy The Open Decompilation Library to CHAOSEN3-PI5 (Portainer env 12) as its own standalone stack.
# Never touches stack 146 (f4decomp-library) or its volume.
# Token is loaded from user env var PORTAINER_TOKEN via ptn_lib.ps1 and never printed.
$ErrorActionPreference = 'Stop'
$ENVID = 12
$PI_IP = '10.41.6.150'
$STACK_NAME = 'open-decomp-library'
$IMAGE = "open-decomp-library:$Tag"
if (-not $BaseUrl) { $BaseUrl = "http://${PI_IP}:${Port}" }

$repo = $PSScriptRoot
$ptnLib = Join-Path (Split-Path $repo -Parent) 'tools\ptn_lib.ps1'
if (-not (Test-Path $ptnLib)) { throw "ptn_lib.ps1 not found at $ptnLib" }
. $ptnLib

# 1. Build context tar from committed git HEAD if not supplied
if (-not $ContextTar) {
    $head = (git -C $repo rev-parse --short HEAD).Trim()
    $ContextTar = Join-Path $env:TEMP "odl_ctx_${Tag}_${head}.tar"
    Remove-Item $ContextTar -Force -ErrorAction SilentlyContinue
    git -C $repo archive --format=tar -o $ContextTar HEAD
    "context: commit $head ($([math]::Round((Get-Item $ContextTar).Length / 1KB)) KB) -> $ContextTar"
}
if (-not (Test-Path $ContextTar)) { throw "Context tar missing: $ContextTar" }

# 2. Build linux/arm64 image on CHAOSEN3-PI5 via Portainer Docker API
$dk = "$PB/endpoints/$ENVID/docker"
"building $IMAGE (linux/arm64) on env $ENVID..."
$out = Invoke-WebRequest -SkipCertificateCheck -Method Post `
    -Uri "$dk/build?t=${IMAGE}&rm=1&forcerm=1&platform=linux/arm64" `
    -Headers $PH -ContentType 'application/x-tar' -InFile $ContextTar -TimeoutSec 600
$lines = @($out.Content -split "`n" | Where-Object { $_.Trim() })
$last = $lines | Select-Object -Last 1
"build last line: $last"
if ($out.Content -match '"errorDetail"') { throw "Docker build failed: $last" }
if ($BuildOnly) { return }

# 3. Compose definition (completely separate container, volume, port, and Watchtower opt-out)
$compose = @"
services:
  odl:
    platform: linux/arm64
    image: $IMAGE
    container_name: open-decomp-library
    restart: unless-stopped
    environment:
      ODL_HOST: 0.0.0.0
      ODL_PORT: "8080"
      ODL_DB: /data/odl.sqlite3
      ODL_FACTS: /data/facts.sqlite3
      ODL_PROFILE: $Profile
      ODL_BASE_URL: $BaseUrl
      ODL_ADMINS: `${ODL_ADMINS:-chaosen3}
      ODL_OPEN_MEMBERSHIP: `${ODL_OPEN_MEMBERSHIP:-1}
      ODL_TRUST_PROXY: "1"
      ODL_BACKUP_HOURS: "24"
      ODL_BACKUP_KEEP: "14"
      GITHUB_CLIENT_ID: `${GITHUB_CLIENT_ID:-}
      GITHUB_CLIENT_SECRET: `${GITHUB_CLIENT_SECRET:-}
    ports:
      - "${Port}:8080"
    volumes:
      - odl-data:/data
    read_only: true
    tmpfs:
      - /tmp
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    labels:
      com.centurylinklabs.watchtower.enable: "false"
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"

volumes:
  odl-data:
"@

# 4. Create or update stack `open-decomp-library` on env 12 (never touching any other stack)
$existing = $null
foreach ($s in (PGet '/stacks')) {
    if ([int]$s.EndpointId -eq $ENVID -and [string]$s.Name -eq $STACK_NAME) {
        $existing = $s
        break
    }
}
$t0 = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()

if ($existing) {
    $sid = [int]$existing.Id
    if ($sid -le 0) { throw "invalid stack id: $sid" }
    "updating existing stack $STACK_NAME (id $sid)..."
    # Backup SQLite inside running container if present
    $f = [uri]::EscapeDataString('{"name":["open-decomp-library"]}')
    $c = @(PGet "/endpoints/$ENVID/docker/containers/json?filters=$f") | Select-Object -First 1
    if ($c -and $c.State -eq 'running') {
        $stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmm')
        $bk = PExec $ENVID $c.Id @('python', '-c', "import sqlite3,os; p='/data/odl.sqlite3'; print('skip') if not os.path.exists(p) else (lambda s,d:(s.backup(d),d.close(),print('backup ok')))(sqlite3.connect(p),sqlite3.connect(f'/data/odl.pre-tag${Tag}-${stamp}.bak'))")
        $bk
    }
    $st = PGet "/stacks/$sid"
    $stackEnv = @()
    if ($null -ne $st.Env) { $stackEnv = @($st.Env) }
    $body = @{ stackFileContent = $compose; env = $stackEnv; prune = $false; pullImage = $false } | ConvertTo-Json -Depth 6
    $u = Invoke-RestMethod -SkipCertificateCheck -Method Put `
        -Uri "$PB/stacks/${sid}?endpointId=$ENVID" -Headers $PH -ContentType 'application/json' -Body $body -TimeoutSec 300
    "stack updated: $($u.Name) (id $($u.Id))"
} else {
    "creating new standalone stack $STACK_NAME on env $ENVID..."
    $body = @{ name = $STACK_NAME; stackFileContent = $compose; env = @() } | ConvertTo-Json -Depth 6
    $u = Invoke-RestMethod -SkipCertificateCheck -Method Post `
        -Uri "$PB/stacks/create/standalone/string?endpointId=$ENVID" -Headers $PH -ContentType 'application/json' -Body $body -TimeoutSec 300
    "stack created: $($u.Name) (id $($u.Id))"
}

# 5. Wait for healthy container
$f = [uri]::EscapeDataString('{"name":["open-decomp-library"]}')
$ok = $false
$c = $null
foreach ($i in 1..20) {
    Start-Sleep 3
    $c = @(PGet "/endpoints/$ENVID/docker/containers/json?filters=$f") | Select-Object -First 1
    if ($c -and $c.Image -eq $IMAGE -and $c.State -eq 'running' -and $c.Status -match 'healthy' -and $c.Status -notmatch 'unhealthy|starting') {
        $ok = $true
        break
    }
}
"container: image=$($c.Image) state=$($c.State) status=$($c.Status)"
if (-not $ok) { throw "container did not become healthy within 60s" }

# 6. Verify live HTTP endpoints & MCP
$hz = Invoke-RestMethod -Uri "$BaseUrl/healthz" -TimeoutSec 15
"healthz: $(($hz | ConvertTo-Json -Compress))"
$homeResp = Invoke-WebRequest -Uri "$BaseUrl/" -TimeoutSec 15
"home: HTTP $($homeResp.StatusCode) ($($homeResp.RawContentLength) bytes)"
$startResp = Invoke-WebRequest -Uri "$BaseUrl/start.md" -TimeoutSec 15
"start.md: HTTP $($startResp.StatusCode) ($($startResp.RawContentLength) bytes)"
$mcpBody = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26"}}'
$mcpResp = Invoke-RestMethod -Method Post -Uri "$BaseUrl/mcp" -ContentType 'application/json' -Body $mcpBody -TimeoutSec 15
"mcp initialize: server=$($mcpResp.result.serverInfo.name) v$($mcpResp.result.serverInfo.version)"
