# turbo-stock-panel - one-shot launcher for backend + frontend (Windows / PowerShell)
#
# Usage:
#   .\dev.ps1
#   .\dev.ps1 -BackendPort 8000 -FrontendPort 5173
#   .\dev.ps1 -NoReload          # 内测/长时间运行: 不启用 uvicorn --reload
#   .\dev.ps1 -Force             # 已有实例时先结束它再启动
#   $env:BACKEND_PORT='8000'; .\dev.ps1
#
# 进程输出直接重定向到 data\logs\*.log, 启动器只做有界 tail, 内存占用恒定。
# 停止请用 Ctrl-C (会结束整棵进程树); 直接点窗口 X 不会走到清理逻辑。
#
# If you see "running scripts is disabled":
#   Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned

[CmdletBinding()]
param(
    [int]$BackendPort  = 0,
    [int]$FrontendPort = 0,
    # 检测到已有后端实例时强制结束它再启动。默认拒绝启动, 避免多实例叠加。
    [switch]$Force,
    # 不启用 uvicorn --reload。内测/长时间运行时建议开启: 改文件不再触发
    # 进程重启, 也就不会反复做 1GB+ 的 enriched 全量预热。
    [switch]$NoReload
)

$ErrorActionPreference = 'Stop'

$Root        = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir  = Join-Path $Root 'backend'
$FrontendDir = Join-Path $Root 'frontend'
$EnvFile     = Join-Path $Root '.env'

# Read only launcher-owned keys. Do not execute .env as PowerShell code.
function Read-DotEnvValue($Path, $Name) {
    if (-not (Test-Path $Path)) { return $null }
    $escaped = [Regex]::Escape($Name)
    foreach ($line in Get-Content $Path) {
        if ($line -match "^\s*$escaped\s*=\s*(.*?)\s*$") {
            $value = $Matches[1].Trim()
            $value = ($value -replace '\s+#.*$', '').Trim()
            if ($value.Length -ge 2 -and
                (($value.StartsWith('"') -and $value.EndsWith('"')) -or
                 ($value.StartsWith("'") -and $value.EndsWith("'")))) {
                return $value.Substring(1, $value.Length - 2)
            }
            return $value
        }
    }
    return $null
}

$DotEnvHost = Read-DotEnvValue $EnvFile 'HOST'
$DotEnvPort = Read-DotEnvValue $EnvFile 'PORT'
$BindAddress = if ($env:HOST) { $env:HOST } elseif ($DotEnvHost) { $DotEnvHost } else { '0.0.0.0' }
$DisplayHost = if ($BindAddress -in @('0.0.0.0', '::')) { 'localhost' } else { $BindAddress }

# Port precedence: CLI arg > BACKEND_PORT env > PORT env > .env PORT > default
if ($BackendPort -le 0) {
    if ($env:BACKEND_PORT) { $BackendPort = [int]$env:BACKEND_PORT }
    elseif ($env:PORT)     { $BackendPort = [int]$env:PORT }
    elseif ($DotEnvPort)   { $BackendPort = [int]$DotEnvPort }
    else                   { $BackendPort = 3018 }
}
if ($FrontendPort -le 0) { $FrontendPort = if ($env:FRONTEND_PORT) { [int]$env:FRONTEND_PORT } else { 3011 } }

function Log-Info($m) { Write-Host "[dev] $m" -ForegroundColor DarkGray }
function Log-Ok  ($m) { Write-Host "[dev] $m" -ForegroundColor Green }
function Log-Warn($m) { Write-Host "[dev] $m" -ForegroundColor Yellow }
function Log-Err ($m) { Write-Host "[dev] $m" -ForegroundColor Red }

$BackendDirFull  = [System.IO.Path]::GetFullPath($BackendDir)
$FrontendDirFull = [System.IO.Path]::GetFullPath($FrontendDir)

function Get-ProcessTable {
    $table = @{}
    foreach ($proc in @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)) {
        $table[[int]$proc.ProcessId] = $proc
    }
    return $table
}

function Test-RepoOwnedProcess($proc, $role) {
    if (-not $proc) { return $false }
    $cmd = if ($proc.CommandLine) { [string]$proc.CommandLine } else { '' }
    $exe = if ($proc.ExecutablePath) { [string]$proc.ExecutablePath } else { '' }
    if ($role -eq 'backend') {
        return ($cmd -like '*uvicorn*app.main:app*') -and
               (($cmd -like "*$BackendDirFull*") -or ($exe -like "$BackendDirFull*"))
    }
    if ($role -eq 'frontend') {
        return ($cmd -like "*$FrontendDirFull*") -and
               (($cmd -like '*vite*') -or ($cmd -like '*pnpm*'))
    }
    return $false
}

