# Run with: powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
$ErrorActionPreference = 'Stop'
$script:LocalProjectRoot = $PSScriptRoot
$script:BootstrapStage = 'checking .env'

function Invoke-CheckedNative {
    param([string]$FilePath, [string[]]$ArgumentList, [switch]$AllowFailure)
    & $FilePath @ArgumentList | Out-Host
    $code = $LASTEXITCODE
    if ($code -ne 0 -and !$AllowFailure) { throw 'Native command failed.' }
    return $code
}

function Get-LocalSha256 {
    param([string]$Path)
    $hasher = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($Path)
    try { return [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $hasher.Dispose() }
}

function Install-LocalUv {
    param([string]$ToolsRoot)
    $uvDir = Join-Path $ToolsRoot 'uv'
    $uvPath = Join-Path $uvDir 'uv.exe'
    if (Test-Path -LiteralPath $uvPath -PathType Leaf) { return $uvPath }
    $existing = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($existing) { return $existing.Source }
    [void][IO.Directory]::CreateDirectory($uvDir)
    $installer = Join-Path $uvDir 'install.ps1'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://astral.sh/uv/install.ps1' -OutFile $installer
    $env:UV_INSTALL_DIR = $uvDir
    $env:UV_NO_MODIFY_PATH = '1'
    try {
        $windowsPowerShell = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
        [void](Invoke-CheckedNative $windowsPowerShell @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', $installer))
    } finally {
        Remove-Item Env:UV_INSTALL_DIR, Env:UV_NO_MODIFY_PATH -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
    }
    if (!(Test-Path -LiteralPath $uvPath -PathType Leaf)) { throw 'uv install incomplete.' }
    return $uvPath
}

function Install-LocalCloudflared {
    param([string]$ToolsRoot)
    $version = '2026.11.2'
    $sha256 = '555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113'
    $install = Join-Path $ToolsRoot ('cloudflared-' + $version)
    $exe = Join-Path $install 'cloudflared.exe'
    if (Test-Path -LiteralPath $exe -PathType Leaf) {
        if ((Get-LocalSha256 $exe) -eq $sha256) { return $exe }
        Remove-Item -LiteralPath $exe -Force
        throw 'cloudflared SHA256 verification failed.'
    }
    [void][IO.Directory]::CreateDirectory($install)
    $download = $exe + '.download'
    try {
        Invoke-WebRequest -UseBasicParsing -Uri ('https://github.com/cloudflare/cloudflared/releases/download/' + $version + '/cloudflared-windows-amd64.exe') -OutFile $download
        if ((Get-LocalSha256 $download) -ne $sha256) { throw 'cloudflared SHA256 verification failed.' }
        Move-Item -LiteralPath $download -Destination $exe -Force
    } finally {
        if (Test-Path -LiteralPath $download) { Remove-Item -LiteralPath $download -Force }
    }
    return $exe
}

function Install-LocalPostgres {
    param([string]$ToolsRoot)
    $version = 'postgresql-17.12-2'
    $sha256 = '520c8c6f19abb3b31fa83ec5e486e2f769eedd7593d94e60a7cda8a5bfb4df91'
    $install = Join-Path $ToolsRoot $version
    $bin = Join-Path $install 'pgsql\bin'
    $marker = Join-Path $install '.complete'
    if ((Test-Path -LiteralPath $marker -PathType Leaf) -and
        ((Get-Content -LiteralPath $marker -Raw).Trim() -eq $sha256) -and
        (Test-Path -LiteralPath (Join-Path $bin 'postgres.exe') -PathType Leaf)) { return $bin }
    [void][IO.Directory]::CreateDirectory($ToolsRoot)
    $archive = Join-Path $ToolsRoot ($version + '-windows-x64-binaries.zip')
    $download = $archive + '.download'
    $staging = Join-Path $ToolsRoot ($version + '.installing')
    try {
        if (!(Test-Path -LiteralPath $archive -PathType Leaf)) {
            Invoke-WebRequest -UseBasicParsing -Uri ('https://get.enterprisedb.com/postgresql/' + $version + '-windows-x64-binaries.zip') -OutFile $download
            Move-Item -LiteralPath $download -Destination $archive -Force
        }
        if ((Get-LocalSha256 $archive) -ne $sha256) {
            Remove-Item -LiteralPath $archive -Force
            throw 'PostgreSQL SHA256 verification failed.'
        }
        # Only the two fixed installer-owned directories may be replaced.
        foreach ($target in @($staging, $install)) {
            $absolute = [IO.Path]::GetFullPath($target)
            if ([IO.Path]::GetDirectoryName($absolute) -ne [IO.Path]::GetFullPath($ToolsRoot).TrimEnd('\')) {
                throw 'Invalid tool-cache directory.'
            }
            if (Test-Path -LiteralPath $absolute) { Remove-Item -LiteralPath $absolute -Recurse -Force }
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [IO.Compression.ZipFile]::OpenRead($archive)
        try {
            $stagingPrefix = [IO.Path]::GetFullPath($staging).TrimEnd('\') + '\'
            foreach ($entry in $zip.Entries) {
                if ($entry.FullName -notmatch '^pgsql/(bin|lib|share)/' -or $entry.FullName.EndsWith('/')) { continue }
                $destination = [IO.Path]::GetFullPath((Join-Path $staging $entry.FullName))
                if (!$destination.StartsWith($stagingPrefix, [StringComparison]::OrdinalIgnoreCase)) { throw 'Invalid PostgreSQL archive path.' }
                [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
                [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $destination, $true)
            }
        } finally { $zip.Dispose() }
        foreach ($program in @('postgres.exe', 'initdb.exe', 'pg_ctl.exe', 'psql.exe')) {
            if (!(Test-Path -LiteralPath (Join-Path $staging ('pgsql\bin\' + $program)) -PathType Leaf)) {
                throw 'PostgreSQL extraction incomplete.'
            }
        }
        Set-Content -LiteralPath (Join-Path $staging '.complete') -Value $sha256 -Encoding ASCII
        Move-Item -LiteralPath $staging -Destination $install
    } finally {
        if (Test-Path -LiteralPath $download) { Remove-Item -LiteralPath $download -Force }
    }
    return $bin
}

function Install-LocalVCLibs {
    param([string]$ToolsRoot, [string]$PostgresBin)
    $sha256 = 'b56a9101f706f9d95f815f5b7fa6efbac972e86573d378b96a07cff5540c5961'
    $dlls = @('vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll', 'msvcp140_1.dll',
        'msvcp140_2.dll', 'msvcp140_atomic_wait.dll', 'msvcp140_codecvt_ids.dll', 'concrt140.dll')
    $marker = Join-Path $PostgresBin '.vclibs.complete'
    if ((Test-Path -LiteralPath $marker -PathType Leaf) -and
        ((Get-Content -LiteralPath $marker -Raw).Trim() -eq $sha256) -and
        !@($dlls | Where-Object { !(Test-Path -LiteralPath (Join-Path $PostgresBin $_) -PathType Leaf) }).Count) { return }
    [void][IO.Directory]::CreateDirectory($ToolsRoot)
    $archive = Join-Path $ToolsRoot 'Microsoft.VCLibs.x64.14.00.Desktop.appx.zip'
    $download = $archive + '.download'
    try {
        if (!(Test-Path -LiteralPath $archive -PathType Leaf)) {
            Invoke-WebRequest -UseBasicParsing -Uri 'https://aka.ms/Microsoft.VCLibs.x64.14.00.Desktop.appx' -OutFile $download
            Move-Item -LiteralPath $download -Destination $archive -Force
        }
        if ((Get-LocalSha256 $archive) -ne $sha256) {
            Remove-Item -LiteralPath $archive -Force
            throw 'Microsoft VCLibs SHA256 verification failed.'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [IO.Compression.ZipFile]::OpenRead($archive)
        try {
            foreach ($dll in $dlls) {
                if (!$zip.GetEntry($dll)) { throw 'Microsoft VCLibs archive incomplete.' }
            }
            [void][IO.Directory]::CreateDirectory($PostgresBin)
            foreach ($dll in $dlls) {
                [IO.Compression.ZipFileExtensions]::ExtractToFile($zip.GetEntry($dll), (Join-Path $PostgresBin $dll), $true)
            }
        } finally { $zip.Dispose() }
        Set-Content -LiteralPath $marker -Value $sha256 -Encoding ASCII
    } finally {
        if (Test-Path -LiteralPath $download) { Remove-Item -LiteralPath $download -Force }
    }
}

function Open-LocalToolsLock {
    param([string]$ToolsRoot)
    $deadline = [DateTime]::UtcNow.AddMinutes(2)
    $lockPath = Join-Path $ToolsRoot '.install.lock'
    while ($true) {
        try { return [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None) }
        catch [IO.IOException] {
            if ([DateTime]::UtcNow -ge $deadline) { throw 'Another setup is still installing tools.' }
            Start-Sleep -Milliseconds 300
        }
    }
}

function Invoke-LocalBootstrap {
    $toolLock = $null
    $savedEnvironment = @{}
    $environmentPrepared = $false
    $oldLocation = Get-Location
    try {
        $script:BootstrapStage = 'checking .env (copy .env.example and configure it first)'
        if (!(Test-Path -LiteralPath (Join-Path $script:LocalProjectRoot '.env') -PathType Leaf)) { throw 'Missing .env.' }
        $script:BootstrapStage = 'checking Windows 10/11 x64 and PowerShell 5.1+'
        if ($PSVersionTable.PSVersion -lt [Version]'5.1' -or ![Environment]::Is64BitOperatingSystem -or !$env:LOCALAPPDATA) {
            throw 'Unsupported platform.'
        }
        Set-Location -LiteralPath $script:LocalProjectRoot
        # uv must resolve this package even when launched from an activated environment.
        $environmentPrepared = $true
        foreach ($item in @(Get-ChildItem Env: | Where-Object { $_.Name -like 'UV_*' -or $_.Name -in @('VIRTUAL_ENV', 'PYTHONHOME', 'PYTHONPATH', 'PYTHON_DOTENV_DISABLED') })) {
            $savedEnvironment[$item.Name] = $item.Value
            [Environment]::SetEnvironmentVariable($item.Name, $null, 'Process')
        }
        $env:UV_PROJECT_ENVIRONMENT = Join-Path $script:LocalProjectRoot '.venv'
        $env:UV_NO_ENV_FILE = '1'
        $env:UV_NO_CONFIG = '1'
        $env:PYTHON_DOTENV_DISABLED = '1'
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $tools = Join-Path $env:LOCALAPPDATA 'SOADiscordDemo\tools'
        if ($tools -match '[^\x00-\x7F]') {
            $script:BootstrapStage = 'selecting a PostgreSQL tool path (extract this package to an ASCII-only folder, for example C:\SOA_Demo)'
            if ($script:LocalProjectRoot -match '[^\x00-\x7F]') { throw 'No ASCII tool-cache path.' }
            $tools = Join-Path $script:LocalProjectRoot '.local\tools'
        }
        [void][IO.Directory]::CreateDirectory($tools)
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $tools 'python'
        $env:UV_CACHE_DIR = Join-Path $tools 'uv-cache'
        $script:BootstrapStage = 'waiting for the local tool installer'
        $toolLock = Open-LocalToolsLock $tools
        $script:BootstrapStage = 'installing uv from astral.sh'
        Write-Host 'Preparing uv and Python 3.13...'
        $uv = Install-LocalUv $tools
        $script:BootstrapStage = 'installing Python 3.13'
        [void](Invoke-CheckedNative $uv @('python', 'install', '3.13'))
        $script:BootstrapStage = 'restoring Python dependencies from uv.lock'
        [void](Invoke-CheckedNative $uv @('sync', '--project', $script:LocalProjectRoot, '--python', '3.13', '--frozen', '--no-dev'))
        $script:BootstrapStage = 'installing and verifying portable PostgreSQL'
        Write-Host 'Preparing portable PostgreSQL (the first download is about 369 MiB)...'
        $postgresBin = Install-LocalPostgres $tools
        $script:BootstrapStage = 'installing verified Microsoft Visual C++ runtime DLLs beside PostgreSQL'
        Install-LocalVCLibs $tools $postgresBin
        $script:BootstrapStage = 'checking PostgreSQL runtime'
        [void](Invoke-CheckedNative (Join-Path $postgresBin 'postgres.exe') @('--version'))
        $script:BootstrapStage = 'installing and verifying portable cloudflared'
        Write-Host 'Preparing cloudflared for the public HTTPS demo URL...'
        $cloudflared = Install-LocalCloudflared $tools
        $toolLock.Dispose()
        $toolLock = $null
        $script:BootstrapStage = 'running the localhost demo'
        Write-Host 'Starting the localhost demo. Keep this terminal open; press Ctrl+C to stop.'
        $python = Join-Path $script:LocalProjectRoot '.venv\Scripts\python.exe'
        return (Invoke-CheckedNative $python @('-m', 'scripts.localhost', '--postgres-bin', $postgresBin, '--cloudflared', $cloudflared) -AllowFailure)
    } catch {
        Write-Host ('Setup failed while ' + $script:BootstrapStage + '.') -ForegroundColor Red
        return 1
    } finally {
        if ($toolLock) { $toolLock.Dispose() }
        if ($environmentPrepared) {
            foreach ($name in @('UV_PROJECT_ENVIRONMENT', 'UV_NO_ENV_FILE', 'UV_NO_CONFIG', 'UV_PYTHON_INSTALL_DIR', 'UV_CACHE_DIR', 'PYTHON_DOTENV_DISABLED')) {
                [Environment]::SetEnvironmentVariable($name, $null, 'Process')
            }
            foreach ($name in $savedEnvironment.Keys) { [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name], 'Process') }
        }
        Set-Location -LiteralPath $oldLocation.Path
    }
}

if ($MyInvocation.InvocationName -ne '.') { exit (Invoke-LocalBootstrap) }
