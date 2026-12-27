<#
.SYNOPSIS
  在 Windows 上重播音影片時間軸實驗室：真正的 NVENC、真正的 mpv、真正的產品匯出。

.DESCRIPTION
  預設使用專案自己的 Python 與隨附的 FFmpeg、mpv，測到的就是使用者手上的組合。
  結果寫到 work\replay\summary.json。沒有的硬體或工具會列為「未執行」，不會算通過。
  不會更動產品檔案、設定或顯示卡驅動；產品以隔離的使用者資料夾執行。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File windows\replay.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File windows\replay.ps1 -Only product -Encoder h264_nvenc
#>
param(
    [string]$Python = '',
    [string]$Repo = '',
    [string]$FFmpeg = '',
    [string]$Mpv = '',
    [string]$Out = '',
    [ValidateSet('', 'doctor', 'selfcheck', 'matrix', 'cuts', 'preview', 'repro', 'product')]
    [string]$Only = '',
    [string]$Encoder = '',
    [switch]$Quick,
    [switch]$KeepMedia
)
$ErrorActionPreference = 'Stop'
$lab = Split-Path -Parent $PSScriptRoot
if (-not $Repo) { $Repo = Split-Path -Parent (Split-Path -Parent $lab) }
if (-not $Out) { $Out = Join-Path $lab 'work\replay' }

function Find-First([string[]]$Candidates) {
    foreach ($path in $Candidates) { if ($path -and (Test-Path -LiteralPath $path -PathType Leaf)) { return $path } }
    return ''
}

if (-not $Python) {
    $Python = Find-First @((Join-Path $Repo '.venv-main\Scripts\python.exe'), (Join-Path $Repo '.venv\Scripts\python.exe'))
}
if (-not $Python) { throw '找不到產品的 Python。請用 -Python 指定 python.exe 的完整路徑。' }
if (-not $FFmpeg) { $FFmpeg = Find-First @((Join-Path $Repo 'tools\ffmpeg\bin\ffmpeg.exe')) }
if (-not $Mpv) { $Mpv = Find-First @((Join-Path $Repo 'tools\mpv\mpv.exe')) }

# Only this process and its children see these; the user's own settings stay as they are.
if ($FFmpeg) { $env:MTLAB_FFMPEG = $FFmpeg } else { Write-Warning '找不到隨附的 FFmpeg，改用 PATH 裡的；結果不能代表產品隨附的版本。' }
if ($Mpv) { $env:MTLAB_MPV = $Mpv } else { Write-Warning '找不到隨附的 mpv，改用 PATH 裡的；沒有時預覽檢查列為未執行。' }
$env:PYTHONUTF8 = '1'

& $Python -c "import numpy"
if ($LASTEXITCODE -ne 0) { throw "這個 Python 沒有 numpy：$Python" }

$arguments = @('-m', 'mtlab')
if ($Only) {
    $arguments += $Only
    if ($Encoder -and ($Only -in @('matrix', 'cuts', 'product'))) { $arguments += @('--encoder', $Encoder) }
    if ($Only -eq 'product') { $arguments += @('--python', $Python, '--repo', $Repo) }
    if ($Quick -and $Only -eq 'cuts') { $arguments += '--quick' }
    $arguments += @('--out', (Join-Path $Out "$Only.json"))
} else {
    $arguments += @('replay', '--python', $Python, '--repo', $Repo, '--out', $Out)
    if ($Quick) { $arguments += '--quick' }
    if ($KeepMedia) { $arguments += '--keep' }
}

Push-Location $lab
try {
    & $Python @arguments
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
Write-Host "結果資料夾：$Out"
exit $code