function Find-RepoOwnerPid([int]$targetPid, [string]$role, $procTable) {
    $cur = $targetPid
    $owner = $null
    $visited = New-Object 'System.Collections.Generic.HashSet[int]'
    for ($hop = 0; $hop -le 6 -and $cur -gt 0; $hop++) {
        if (-not $visited.Add($cur)) { break }
        if (-not $procTable.ContainsKey($cur)) { break }
        $proc = $procTable[$cur]
        if (Test-RepoOwnedProcess $proc $role) {
            $owner = $cur
        }
        $cur = [int]$proc.ParentProcessId
    }
    return $owner
}

function Find-FreePort([int]$StartPort, [int[]]$ExcludePorts = @()) {
    $limit = [Math]::Min($StartPort + 100, 65535)
    for ($candidate = $StartPort + 1; $candidate -le $limit; $candidate++) {
        if ($ExcludePorts -contains $candidate) { continue }
        $listening = Get-NetTCPConnection -State Listen -LocalPort $candidate -ErrorAction SilentlyContinue
        if ($listening) { continue }
        $listener = $null
        try {
            $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $candidate)
            $listener.Start()
            return $candidate
        } catch {
            continue
        } finally {
            if ($listener) { try { $listener.Stop() } catch {} }
        }
    }
    return $null
}

function Inspect-Port([string]$name, [int]$port, $procTable) {
    $conns = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue
    if (-not $conns) {
        return [PSCustomObject]@{
            Name          = $name
            Port          = $port
            ZombieOnly    = $false
            RepoOwnerPids = @()
            ExternalProcs = @()
        }
    }
    $pids = @($conns.OwningProcess | Where-Object { $_ -gt 0 } | Sort-Object -Unique)
    $alive = @($pids | Where-Object {
        try { [System.Diagnostics.Process]::GetProcessById($_) | Out-Null; $true }
        catch { $false }
    })
    if ($alive.Count -eq 0) {
        return [PSCustomObject]@{
            Name          = $name
            Port          = $port
            ZombieOnly    = $true
            RepoOwnerPids = @()
            ExternalProcs = @()
        }
    }
    $repoOwners = New-Object 'System.Collections.Generic.HashSet[int]'
    $external = @()
    foreach ($p in $alive) {
        $ownerPid = Find-RepoOwnerPid -targetPid ([int]$p) -role $name -procTable $procTable
        if ($null -ne $ownerPid) {
            [void]$repoOwners.Add([int]$ownerPid)
        } else {
            $proc = if ($procTable.ContainsKey([int]$p)) { $procTable[[int]$p] } else { $null }
            $procName = if ($proc -and $proc.Name) { [string]$proc.Name } else { 'unknown' }
            $cmdLine = if ($proc -and $proc.CommandLine) { [string]$proc.CommandLine } else { '' }
            $external += [PSCustomObject]@{
                Pid         = [int]$p
                ProcessName = $procName
                CommandLine = $cmdLine
            }
        }
    }
    return [PSCustomObject]@{
        Name          = $name
        Port          = $port
        ZombieOnly    = $false
        RepoOwnerPids = @($repoOwners | Sort-Object)
        ExternalProcs = $external
    }
}

function Find-ExistingBackendPids($procTable) {
    $ids = @()
    foreach ($proc in $procTable.Values) {
        if ([int]$proc.ProcessId -eq $PID) { continue }
        if (Test-RepoOwnedProcess $proc 'backend') {
            $ids += [int]$proc.ProcessId
        }
    }
    return @($ids | Sort-Object -Unique)
}

function Stop-RepoPids([int[]]$pids) {
    foreach ($p in $pids) {
        $null = & cmd /c "taskkill /F /T /PID $p 2>nul"
        try { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue } catch {}
    }
}

function Wait-PortReleased([string]$name, [int]$port) {
    for ($i = 0; $i -lt 10; $i++) {
        Start-Sleep -Milliseconds 500
        $still = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue
        if (-not $still) {
            Log-Ok "port $port ($name) freed"
            return $true
        }
    }
    $anyAlive = @($still | Where-Object {
        try { [System.Diagnostics.Process]::GetProcessById($_.OwningProcess) | Out-Null; $true }
        catch { $false }
    })
    if ($anyAlive.Count -eq 0) {
        Log-Warn "port ${port} ($name) - processes gone but socket lingers, starting anyway"
        return $true
    }
    Log-Err "port ${port} ($name) still in use by live process(es). Inspect: Get-NetTCPConnection -LocalPort ${port}"
    return $false
}

