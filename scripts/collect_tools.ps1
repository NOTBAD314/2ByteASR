[CmdletBinding()]
param([string]$ToolsDir = "")

# 收集内置工具（tools/）：ffmpeg、minGit、Python 安装器、uv —— 离线安装依赖。
# 便携包构建与 Setup 安装包共用；目标目录已就绪时跳过（下载一次多包复用）。
#
# 用法：powershell -ExecutionPolicy Bypass -File scripts/collect_tools.ps1 [-ToolsDir <dir>]
# 默认输出：项目根 tools/（Setup 与便携包共享的本地缓存）

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ProjectRoot = Split-Path -Parent $PSScriptRoot
if (-not $ToolsDir) { $ToolsDir = Join-Path $ProjectRoot "tools" }


function Invoke-Download {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$OutFile
    )
    # 部分站点（download.pytorch.org）会拒绝 PowerShell 默认 UA，先试
    # Invoke-WebRequest，失败改用 curl 回退；多次尝试以对抗网络抖动。
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing -TimeoutSec 300 `
                -UserAgent "Mozilla/5.0 (Windows NT 10.0; Win64; x64)" -ErrorAction Stop
            if ((Get-Item $OutFile).Length -gt 50KB) { return }
            Write-Warning "文件不完整（$Url），重试..."
        } catch {
            Write-Warning "下载失败（$Url）：$($_.Exception.Message)，改用 curl ..."
        }
        if (-not ((Test-Path $OutFile) -and (Get-Item $OutFile).Length -gt 50KB)) {
            Remove-Item $OutFile -Force -ErrorAction SilentlyContinue
            & curl.exe -L --fail --silent --show-error `
                -A "Mozilla/5.0 (Windows NT 10.0; Win64; x64)" -o $OutFile $Url
            if ($LASTEXITCODE -eq 0 -and (Test-Path $OutFile) -and (Get-Item $OutFile).Length -gt 50KB) {
                return
            }
            Write-Warning "curl 下载失败（$Url），重试（$attempt/3）..."
        }
        Start-Sleep -Seconds 5
    }
    throw "下载失败：$Url"
}


$ready = (Test-Path (Join-Path $ToolsDir "ffmpeg\bin\ffmpeg.exe")) -and
         (Test-Path (Join-Path $ToolsDir "ffmpeg\bin\ffprobe.exe")) -and
         (Test-Path (Join-Path $ToolsDir "git\cmd\git.exe")) -and
         (Test-Path (Join-Path $ToolsDir "uv.exe")) -and
         (Test-Path (Join-Path $ToolsDir "python-3.10.11-amd64.exe")) -and
         (Test-Path (Join-Path $ToolsDir "python-3.12.10-amd64.exe"))
if ($ready) {
    Write-Host "[工具] 已就绪，跳过收集：$ToolsDir" -ForegroundColor Green
    exit 0
}

New-Item -ItemType Directory -Path $ToolsDir -Force | Out-Null
$tmpDownload = Join-Path $env:TEMP "2byteasr-tools"
New-Item -ItemType Directory -Path $tmpDownload -Force | Out-Null

# FFmpeg（gyan.dev essentials，含 ffmpeg/ffprobe）
Write-Host "[工具] 下载 FFmpeg ..." -ForegroundColor Cyan
$ffmpegZip = Join-Path $tmpDownload "ffmpeg.zip"
Invoke-Download "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" $ffmpegZip
Expand-Archive $ffmpegZip (Join-Path $tmpDownload "ffmpeg") -Force
$ffBin = Get-ChildItem (Join-Path $tmpDownload "ffmpeg") -Recurse -Directory | Where-Object { $_.Name -eq "bin" } | Select-Object -First 1
if (-not $ffBin) { throw "FFmpeg 解压后未找到 bin 目录。" }
New-Item -ItemType Directory -Path (Join-Path $ToolsDir "ffmpeg\bin") -Force | Out-Null
Copy-Item (Join-Path $ffBin.FullName "ffmpeg.exe") (Join-Path $ToolsDir "ffmpeg\bin") -Force
Copy-Item (Join-Path $ffBin.FullName "ffprobe.exe") (Join-Path $ToolsDir "ffmpeg\bin") -Force

# minGit（Git for Windows 精简便携版，含 git）；多源备援（国内代理 → GitHub 官方）
Write-Host "[工具] 下载 minGit ..." -ForegroundColor Cyan
$gitZip = Join-Path $tmpDownload "mingit.zip"
$gitDownloaded = $false
foreach ($gitUrl in @(
    "https://ghfast.top/https://github.com/git-for-windows/git/releases/download/v2.55.0.windows.3/MinGit-2.55.0.3-64-bit.zip",
    "https://ghproxy.net/https://github.com/git-for-windows/git/releases/download/v2.55.0.windows.3/MinGit-2.55.0.3-64-bit.zip",
    "https://github.com/git-for-windows/git/releases/download/v2.55.0.windows.3/MinGit-2.55.0.3-64-bit.zip"
)) {
    try { Invoke-Download $gitUrl $gitZip; $gitDownloaded = $true; break } catch { Write-Warning "minGit 下载失败（$gitUrl）" }
}
if (-not $gitDownloaded) { throw "minGit 下载失败（国内网络受限）。" }
Expand-Archive $gitZip (Join-Path $ToolsDir "git") -Force
if (-not (Test-Path (Join-Path $ToolsDir "git\cmd\git.exe"))) { throw "minGit 解压后未找到 git.exe。" }

# uv；多源备援
Write-Host "[工具] 下载 uv ..." -ForegroundColor Cyan
$uvZip = Join-Path $tmpDownload "uv.zip"
$uvDownloaded = $false
foreach ($uvUrl in @(
    "https://ghfast.top/https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip",
    "https://ghproxy.net/https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip",
    "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
)) {
    try { Invoke-Download $uvUrl $uvZip; $uvDownloaded = $true; break } catch { Write-Warning "uv 下载失败（$uvUrl）" }
}
if (-not $uvDownloaded) { throw "uv 下载失败（国内网络受限）。" }
Expand-Archive $uvZip (Join-Path $tmpDownload "uv") -Force
Copy-Item (Join-Path $tmpDownload "uv\uv.exe") (Join-Path $ToolsDir "uv.exe") -Force

# Python 官方安装器（3.10 / 3.12）
foreach ($py in @("3.10.11", "3.12.10")) {
    Write-Host "[工具] 下载 Python $py 安装器 ..." -ForegroundColor Cyan
    $pyInstaller = Join-Path $ToolsDir "python-$py-amd64.exe"
    $ok = $false
    foreach ($url in @(
        "https://www.python.org/ftp/python/$py/python-$py-amd64.exe",
        "https://mirrors.huaweicloud.com/python/$py/python-$py-amd64.exe"
    )) {
        try { Invoke-Download $url $pyInstaller; $ok = $true; break } catch { Write-Warning "Python $py 下载失败（$url），尝试镜像..." }
    }
    if (-not $ok) { throw "Python $py 安装器下载失败。" }
}

Remove-Item $tmpDownload -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "[工具] 内置工具收集完成：$ToolsDir" -ForegroundColor Green
