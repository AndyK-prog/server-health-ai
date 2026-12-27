[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[^/\s]+/[^/\s]+$')]
    [string]$Repo,

    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version,

    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\ServerHealthAI'),

    [string]$BaseUrl = "",

    [switch]$NoStart
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($PSVersionTable.PSEdition -eq 'Desktop') {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
}

if ($env:USERPROFILE -match '[^\x20-\x7E]') {
    Write-Warning 'Путь профиля содержит non-ASCII символы. Если Ollama не сможет загрузить модель, используйте OLLAMA_MODELS=C:\ollama-models по инструкции в docs/troubleshooting.md.'
}

$asset = "ServerHealthAI-$Version-windows-x64.zip"
if ([string]::IsNullOrWhiteSpace($BaseUrl)) {
    $BaseUrl = "https://github.com/$Repo/releases/download/v$Version"
}
$work = Join-Path $env:TEMP "ServerHealthAI-install-$([guid]::NewGuid())"

if (Test-Path -LiteralPath $InstallDir) {
    throw "Приложение уже установлено: $InstallDir. Обновление этим сценарием не выполняется."
}

try {
    New-Item -ItemType Directory -Path $work | Out-Null
    $archive = Join-Path $work $asset
    $checksums = Join-Path $work 'SHA256SUMS.txt'

    Invoke-WebRequest -Uri "$BaseUrl/$asset" -OutFile $archive -UseBasicParsing
    Invoke-WebRequest -Uri "$BaseUrl/SHA256SUMS.txt" -OutFile $checksums -UseBasicParsing

    $checksumLine = Get-Content -LiteralPath $checksums |
        Where-Object { $_ -match "\s+$([regex]::Escape($asset))$" } |
        Select-Object -First 1
    if (-not $checksumLine) {
        throw "Контрольная сумма для $asset не найдена."
    }

    $expected = ($checksumLine -split '\s+')[0].ToUpperInvariant()
    $actual = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
    if ($actual -ne $expected) {
        throw "SHA256 не совпадает. Установка отменена."
    }

    Expand-Archive -LiteralPath $archive -DestinationPath $work
    $unpacked = Join-Path $work 'ServerHealthAI'
    $executable = Join-Path $unpacked 'ServerHealthAI.exe'
    if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
        throw "В архиве отсутствует ServerHealthAI.exe."
    }

    $installParent = Split-Path -Parent $InstallDir
    New-Item -ItemType Directory -Force -Path $installParent | Out-Null
    Move-Item -LiteralPath $unpacked -Destination $InstallDir

    Write-Host "Server Health AI $Version установлен: $InstallDir"
    Write-Host "Данные будут созданы в: $env:LOCALAPPDATA\ServerHealthAI"
    if (-not $NoStart) {
        $installedExecutable = Join-Path $InstallDir 'ServerHealthAI.exe'
        & $installedExecutable
    }
}
finally {
    if (Test-Path -LiteralPath $work) {
        Remove-Item -LiteralPath $work -Recurse -Force
    }
}