function Get-DepsStamp([string[]]$Files, [string]$Extra = '') {
    $parts = @()
    foreach ($file in $Files) {
        if (Test-Path $file) {
            $hash = (Get-FileHash -Path $file -Algorithm SHA256).Hash.ToLowerInvariant()
            $parts += "$(Split-Path -Leaf $file):$hash"
        } else {
            $parts += "$(Split-Path -Leaf $file):missing"
        }
    }
    $parts += "extras=$Extra"
    return ($parts -join '|')
}

function Write-Utf8NoBom([string]$Path, [string]$Content) {
    $encoding = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($Path, $Content, $encoding)
}

# Force UTF-8 console output so child process logs aren't garbled
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
    $OutputEncoding           = New-Object System.Text.UTF8Encoding $false
} catch {}

# ===== 1. Dependency check =====
function Require-Cmd($cmd, $hint) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        Log-Err "$cmd not found"
        Write-Host "       install via: $hint"
        exit 1
    }
}

Require-Cmd 'uv'   'powershell -c "irm https://astral.sh/uv/install.ps1 | iex"   OR   winget install --id=astral-sh.uv'
Require-Cmd 'pnpm' 'npm i -g pnpm   OR   corepack enable; corepack prepare pnpm@9 --activate'

# ===== 2. Ownership-aware port preflight =====
# Never terminate external processes (even with -Force). Only confirmed
# repo-owned instances may be restarted when -Force is explicitly supplied.
$procTable = Get-ProcessTable
$backendPortInfo  = Inspect-Port 'backend'  $BackendPort  $procTable
$frontendPortInfo = Inspect-Port 'frontend' $FrontendPort $procTable

foreach ($info in @($backendPortInfo, $frontendPortInfo)) {
    if ($info.ZombieOnly) {
        Log-Warn "port $($info.Port) ($($info.Name)) - zombie socket (processes gone), starting anyway"
    }
}

$externalConflicts = @($backendPortInfo, $frontendPortInfo | Where-Object { $_.ExternalProcs.Count -gt 0 })
if ($externalConflicts.Count -gt 0) {
    foreach ($info in $externalConflicts) {
        foreach ($ext in $info.ExternalProcs) {
            Log-Err "port $($info.Port) ($($info.Name)) is in use by external process $($ext.ProcessName) (PID $($ext.Pid)); refusing to terminate it"
        }
    }
    $suggestedBackend = $BackendPort
    if ($backendPortInfo.ExternalProcs.Count -gt 0) {
        $suggestedBackend = Find-FreePort -StartPort $BackendPort -ExcludePorts @($FrontendPort)
    }
    $suggestedFrontend = $FrontendPort
    if ($frontendPortInfo.ExternalProcs.Count -gt 0) {
        $suggestedFrontend = Find-FreePort -StartPort $FrontendPort -ExcludePorts @($BackendPort, $suggestedBackend)
    }
    if ($suggestedBackend -and $suggestedFrontend) {
        Log-Warn "Retry with free ports: .\dev.ps1 -BackendPort $suggestedBackend -FrontendPort $suggestedFrontend"
    } else {
        Log-Warn 'Retry with explicit free ports: .\dev.ps1 -BackendPort <port> -FrontendPort <port>'
    }
    exit 1
}

$existingBackendPids = Find-ExistingBackendPids $procTable
$repoPidsToStop = @(
    @($existingBackendPids) +
    @($backendPortInfo.RepoOwnerPids) +
    @($frontendPortInfo.RepoOwnerPids) |
    Sort-Object -Unique
)

if ($repoPidsToStop.Count -gt 0) {
    if (-not $Force) {
        Log-Warn "检测到本项目已有实例 (PID: $($repoPidsToStop -join ', ')), 本次启动取消"
        Log-Warn '如需重启本项目实例, 请加 -Force; 或指定其他端口启动:'
        Log-Warn "  .\dev.ps1 -BackendPort $(Find-FreePort -StartPort $BackendPort -ExcludePorts @($FrontendPort)) -FrontendPort $(Find-FreePort -StartPort $FrontendPort -ExcludePorts @($BackendPort))"
        exit 1
    }
    Log-Warn "结束本项目已有实例 (PID: $($repoPidsToStop -join ', '))"
    Stop-RepoPids $repoPidsToStop
    Start-Sleep -Milliseconds 500
    if ($backendPortInfo.RepoOwnerPids.Count -gt 0 -and -not (Wait-PortReleased 'backend' $BackendPort)) { exit 1 }
    if ($frontendPortInfo.RepoOwnerPids.Count -gt 0 -and -not (Wait-PortReleased 'frontend' $FrontendPort)) { exit 1 }
}

