[CmdletBinding()]
param(
    [switch]$Yes,
    [switch]$VerifyOnly,
    [switch]$IncludeQwen,
    [switch]$Minimal
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$LockPath = Join-Path $ProjectRoot "dependencies.lock.json"
$HfExe = Join-Path $ProjectRoot ".venv-moss\Scripts\hf.exe"
$ManifestPath = Join-Path $ProjectRoot "models\.twobyteasr-models.json"

# ModelScope（魔搭）镜像（可选）：设置 2BYTEASR_MODELSCOPE_ORG=你的组织名后，
# 直链兜底会优先从魔搭拉取（国内带宽通常优于 hf-mirror→AWS 链）。
# 模型需先用 scripts/sync_models_to_modelscope.py 上传一次。
$ModelscopeOrg = $env:2BYTEASR_MODELSCOPE_ORG

# 国内网络默认走 HuggingFace 镜像（hf-mirror.com）；
# 需要直连官方时设置环境变量 HF_ENDPOINT=https://huggingface.co 覆盖。
if (-not $env:HF_ENDPOINT) {
    $env:HF_ENDPOINT = "https://hf-mirror.com"
    Write-Host "[网络] HuggingFace 走国内镜像：$env:HF_ENDPOINT（可用 HF_ENDPOINT 环境变量覆盖）" -ForegroundColor Cyan
}
# 镜像下载大文件较慢，放宽读/连接超时（默认值会导致大文件中途 ReadTimeout）
if (-not $env:HF_HUB_DOWNLOAD_TIMEOUT) { $env:HF_HUB_DOWNLOAD_TIMEOUT = "300" }
if (-not $env:HF_HUB_ETAG_TIMEOUT) { $env:HF_HUB_ETAG_TIMEOUT = "60" }
# HF 新模型走 Xet 存储协议（cas-server.xethub.hf.co），国内无代理时
# 认证 401 且“Writing request stream”极慢；禁用后回退传统 HTTPS 下载
# （断点续传同样支持），由 hf-mirror/官方 CDN 提供。
if (-not $env:HF_HUB_DISABLE_XET) { $env:HF_HUB_DISABLE_XET = "1" }

function Resolve-ProjectPath {
    param([string]$RelativePath)
    return Join-Path $ProjectRoot ($RelativePath -replace '/', '\')
}

function Test-ModelFiles {
    param($Spec, [switch]$VerifyHashes)
    $root = Resolve-ProjectPath $Spec.path
    foreach ($relative in $Spec.required_files) {
        if (-not (Test-Path (Join-Path $root ($relative -replace '/', '\')))) {
            return $false
        }
    }
    if ($VerifyHashes -and $Spec.sha256) {
        foreach ($property in $Spec.sha256.PSObject.Properties) {
            $path = Join-Path $root ($property.Name -replace '/', '\')
            if (-not (Test-Path -LiteralPath $path)) { return $false }
            $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
            if ($actual -ne [string]$property.Value) { return $false }
        }
    }
    return $true
}

function Test-ModelRevisionMetadata {
    param($Spec)
    $root = Resolve-ProjectPath $Spec.path
    $treeMetadata = Join-Path $root ".cache\huggingface\trees\$($Spec.revision).json"
    return Test-Path -LiteralPath $treeMetadata
}

function Test-AllRequiredFilesHashed {
    param($Spec)
    if (-not $Spec.sha256) { return $false }
    $hashed = @($Spec.sha256.PSObject.Properties | ForEach-Object { $_.Name })
    foreach ($relative in $Spec.required_files) {
        if ([string]$relative -notin $hashed) { return $false }
    }
    return $true
}

function Read-Manifest {
    if (-not (Test-Path $ManifestPath)) { return @{} }
    try {
        $payload = Get-Content -Raw -Encoding UTF8 $ManifestPath | ConvertFrom-Json
        $result = @{}
        foreach ($property in $payload.models.PSObject.Properties) {
            $result[$property.Name] = [string]$property.Value
        }
        return $result
    } catch {
        return @{}
    }
}

function Write-Manifest {
    param([hashtable]$Installed)
    $models = [ordered]@{}
    foreach ($key in ($Installed.Keys | Sort-Object)) { $models[$key] = $Installed[$key] }
    $payload = [ordered]@{
        schema_version = 1
        updated_at = (Get-Date).ToString("o")
        models = $models
    }
    $directory = Split-Path -Parent $ManifestPath
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
    $tempPath = "$ManifestPath.tmp"
    $payload | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 $tempPath
    Move-Item -Force $tempPath $ManifestPath
}

function Invoke-DirectModelFallback {
    param(
        [Parameter(Mandatory = $true)]$Spec,
        [Parameter(Mandatory = $true)][string]$Destination
    )
    # hf_hub 在镜像上可能因元数据头缺失报 “Local entry not found”，但 blob
    # 实际可下载。此时绕过 hf_hub，直接按 /resolve/<revision>/<file> 下载必需文件
    # （国内镜像优先，失败自动切官方源）。
    # 大文件用多线程分片下载器（16 线程并发 + 分片级重试 + 断点复用）。
    # 源优先级：ModelScope（可选，需先同步）→ hf-mirror → 官方。
    $endpoints = @()
    if ($ModelscopeOrg) {
        # ModelScope 文件直链：https://modelscope.cn/api/v1/models/{org}/{repo}/repo?Revision=master&FilePath={file}
        $endpoints += "https://modelscope.cn/api/v1/models/$ModelscopeOrg/$($Spec.repository.Split('/')[-1])/repo"
    }
    $endpoints += @("https://hf-mirror.com", "https://huggingface.co")
    $fastDownloader = Join-Path $PSScriptRoot "download_file_fast.py"
    # hf.exe 所在 venv 自带 requests，用作下载器解释器
    $DestinationPython = Join-Path $ProjectRoot ".venv-moss\Scripts\python.exe"
    if (-not (Test-Path $DestinationPython)) { $DestinationPython = "python" }
    foreach ($relative in $Spec.required_files) {
        $out = Join-Path $Destination ($relative -replace '/', '\')
        New-Item -ItemType Directory -Path (Split-Path $out) -Force | Out-Null
        $ok = $false
        foreach ($base in $endpoints) {
            $url = if ($base -like "*modelscope.cn*") {
                "$base`?Revision=master&FilePath=$relative"
            } else {
                "$base/$($Spec.repository)/resolve/$($Spec.revision)/$relative"
            }
            try {
                Write-Host "  直链分片下载：$url" -ForegroundColor DarkGray
                & $DestinationPython -m pip show requests 2>$null | Out-Null
                if ($LASTEXITCODE -eq 0) {
                    & $DestinationPython (Join-Path $PSScriptRoot "download_file_fast.py") --url $url --out $out --threads 16
                    if ($LASTEXITCODE -eq 0) { $ok = $true; break }
                } else {
                    Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing `
                        -TimeoutSec 300 -UserAgent "Mozilla/5.0 (Windows NT 10.0; Win64; x64)" `
                        -ErrorAction Stop
                    $ok = $true
                    break
                }
            } catch {
                Write-Warning "直链下载失败（$url）：$($_.Exception.Message)"
            }
        }
        if (-not $ok) { return $false }
    }
    return $true
}


if (-not (Test-Path $LockPath)) { throw "缺少依赖版本清单：$LockPath" }
$Lock = Get-Content -Raw -Encoding UTF8 $LockPath | ConvertFrom-Json
$Installed = Read-Manifest

$modelSpecs = @()
foreach ($property in $Lock.models.PSObject.Properties) {
    $modelSpecs += [pscustomobject]@{ Name = $property.Name; Spec = $property.Value }
}

# Qwen3-ASR 复核模型（约 4.7 GB）为可选附加：默认方案为
# MOSS/说话人/FireRed 字级时间轴（约 7 GB）。交互确认、-IncludeQwen
# 参数或环境变量 2BYTEASR_INCLUDE_QWEN=1 时包含；
# 模型已存在时自动纳入校验，不再提问。
if (-not $IncludeQwen -and $env:2BYTEASR_INCLUDE_QWEN) { $IncludeQwen = $true }
$qwenSpec = $Lock.models.qwen_asr
if (-not $IncludeQwen -and $qwenSpec -and (Test-ModelFiles $qwenSpec)) {
    $IncludeQwen = $true
    Write-Host "[跳过] 检测到 Qwen3-ASR 模型已存在，纳入校验。" -ForegroundColor Green
}
if (-not $IncludeQwen -and -not $Yes -and -not $VerifyOnly) {
    $answer = Read-Host "附加下载 Qwen3-ASR 复核模型（约 4.7 GB，提升准确度）？[y/N]"
    if ($answer -match "^[yY]") { $IncludeQwen = $true }
}
if (-not $IncludeQwen) {
    $modelSpecs = @($modelSpecs | Where-Object { $_.Name -ne "qwen_asr" })
}

# 极简模式（-Minimal / 2BYTEASR_MINIMAL_MODELS=1）：只下基础链路
# MOSS 转写/说话人 + VAD + 声纹（约 2 GB），FireRed 字级时间轴后续用
# download_models.bat 补下；运行任务时缺少 FireRed 会得到明确提示。
if (-not $Minimal -and $env:2BYTEASR_MINIMAL_MODELS) { $Minimal = $true }
if ($Minimal) {
    $minimalNames = @("moss", "firered_vad", "speaker_embedding")
    $modelSpecs = @($modelSpecs | Where-Object { $_.Name -in $minimalNames })
    Write-Host "[极简] 只下载基础链路（MOSS + VAD + 声纹，约 2 GB）；FireRed 可稍后用 download_models.bat 补下。" -ForegroundColor Yellow
}

if ($VerifyOnly) {
    $failed = @()
    foreach ($entry in $modelSpecs) {
        $filesOk = Test-ModelFiles $entry.Spec -VerifyHashes
        $revisionOk = $Installed[$entry.Name] -eq [string]$entry.Spec.revision `
            -or (Test-ModelRevisionMetadata $entry.Spec) `
            -or (Test-AllRequiredFilesHashed $entry.Spec)
        $status = if ($filesOk -and $revisionOk) { "OK" } elseif ($filesOk) { "文件与哈希正确，版本未登记" } else { "缺文件或哈希不匹配" }
        Write-Host "[$status] $($entry.Spec.repository)"
        if (-not $filesOk) { $failed += $entry.Name }
    }
    if ($failed.Count -gt 0) { exit 1 }
    exit 0
}

if (-not (Test-Path $HfExe)) {
    throw "缺少模型下载工具。请先运行 setup_environment.bat。"
}

$driveName = ([System.IO.Path]::GetPathRoot($ProjectRoot)).TrimEnd('\').TrimEnd(':')
$drive = Get-PSDrive -Name $driveName
$freeGb = [math]::Round($drive.Free / 1GB, 1)
$missingModels = @($modelSpecs | Where-Object { -not (Test-ModelFiles $_.Spec) })
Write-Host "2ByteASR 模型下载" -ForegroundColor Cyan
if ($missingModels.Count -eq 0) {
    Write-Host "- 模型已全部就绪，无需下载。" -ForegroundColor Green
    Write-Host "- 如需强制重新下载某个模型，请删除对应 models\<模型名> 目录后重跑本脚本。" -ForegroundColor DarkGray
    exit 0
} else {
    Write-Host "- 需下载 $($missingModels.Count) 个模型：$($missingModels.Name -join '、')"
    Write-Host "- 建议至少保留 15 GB 可用空间。"
    Write-Host "- 若反复下载失败，请删除对应 models\<模型名> 目录后重试（残留损坏文件会导致重复下载）。" -ForegroundColor Yellow
}
Write-Host "- 当前项目盘剩余约 $freeGb GB。"
Write-Host "- 下载可中断；重新运行会复用 Hugging Face 已完成的文件。"
$hasMissingFiles = @($modelSpecs | Where-Object { -not (Test-ModelFiles $_.Spec) }).Count -gt 0
if ($hasMissingFiles -and $drive.Free -lt 15GB) {
    throw "磁盘空间不足 15 GB，请清理空间后重试。"
}

if (-not $Yes) {
    $answer = Read-Host "开始下载？[Y/n]（回车默认继续）"
    if ($answer -match "^(n|N|no|NO)$") {
        Write-Host "已取消，未下载模型。"
        exit 0
    }
}

foreach ($entry in $modelSpecs) {
    $name = $entry.Name
    $spec = $entry.Spec
    $filesAndHashesOk = Test-ModelFiles $spec -VerifyHashes
    $revisionOk = $Installed[$name] -eq [string]$spec.revision `
        -or (Test-ModelRevisionMetadata $spec) `
        -or (Test-AllRequiredFilesHashed $spec)
    if ($filesAndHashesOk -and $revisionOk) {
        if ($Installed[$name] -ne [string]$spec.revision) {
            $Installed[$name] = [string]$spec.revision
            Write-Manifest $Installed
        }
        Write-Host "[跳过] $($spec.repository) 已是固定版本。"
        continue
    }
    $destination = Resolve-ProjectPath $spec.path
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
    # 上次中断会留下与镜像元数据不一致的 hf 缓存（“Local entry not found”），
    # 先清掉 .cache（保留已下载的模型文件），再做全新下载
    $hfCache = Join-Path $destination ".cache"
    if (Test-Path $hfCache) {
        Write-Host "[下载] 清理中断残留的 HuggingFace 元数据缓存 ..." -ForegroundColor DarkYellow
        Remove-Item $hfCache -Recurse -Force -ErrorAction SilentlyContinue
    }
    Write-Host "[下载] $($spec.repository) @ $($spec.revision)"
    # 国内镜像下载大文件较慢：放宽读超时、降低并发，失败自动重试（可续传）
    $downloaded = $false
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        & $HfExe download ([string]$spec.repository) --revision ([string]$spec.revision) --local-dir $destination --max-workers 2
        if ($LASTEXITCODE -eq 0) { $downloaded = $true; break }
        Write-Warning "模型下载中断（第 $attempt 次），10 秒后重试续传..."
        if ($attempt -eq 3 -and $env:HF_ENDPOINT -eq "https://hf-mirror.com") {
            Write-Warning "国内镜像连续失败，自动尝试官方 HuggingFace 源（如无代理可能更慢；开代理时更快）..."
            $env:HF_ENDPOINT = "https://huggingface.co"
        }
        Start-Sleep -Seconds 10
    }
    if (-not $downloaded) {
        # hf 客户端在镜像上可能报 “Local entry not found” 但文件实际可下载：
        # 改用直链逐个拉取必需文件（镜像→官方）
        Write-Host "[下载] hf 客户端失败，改用直链下载必需文件（镜像优先）..." -ForegroundColor Yellow
        $downloaded = Invoke-DirectModelFallback $spec $destination
    }
    if (-not $downloaded) {
        throw "模型下载失败：$($spec.repository)。请检查网络后重试，或设置 HF_ENDPOINT 环境变量切换下载源（如 HF_ENDPOINT=https://huggingface.co）。"
    }
    if (-not (Test-ModelFiles $spec -VerifyHashes)) {
        throw "模型下载结束但关键文件缺失或 SHA-256 不匹配：$($spec.repository)`n请删除 models\$($spec.path.Split('/')[-1]) 目录后重跑（残留损坏文件会导致反复下载）。"
    }
    if ($name -eq "speaker_embedding") {
        $customPath = Join-Path $destination "custom.py"
        if (-not (Test-Path $customPath)) { New-Item -ItemType File -Path $customPath | Out-Null }
    }
    $Installed[$name] = [string]$spec.revision
    Write-Manifest $Installed
}

Write-Host ""
Write-Host "[完成] 必需模型已准备好，可以运行 2ByteASR.bat。" -ForegroundColor Green