# ===== 3. Dependency install (lockfile-hash guarded) =====
# Match Docker's whitespace-separated BACKEND_EXTRAS behavior so old CPUs can
# select Polars' rtcompat runtime before the backend starts.
$BackendExtras = $env:BACKEND_EXTRAS
if (-not (Test-Path Env:BACKEND_EXTRAS)) {
    $BackendExtras = Read-DotEnvValue $EnvFile 'BACKEND_EXTRAS'
}

$NormalizedExtras = (($BackendExtras -split '\s+' | Where-Object { $_ } | Sort-Object -Unique) -join ' ')
$BackendExtraArgs = @()
if (-not [string]::IsNullOrWhiteSpace($NormalizedExtras)) {
    foreach ($extra in ($NormalizedExtras -split '\s+' | Where-Object { $_ })) {
        $BackendExtraArgs += '--extra', $extra
    }
}

$BackendVenvPython = Join-Path $BackendDir '.venv\Scripts\python.exe'
$BackendStampPath  = Join-Path $BackendDir '.venv\.tsp-deps-stamp'
$BackendStamp      = Get-DepsStamp -Files @(
    (Join-Path $BackendDir 'uv.lock'),
    (Join-Path $BackendDir 'pyproject.toml')
) -Extra $NormalizedExtras
$CurrentBackendStamp = if (Test-Path $BackendStampPath) { (Get-Content -Raw $BackendStampPath).Trim() } else { '' }

if (-not (Test-Path $BackendVenvPython) -or $CurrentBackendStamp -ne $BackendStamp) {
    if (-not (Test-Path $BackendVenvPython)) {
        Log-Info 'first run - installing Python deps (1-2 min)...'
    } elseif ($BackendExtraArgs.Count) {
        Log-Info "syncing Python deps (lockfile/extras changed): $NormalizedExtras"
    } else {
        Log-Info 'syncing Python deps (uv.lock/pyproject.toml changed)...'
    }
    Push-Location $BackendDir
    try { & uv sync --frozen @BackendExtraArgs } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { Log-Err 'uv sync failed'; exit 1 }
    Write-Utf8NoBom -Path $BackendStampPath -Content $BackendStamp
    Log-Ok 'backend deps synced'
}

$FrontendNodeModules = Join-Path $FrontendDir 'node_modules'
$FrontendStampPath   = Join-Path $FrontendNodeModules '.tsp-deps-stamp'
$FrontendLockPath    = Join-Path $FrontendDir 'pnpm-lock.yaml'
$FrontendStamp       = Get-DepsStamp -Files @(
    $FrontendLockPath,
    (Join-Path $FrontendDir 'package.json')
)
$CurrentFrontendStamp = if (Test-Path $FrontendStampPath) { (Get-Content -Raw $FrontendStampPath).Trim() } else { '' }

if (-not (Test-Path $FrontendNodeModules) -or $CurrentFrontendStamp -ne $FrontendStamp) {
    $pnpmInstallArgs = if (Test-Path $FrontendLockPath) { @('install', '--frozen-lockfile') } else { @('install') }
    Log-Info 'syncing Node deps (lockfile/package.json changed or missing node_modules)...'
    Push-Location $FrontendDir
    try { & pnpm @pnpmInstallArgs } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { Log-Err 'pnpm install failed'; exit 1 }
    Write-Utf8NoBom -Path $FrontendStampPath -Content $FrontendStamp
    Log-Ok 'frontend deps synced'
}

# ===== 4. Banner (ASCII so it renders on any codepage) =====
Write-Host ''
Write-Host '+----------------------------------------------+' -ForegroundColor Blue
Write-Host '|  turbo-stock-panel                           |' -ForegroundColor Blue
Write-Host '|                                              |' -ForegroundColor Blue
Write-Host "|  backend   http://${DisplayHost}:$BackendPort"  -ForegroundColor Blue
Write-Host "|  frontend  http://${DisplayHost}:$FrontendPort" -ForegroundColor Blue
Write-Host '|                                              |' -ForegroundColor Blue
Write-Host '|  Ctrl-C closes both                          |' -ForegroundColor Blue
Write-Host '+----------------------------------------------+' -ForegroundColor Blue
Write-Host ''

# ===== 5. Launch processes =====
# 输出由操作系统直接重定向到日志文件, PowerShell 只持有 PID, 不参与数据搬运。
#
# 旧实现用 Start-Job + 每 150ms Receive-Job 轮询: Start-Job 会把每一行原生输出
# 包装成带 job/runspace 元数据的 PSObject 存进 job 输出集合。当生产快于消费
# (控制台滚动缓冲、窗口最小化、RDP 断开、日志音量突增) 时对象持续堆积且不及时
# 释放 —— 实测开盘跑到中午, 启动器单个 powershell.exe 可占十几 GB。改为文件
# 重定向后, 启动器内存与日志总量无关; 控制台只做「读新增字节」的有界 tail。
$LogDir = Join-Path $Root 'data\logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$BackendOutLog  = Join-Path $LogDir 'backend.out.log'
$BackendErrLog  = Join-Path $LogDir 'backend.err.log'
$FrontendOutLog = Join-Path $LogDir 'frontend.out.log'
$FrontendErrLog = Join-Path $LogDir 'frontend.err.log'

# 每次启动重置本会话日志 (后端自身的 data\logs\backend.log 已有轮转, 这里只放转发副本)
foreach ($f in @($BackendOutLog, $BackendErrLog, $FrontendOutLog, $FrontendErrLog)) {
    Remove-Item $f -Force -ErrorAction SilentlyContinue
}

$env:PYTHONUNBUFFERED = '1'
# Start-Process 的 -ArgumentList 按空格拼接, 含空格的路径必须自带引号
function Quote-Arg($value) {
    if ($value -match '[\s"]') { return '"' + ($value -replace '"', '\"') + '"' }
    return $value
}

$BackendArgs = @('-m', 'uvicorn', 'app.main:app')
if (Test-Path $EnvFile) { $BackendArgs += @('--env-file', (Quote-Arg $EnvFile)) }
if (-not $NoReload) { $BackendArgs += '--reload' }
$BackendArgs += @('--host', $BindAddress, '--port', [string]$BackendPort)

$env:BACKEND_HOST = $BindAddress
$env:BACKEND_PORT = [string]$BackendPort
$pnpmExe = (Get-Command 'pnpm.cmd' -ErrorAction SilentlyContinue).Source
if (-not $pnpmExe) { $pnpmExe = (Get-Command 'pnpm' -ErrorAction SilentlyContinue).Source }
if (-not $pnpmExe) {
    Log-Err 'pnpm not found'
    exit 1
}

# ===== 6. Cleanup =====
$script:cleaning = $false
function Cleanup-All {
    if ($script:cleaning) { return }
    $script:cleaning = $true
    Write-Host ''
    Log-Info 'shutting down...'

    # /T 结束整棵树 (uvicorn --reload 的父进程 + server 子进程 / pnpm + vite + esbuild)
    foreach ($proc in @($backendProc, $frontendProc)) {
        if ($proc -and -not $proc.HasExited) {
            $null = & cmd /c "taskkill /F /T /PID $($proc.Id) 2>nul"
        }
    }
    if ($script:tails) {
        foreach ($state in @($script:tails.Values)) {
            if ($state -and $state.Reader) {
                try { $state.Reader.Dispose() } catch {}
            }
        }
    }
    Log-Ok "bye (logs: $LogDir)"
}

# ===== 7. Bounded log tail =====
# 每个日志文件一个 StreamReader, 每轮只消费「上次之后新增的内容」。
# 内存占用 = StreamReader 解码缓冲 + 一行待拼接文本, 与日志总量无关。
# StreamReader 负责 UTF-8 解码, 多字节字符跨读边界也不会被截断成乱码。
$script:tails = @{}
foreach ($p in @($BackendOutLog, $BackendErrLog, $FrontendOutLog, $FrontendErrLog)) {
    $script:tails[$p] = @{ Reader = $null; LastLength = 0L; Pending = '' }
}
$MaxPending = 64KB

function Open-LogTail($path) {
    $fs = [System.IO.File]::Open($path, [System.IO.FileMode]::Open,
        [System.IO.FileAccess]::Read,
        [System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete)
    return New-Object System.IO.StreamReader(
        $fs, (New-Object System.Text.UTF8Encoding($false)))
}

function Read-NewLogLines($path, $prefix, $color) {
    $state = $script:tails[$path]
    if (-not $state) { return }
    try {
        if ($null -eq $state.Reader) {
            if (-not (Test-Path $path)) { return }
            $state.Reader = Open-LogTail $path
        } elseif ($state.Reader.BaseStream.Length -lt $state.LastLength) {
            # 文件被重置/替换 → 从头重新跟随
            $state.Reader.Dispose()
            $state.Reader = Open-LogTail $path
            $state.Pending = ''
        }
        $state.LastLength = $state.Reader.BaseStream.Length

        # ReadToEnd: 从当前位置读到末尾, 只取新增部分
        $chunk = $state.Reader.ReadToEnd()
        if ([string]::IsNullOrEmpty($chunk)) { return }

        $text = $state.Pending + $chunk
        $complete = $text.EndsWith("`n")
        $lines = $text -split "`n"
        if ($complete) {
            $state.Pending = ''
            if ($lines.Count -gt 0) { $lines = $lines[0..($lines.Count - 2)] }
        } else {
            # 末尾没有换行 = 这行可能还没写完, 留到下一轮
            $state.Pending = $lines[-1]
            $lines = if ($lines.Count -gt 1) { $lines[0..($lines.Count - 2)] } else { @() }
            if ($state.Pending.Length -gt $MaxPending) {
                Write-Host $prefix -NoNewline -ForegroundColor $color
                Write-Host ($state.Pending.Substring(0, $MaxPending) + ' ...[truncated]')
                $state.Pending = ''
            }
        }
        foreach ($line in $lines) {
            Write-Host $prefix -NoNewline -ForegroundColor $color
            Write-Host $line.TrimEnd("`r")
        }
    } catch {
        # 日志读取失败绝不能拖垮启动器
    }
}

# ===== 8. Launch + main loop =====
# 启动与主循环同处一个 try/finally: 任一 Start-Process 失败或 Ctrl-C 都会走
# Cleanup-All, 不留下半套进程。
$interactiveConsole = $false
try { $interactiveConsole = -not [Console]::IsInputRedirected } catch {}
$prevCtrlC = $false
if ($interactiveConsole) {
    try { $prevCtrlC = [Console]::TreatControlCAsInput } catch { $interactiveConsole = $false }
}
try {
    $backendProc = Start-Process `
        -FilePath (Join-Path $BackendDir '.venv\Scripts\python.exe') `
        -ArgumentList $BackendArgs `
        -WorkingDirectory $BackendDir `
        -RedirectStandardOutput $BackendOutLog `
        -RedirectStandardError  $BackendErrLog `
        -NoNewWindow -PassThru

    # .cmd 不是可执行文件: 关闭 shell 执行 (重定向输出时必须) 后要走 cmd.exe /c。
    # 整条命令作为一个参数交给 cmd 解析, 避免 Start-Process 自行拼接时加错引号。
    $cmdExe = if ($env:ComSpec) { $env:ComSpec } else { 'cmd.exe' }
    $frontendCmd = '"{0}" dev --host {1} --port {2}' -f $pnpmExe, $BindAddress, $FrontendPort
    $frontendProc = Start-Process `
        -FilePath $cmdExe `
        -ArgumentList @('/c', $frontendCmd) `
        -WorkingDirectory $FrontendDir `
        -RedirectStandardOutput $FrontendOutLog `
        -RedirectStandardError  $FrontendErrLog `
        -NoNewWindow -PassThru

    # Only intercept Ctrl-C via Console input when stdin is interactive.
    if ($interactiveConsole) {
        [Console]::TreatControlCAsInput = $true
    }

    while ($true) {
        if ($interactiveConsole) {
            if ([Console]::KeyAvailable) {
                $key = [Console]::ReadKey($true)
                if (($key.Modifiers -band [ConsoleModifiers]::Control) -and $key.Key -eq 'C') {
                    break
                }
            }
        }

        Read-NewLogLines $BackendOutLog  '[backend ] ' Blue
        Read-NewLogLines $BackendErrLog  '[backend ] ' Blue
        Read-NewLogLines $FrontendOutLog '[frontend] ' Green
        Read-NewLogLines $FrontendErrLog '[frontend] ' Green

        if ($backendProc.HasExited -or $frontendProc.HasExited) {
            Log-Warn 'one of the processes exited; closing the other...'
            break
        }

        Start-Sleep -Milliseconds 300
    }
}
finally {
    if ($interactiveConsole) {
        try { [Console]::TreatControlCAsInput = $prevCtrlC } catch {}
    }
    Cleanup-All
}
