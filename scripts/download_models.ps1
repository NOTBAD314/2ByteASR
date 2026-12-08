[CmdletBinding()]
param(
    [switch]$Yes,
    [switch]$VerifyOnly,
    [switch]$IncludeQwen,
    [switch]$Minimal,
    [switch]$RepairRuntime,
    # Windows PowerShell 5.1 的 powershell.exe -File 无法可靠绑定数组参数。
    # GUI 因此使用逗号分隔的一项传入，脚本内部再拆分和逐项校验。
    [string]$Only = "",
    [ValidateSet("AUTO", "MODELSCOPE", "HF_MIRROR", "HF_OFFICIAL", "Auto", "ModelScope", "HfMirror", "HuggingFace")]
    [string]$Source = "AUTO"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$LockPath = Join-Path $ProjectRoot "dependencies.lock.json"

# New-Item -Path 拒绝磁盘根目录（E:\ 报“路径的形式不合法”，2026-10-15 用户反馈：
# 存储管理把模型位置选成整个磁盘后无法下载）。.NET 的 CreateDirectory 接受磁盘根、
# 空格、中文与 [ ]，目录已存在时什么也不做。
function New-ModelDirectory {
    param([Parameter(Mandatory = $true)][string]$Path)
    [void][System.IO.Directory]::CreateDirectory($Path)
}

if ($env:2BYTEASR_MODEL_ROOT) {
    $ModelsRoot = $env:2BYTEASR_MODEL_ROOT
} else {
    $ModelsRoot = Join-Path $ProjectRoot "models"
}
if (-not [System.IO.Path]::IsPathRooted($ModelsRoot)) {
    # .NET 按进程当前目录解析相对路径，与 PowerShell 的当前位置不一定相同。
    $ModelsRoot = Join-Path $ProjectRoot $ModelsRoot
}
$ManifestPath = Join-Path $ModelsRoot ".twobyteasr-models.json"
if ($env:TWOBYTEASR_TEST_ROOT) {
    $isolatedPrefix=[IO.Path]::GetFullPath($env:TWOBYTEASR_TEST_ROOT).TrimEnd('\')+'\'
    if (-not [IO.Path]::GetFullPath($ModelsRoot).StartsWith($isolatedPrefix,[StringComparison]::OrdinalIgnoreCase)) { throw '隔离模型目录越界，未开始下载。' }
    Write-Host ('[2BYTEASR_ISOLATION] '+(@{pid=$PID;models=$ModelsRoot;root=$env:TWOBYTEASR_TEST_ROOT} | ConvertTo-Json -Compress))
}
try {
    New-ModelDirectory $ModelsRoot
} catch {
    # 模型工坊按这一行说明是存储位置的问题，而不是“运行环境准备失败”。
    Write-Host ('[2BYTEASR_MODEL_ROOT_ERROR] ' + (@{path = $ModelsRoot; detail = $_.Exception.Message} | ConvertTo-Json -Compress))
    throw "无法使用模型存储位置：$ModelsRoot（$($_.Exception.Message)）。请在模型工坊 → 存储管理里换一个可写的文件夹后重试；已下载的模型不受影响。"
}

# ModelScope（魔搭）镜像（可选）：设置 2BYTEASR_MODELSCOPE_ORG=你的组织名后，
# 直链兜底会优先从魔搭拉取（国内带宽通常优于 hf-mirror→AWS 链）。
# 模型需先用 scripts/sync_models_to_modelscope.py 上传一次。
$ModelscopeOrg = $env:2BYTEASR_MODELSCOPE_ORG

# Canonical modes: AUTO / MODELSCOPE / HF_MIRROR / HF_OFFICIAL.
# Legacy CLI aliases remain accepted and are normalized here.
$Source = switch -Regex ($Source) {
    '^(?i)auto$' { "AUTO" }
    '^(?i)modelscope$' { "MODELSCOPE" }
    '^(?i)hfmirror|hf[_-]?mirror$' { "HF_MIRROR" }
    '^(?i)huggingface|hf[_-]?official$' { "HF_OFFICIAL" }
    default { $Source.ToUpperInvariant() }
}
if ($Source -eq "HF_MIRROR") {
    $env:HF_ENDPOINT = "https://hf-mirror.com"
} elseif ($Source -eq "HF_OFFICIAL") {
    $env:HF_ENDPOINT = "https://huggingface.co"
} elseif ($Source -eq "AUTO") {
    $env:HF_ENDPOINT = "https://huggingface.co"
}
Write-Host "[网络] 下载源：$Source" -ForegroundColor Cyan
# 下载源也管运行环境（uv、Python、PyTorch、PyPI 包）：ModelScope / HF 镜像 = 国内镜像在前；
# HF 官方 = 官方在前；自动 = 下载前先测各来源速度再排顺序（2026-10-28）。慢或停住时都会换来源，校验不变。
$env:2BYTEASR_RUNTIME_SOURCE = if ($Source -in @("MODELSCOPE", "HF_MIRROR")) { "mirror" } elseif ($Source -eq "HF_OFFICIAL") { "official" } else { "auto" }
Write-Host '[2BYTEASR_PHASE] {"phase":"preparing"}'
# 镜像下载大文件较慢，放宽读/连接超时（默认值会导致大文件中途 ReadTimeout）
if (-not $env:HF_HUB_DOWNLOAD_TIMEOUT) { $env:HF_HUB_DOWNLOAD_TIMEOUT = "300" }
if (-not $env:HF_HUB_ETAG_TIMEOUT) { $env:HF_HUB_ETAG_TIMEOUT = "60" }
# HF 新模型走 Xet 存储协议（cas-server.xethub.hf.co），国内无代理时
# 认证 401 且“Writing request stream”极慢；禁用后回退传统 HTTPS 下载
# （断点续传同样支持），由 hf-mirror/官方 CDN 提供。
if (-not $env:HF_HUB_DISABLE_XET) { $env:HF_HUB_DISABLE_XET = "1" }

function Resolve-ProjectPath {
    param([string]$RelativePath)
    $normalized = $RelativePath -replace '/', '\'
    if ($normalized -like 'models\*') {
        $leaf = Split-Path -Leaf $normalized
        return Join-Path $ModelsRoot $leaf
    }
    return Join-Path $ProjectRoot $normalized
}

function Test-ModelFiles {
    param($Spec, [switch]$VerifyHashes)
    $root = Resolve-ProjectPath $Spec.path
    if (Test-Path -LiteralPath (Join-Path $root '.2byteasr-install-pending.json')) { return $false }
    foreach ($relative in $Spec.required_files) {
        $requiredPath = Join-Path $root ($relative -replace '/', '\')
        if (-not (Test-Path -LiteralPath $requiredPath -PathType Leaf)) {
            return $false
        }
        if ((Get-Item -LiteralPath $requiredPath).Length -le 0) {
            return $false
        }
    }
    if ($VerifyHashes -and $Spec.sha256) {
        Write-Host ('[2BYTEASR_PHASE] '+(@{phase='files_verifying';model=$Spec.repository;job_id=$env:TWOBYTEASR_DEPLOY_JOB_ID;pid=$PID} | ConvertTo-Json -Compress))
        foreach ($property in $Spec.sha256.PSObject.Properties) {
            $path = Join-Path $root ($property.Name -replace '/', '\')
            if (-not (Test-Path -LiteralPath $path)) { return $false }
            $stream=[IO.File]::OpenRead($path)
            $hasher=[Security.Cryptography.SHA256]::Create()
            try { $actual=[BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-','') }
            finally { $stream.Dispose(); $hasher.Dispose() }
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
    # -LiteralPath：文件夹名里的 [ ] 不能当通配符。
    if (-not (Test-Path -LiteralPath $ManifestPath)) { return @{} }
    try {
        $payload = Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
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
    New-ModelDirectory (Split-Path -Parent $ManifestPath)
    $tempPath = "$ManifestPath.tmp"
    $payload | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $tempPath -Encoding UTF8
    Move-Item -LiteralPath $tempPath -Destination $ManifestPath -Force
}

function Get-ModelScopeEndpoint {
    param([Parameter(Mandatory = $true)]$Spec)
    $repository = ""
    if ($ModelscopeOrg) {
        $repository = "$ModelscopeOrg/$($Spec.repository.Split('/')[-1])"
    } elseif ($Spec.modelscope_repository) {
        $repository = [string]$Spec.modelscope_repository
    }
    if (-not $repository) { return $null }
    $revision = if ($Spec.modelscope_revision) { [string]$Spec.modelscope_revision } else { "master" }
    return [pscustomobject]@{
        Base = "https://modelscope.cn/api/v1/models/$repository/repo"
        Revision = $revision
        Repository = $repository
    }
}

function Get-ResolvedArtifactSources {
    param(
        [Parameter(Mandatory = $true)][string]$ModelKey,
        [Parameter(Mandatory = $true)][string]$Relative,
        [Parameter(Mandatory = $true)][string]$Mode
    )
    $resolverPython = $env:TWOBYTEASR_MAIN_PYTHON
    if (-not $resolverPython -or -not (Test-Path -LiteralPath $resolverPython)) { throw '专用 Python 尚未准备，不能解析下载源。' }
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        Push-Location $ProjectRoot
        $json = & $resolverPython -I -X utf8 (Join-Path $PSScriptRoot 'resolve_download_sources.py') `
            --model $ModelKey --file $Relative --mode $Mode --lock $LockPath 2>$null
        $code = $LASTEXITCODE
    } finally {
        Pop-Location -ErrorAction SilentlyContinue
        $ErrorActionPreference = $previous
    }
    if ($code -eq 2) {
        return @()
    }
    if ($code -ne 0 -or -not $json) {
        throw "无法解析下载源（$ModelKey / $Relative / $Mode）"
    }
    return @(ConvertFrom-Json -InputObject ([string]$json))
}

function Get-ModelDownloadFiles {
    param([Parameter(Mandatory = $true)]$Spec)
    $files = @($Spec.required_files | ForEach-Object { [string]$_ })
    if ($Spec.sha256) {
        $files += @($Spec.sha256.PSObject.Properties | ForEach-Object { [string]$_.Name })
    }
    return @($files | Select-Object -Unique)
}

function Invoke-DirectModelFallback {
    param(
        [Parameter(Mandatory = $true)][string]$ModelKey,
        [Parameter(Mandatory = $true)]$Spec,
        [Parameter(Mandatory = $true)][string]$Destination,
        [Parameter(Mandatory = $true)][string]$Mode
    )
    $repositoryPython = $env:TWOBYTEASR_MAIN_PYTHON
    if (-not $repositoryPython -or -not (Test-Path -LiteralPath $repositoryPython)) {
        throw "缺少主工作台 Python，无法启动官方仓库下载 Adapter。"
    }
    Push-Location $ProjectRoot
    try {
        Write-Host '[2BYTEASR_PHASE] {"phase":"weights_downloading"}'
        & $repositoryPython -I -X utf8 -B (Join-Path $PSScriptRoot 'run_deployment_step.py') `
            --phase weights_downloading --component $ModelKey --timeout 3600 run_repository_download.py `
            --model $ModelKey --mode $Mode --lock $LockPath --destination $Destination `
            --staging-root (Join-Path $ModelsRoot '.downloads') | ForEach-Object { Write-Host $_ }
        return $LASTEXITCODE -eq 0
    } finally {
        Pop-Location -ErrorAction SilentlyContinue
    }
}


if (-not (Test-Path $LockPath)) { throw "缺少依赖版本清单：$LockPath" }
$Lock = Get-Content -Raw -Encoding UTF8 $LockPath | ConvertFrom-Json
$Installed = Read-Manifest

$modelSpecs = @()
foreach ($property in $Lock.models.PSObject.Properties) {
    $modelSpecs += [pscustomobject]@{ Name = $property.Name; Spec = $property.Value }
}

# GUI 模型工坊可以只安装用户点击的模型。MOSS 是主流程骨架，运行时还依赖
# FireRedVAD 与说话人嵌入，因此选择 moss 时自动补齐这两个轻量依赖。
$haasNames = @('haas_ja_q8_0', 'haas_ja_q4_k', 'haas_ja_f16')
$allowedOnlyNames = $haasNames + @(
    "moss", "firered_vad", "firered_aed", "qwen_asr", "speaker_embedding",
    "qwen_aligner", "whisper_turbo", "sensevoice", "paraformer", "funasr_nano",
    "firered_llm", "glm_asr_nano", "canary_qwen", "omni_asr_llm_7b", "mfa_aligner", "qwen_ultra_aligner", "qwen_ultra_head",
    "cohere_transcribe", "cohere_transcribe_nano"
)
$onlyNames = @(
    $Only -split ',' |
        ForEach-Object { ([string]$_).Trim() } |
        Where-Object { $_ }
)
$onlyNames = @($onlyNames | ForEach-Object { if ($_ -eq 'qwen_aligner') { 'qwen_ultra_aligner' } else { $_ } })
$unsupportedOnlyNames = @($onlyNames | Where-Object { $_ -notin $allowedOnlyNames })
if ($unsupportedOnlyNames.Count -gt 0) {
    throw "不支持的模型标识：$($unsupportedOnlyNames -join '、')"
}
if ("moss" -in $onlyNames) {
    $onlyNames += @("firered_vad", "speaker_embedding")
}
if ('qwen_ultra_head' -in $onlyNames) { $onlyNames += 'qwen_ultra_aligner' }
if ('canary_qwen' -in $onlyNames) { $onlyNames += 'canary_qwen_tokenizer' }
# 2026-10-19: MFA（实验）一次装好中文与日语两套模型。
if ('mfa_aligner' -in $onlyNames) { $onlyNames += 'mfa_aligner_ja' }
$onlyNames = @($onlyNames | Select-Object -Unique)
if ("qwen_asr" -in $onlyNames) { $IncludeQwen = $true }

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
    $answer = Read-Host "下载本地 Qwen3-ASR（约 4.7 GB；精度更高并增加独立词汇证据；不下载则使用更快的 API，需自行配置 Key）？[y/N]"
    if ($answer -match "^[yY]") { $IncludeQwen = $true }
}
if (-not $IncludeQwen) {
    $modelSpecs = @($modelSpecs | Where-Object { $_.Name -ne "qwen_asr" })
}

# 模型工坊中的扩展模型只在用户点击下载（-Only）时处理；传统安装流程
# 仍保持 MOSS + FireRed + 声纹，以及用户可选的 Qwen3-ASR，不扩大默认体积。
if ($onlyNames.Count -eq 0) {
    $defaultNames = @("moss", "firered_vad", "firered_aed", "qwen_asr", "speaker_embedding")
    $modelSpecs = @($modelSpecs | Where-Object { $_.Name -in $defaultNames })
}

# 极简模式（-Minimal / 2BYTEASR_MINIMAL_MODELS=1）：只下基础链路
# MOSS 转写/说话人 + VAD + 声纹（约 2 GB），FireRed 字级时间轴后续用
# download_models.bat 补下；运行任务时缺少 FireRed 会得到明确提示。
if (-not $Minimal -and $env:2BYTEASR_MINIMAL_MODELS) { $Minimal = $true }
if ($Minimal -and $onlyNames.Count -eq 0) {
    $minimalNames = @("moss", "firered_vad", "speaker_embedding")
    $modelSpecs = @($modelSpecs | Where-Object { $_.Name -in $minimalNames })
    Write-Host "[极简] 只下载基础链路（MOSS + VAD + 声纹，约 2 GB）；FireRed 可稍后用 download_models.bat 补下。" -ForegroundColor Yellow
}

if ($onlyNames.Count -gt 0) {
    $modelSpecs = @($modelSpecs | Where-Object { $_.Name -in $onlyNames })
    Write-Host "[模型工坊] 只处理：$($modelSpecs.Name -join '、')" -ForegroundColor Cyan
}

# MOSS 是默认主力模型，而且它的官方 ModelScope 仓库已经声明并验证。
# 优先下载它，让用户尽快拿到核心能力；后续辅助模型失败不会挡住 MOSS。
$modelSpecs = @($modelSpecs | Sort-Object { if ($_.Name -eq "moss") { 0 } else { 1 } })

if (-not $VerifyOnly) {
    $selectedHaas = @($modelSpecs | Where-Object { $_.Name -in $haasNames })
    foreach ($entry in $selectedHaas) {
        $program = $env:TWOBYTEASR_HAAS_PROGRAM
        $arguments = @('--prepare-haas', '--model', $entry.Name, '--source', $Source)
        if (-not $program) { $program = Join-Path $ProjectRoot '2ByteASR.exe' }
        if (-not (Test-Path -LiteralPath $program -PathType Leaf)) {
            throw '无法启动 Haas 准备程序。请从模型工坊启动，或修复应用安装。'
        }
        if ($env:TWOBYTEASR_HAAS_ENTRY_SCRIPT) {
            $arguments = @('-B', $env:TWOBYTEASR_HAAS_ENTRY_SCRIPT) + $arguments
        }
        if ($env:TWOBYTEASR_HAAS_DEVICE) { $arguments += @('--device', $env:TWOBYTEASR_HAAS_DEVICE) }
        & $program @arguments | ForEach-Object { Write-Host $_ }
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    if ($selectedHaas.Count -gt 0) {
        $modelSpecs = @($modelSpecs | Where-Object { $_.Name -notin $haasNames })
        if ($modelSpecs.Count -eq 0) { exit 0 }
    }
}

# 模型权重与 Python 引擎都按需安装。首次 Setup 只创建工作台；用户点击
# 某个模型后，下载窗口在同一次流程中补齐该模型需要的 Torch/FunASR/
# MOSS 环境。已经安装好的依赖会被 uv 快速复用。
if (-not $VerifyOnly) {
    $backendSetup = Join-Path $PSScriptRoot "setup_model_backend.ps1"
    $backendKeys = @($modelSpecs | Where-Object { -not $_.Spec.resource_only } | ForEach-Object { [string]$_.Name } | Select-Object -Unique)
    # 2026-10-19: MFA 用自己的 conda 运行环境，不加入主运行环境的模型集合（集合一变，托管安装
    # 就重建整个主环境）。模型下载与就绪检查仍要主运行环境：用已登记的；一个都没有时才让
    # 托管安装建一个。
    $mfaSelected = "mfa_aligner" -in $backendKeys
    if ($mfaSelected) {
        $backendKeys = @($backendKeys | Where-Object { $_ -ne "mfa_aligner" })
        # An inherited interpreter override is never a production selection.
        Remove-Item Env:TWOBYTEASR_MAIN_PYTHON -ErrorAction SilentlyContinue
        if (-not $env:TWOBYTEASR_MAIN_PYTHON) {
            $runtimeRoot = $env:2BYTEASR_RUNTIME_ROOT
            if (-not $runtimeRoot) {
                $dataBase = if ($env:2BYTEASR_USER_DATA_ROOT) { $env:2BYTEASR_USER_DATA_ROOT } else { $env:LOCALAPPDATA }
                $runtimeRoot = Join-Path $dataBase '2ByteASR\runtimes'
            }
            try {
                $registered = [string](Get-Content -LiteralPath (Join-Path $runtimeRoot 'registry.json') -Raw -Encoding UTF8 | ConvertFrom-Json).runtimes.main.python_executable
                $boundary=[IO.Path]::GetFullPath($runtimeRoot).TrimEnd('\')+'\'
                if ($registered -and [IO.Path]::GetFullPath($registered).StartsWith($boundary,[StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $registered)) {
                    $env:TWOBYTEASR_MAIN_PYTHON = $registered
                }
            } catch { }
        }
        if (-not $env:TWOBYTEASR_MAIN_PYTHON -and $backendKeys.Count -eq 0) { $backendKeys = @("mfa_aligner") }
    }
    if ($backendKeys.Count -gt 0) {
        $hasRuntimeInstall = @($backendKeys | Where-Object {
            $_ -notin @("firered_llm", "glm_asr_nano", "canary_qwen", "omni_asr_llm_7b", "cohere_transcribe", "cohere_transcribe_nano")
        }).Count -gt 0
        if ($hasRuntimeInstall) {
            Write-Host '[2BYTEASR_PHASE] {"phase":"runtime_installing"}'
        }
        Write-Host "[运行库] 正在准备所选模型环境：$($backendKeys -join '、')" -ForegroundColor Cyan
        $repairRoles = ''
        if ($RepairRuntime) {
            $roles=@('main')
            if ($backendKeys -contains 'moss') { $roles+= 'moss' }
            if ($backendKeys -contains 'firered_llm') { $roles+= 'firered_llm' }
            $repairRoles=$roles -join ','
        }
        & $backendSetup -ModelKey $backendKeys -RepairRoles $repairRoles
        if ($LASTEXITCODE -ne 0) {
            throw "所选模型运行库安装失败（退出码 $LASTEXITCODE）。已下载内容会保留，修复网络后可直接重试。"
        }
        if ($hasRuntimeInstall) {
            Write-Host '[2BYTEASR_PHASE] {"phase":"runtime_ready"}'
        }
    }
    if ($mfaSelected) {
        $mfaPython = $env:TWOBYTEASR_MAIN_PYTHON
        if (-not $mfaPython) { throw "没有找到主运行环境，无法准备 MFA。请先在模型工坊安装任一本地模型后重试。" }
        Write-Host "[运行库] 正在准备 MFA（实验）运行环境" -ForegroundColor Cyan
        & $mfaPython -I (Join-Path $PSScriptRoot 'install_mfa_runtime.py')
        if ($LASTEXITCODE -ne 0) {
            throw "MFA 运行环境安装失败（退出码 $LASTEXITCODE）。已下载内容会保留，修复网络后可直接重试。"
        }
    }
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

# 剩余空间：Get-PSDrive 只认盘符，模型位置在网络共享（\\server\share\...）时会直接报错退出，
# 所以盘符走 DriveInfo，UNC 走 FileSystemObject；都读不到就跳过空间检查而不是中止下载。
function Get-FreeSpaceBytes {
    param([Parameter(Mandatory = $true)][string]$Path)
    try {
        $root = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($Path))
        if ($root -match '^[A-Za-z]:\\?$') {
            return [double]([System.IO.DriveInfo]::new($root).AvailableFreeSpace)
        }
        return [double]((New-Object -ComObject Scripting.FileSystemObject).GetDrive($root.TrimEnd('\')).FreeSpace)
    } catch {
        return $null
    }
}
$freeBytes = Get-FreeSpaceBytes $ModelsRoot
$freeGb = if ($null -ne $freeBytes) { [math]::Round($freeBytes / 1GB, 1) } else { $null }
$missingModels = @($modelSpecs | Where-Object { -not (Test-ModelFiles $_.Spec -VerifyHashes) })
function Confirm-PreparedModels {
    foreach ($entry in $modelSpecs) {
        if ($entry.Spec.resource_only) { continue }
        & $env:TWOBYTEASR_MAIN_PYTHON -I -X utf8 -B (Join-Path $PSScriptRoot 'run_deployment_step.py') `
            --phase model_loading --component $entry.Name --timeout 1200 validate_prepared_model.py --root $ProjectRoot --model $entry.Name
        if ($LASTEXITCODE -ne 0) {
            throw "模型文件已校验，但实际加载或样本任务失败：$($entry.Name)。请查看 model_loading 阶段日志；文件与运行库可复用。"
        }
    }
}
Write-Host "2ByteASR 模型下载" -ForegroundColor Cyan
if ($missingModels.Count -eq 0) {
    Write-Host "- 模型已全部就绪，无需下载。" -ForegroundColor Green
    Write-Host "- 已核对必需文件与已发布校验值，复用有效文件。" -ForegroundColor DarkGray
    Confirm-PreparedModels
    exit 0
} else {
    Write-Host "- 需下载 $($missingModels.Count) 个模型：$($missingModels.Name -join '、')"
    $expectedBytes = [double](@($missingModels | ForEach-Object {
        if ($_.Spec.download_bytes) { [double]$_.Spec.download_bytes } else { 0 }
    }) | Measure-Object -Sum).Sum
    $requiredFreeBytes = if ($expectedBytes -gt 0) {
        [math]::Max(2GB, [math]::Ceiling($expectedBytes * 1.05))
    } else {
        15GB
    }
    $requiredFreeGb = [math]::Round($requiredFreeBytes / 1GB, 1)
    Write-Host "- 预计下载约 $([math]::Round($expectedBytes / 1GB, 2)) GiB；建议至少保留 $requiredFreeGb GiB 可用空间。"
    Write-Host "- 缺失或损坏文件会重新获取；有效缓存会保留。" -ForegroundColor Yellow
}
if ($null -ne $freeGb) {
    Write-Host "- 当前模型位置剩余约 $freeGb GB。"
} else {
    Write-Host "- 无法读取模型位置的剩余空间（$ModelsRoot），跳过空间检查。" -ForegroundColor Yellow
}
Write-Host "- 下载可中断；重新运行会复用 Hugging Face 已完成的文件。"
$hasMissingFiles = $missingModels.Count -gt 0
if ($hasMissingFiles -and $null -ne $freeBytes -and $freeBytes -lt $requiredFreeBytes) {
    throw "磁盘空间不足 $requiredFreeGb GiB，请清理空间后重试。"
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
    New-ModelDirectory $destination
    # 保留 Hugging Face 的 .cache：其中包含未完成的大文件分块；用户点击重试时
    # hf 客户端可以从断点继续。若客户端重试仍失败，下方直链下载器会绕过该缓存。
    Write-Host "[下载] $($spec.repository) @ $($spec.revision)"
    $downloaded = $false
    if ($Source -eq "MODELSCOPE") {
        Write-Host "[指定源] 只使用 ModelScope，失败不会改走 Hugging Face。" -ForegroundColor Cyan
        $downloaded = Invoke-DirectModelFallback $name $spec $destination $Source
        if ($downloaded -and -not (Test-ModelFiles $spec -VerifyHashes)) {
            Write-Warning "ModelScope 文件不完整或哈希不匹配。"
            $downloaded = $false
        }
        if (-not $downloaded) {
            throw "ModelScope 下载失败或该模型没有可用的 ModelScope 仓库。请更换下载源后重试；已完成分片会保留。"
        }
    } elseif ($Source -in @("AUTO", "HF_MIRROR", "HF_OFFICIAL")) {
        if ($Source -eq "AUTO") {
            Write-Host "[自动] 按顺序尝试已核对版本的下载来源（模型在 ModelScope 上时先用它）；每个文件重试有上限。" -ForegroundColor Cyan
        } else {
            Write-Host "[指定源] 只使用 $Source，失败不会静默改走其他源。" -ForegroundColor Cyan
        }
        $downloaded = Invoke-DirectModelFallback $name $spec $destination $Source
        if ($downloaded -and -not (Test-ModelFiles $spec -VerifyHashes)) {
            Write-Warning "下载的文件不完整或哈希不匹配。"
            $downloaded = $false
        }
    }
    if ($Source -eq "MODELSCOPE" -and -not $downloaded) {
        throw "ModelScope 下载失败或该模型没有可用的 ModelScope 仓库。请更换下载源后重试。"
    }
    if ($name -eq "moss" -and $Source -eq "AUTO" -and -not $downloaded) {
        Write-Host "[MOSS] 顺序回退仍未完成。已完成分片会保留，不会改删。" -ForegroundColor Yellow
        throw @"
MOSS 大模型在当前网络下无法从已声明来源持续传输。
不需要重新安装：已完成分片会保留，恢复网络后在本窗口点击“继续重试”，或更换下载源。
"@
    }
    if (-not $downloaded) {
        throw "模型下载失败。请检查网络后重试，或更换下载源。已完成分片会保留。"
    }
    if (-not (Test-ModelFiles $spec -VerifyHashes)) {
        throw "模型下载结束但关键文件缺失或 SHA-256 不匹配：$($spec.repository)`n请点击校验并修复；有效文件保留，损坏文件会安全重下。"
    }
    if ($name -eq "speaker_embedding") {
        $customPath = Join-Path $destination "custom.py"
        if (-not (Test-Path -LiteralPath $customPath)) { [System.IO.File]::WriteAllBytes($customPath, [byte[]]@()) }
    }
    $Installed[$name] = [string]$spec.revision
    Write-Manifest $Installed
}

Write-Host ""
Confirm-PreparedModels
Write-Host "[完成] 模型文件、运行库与适用的本地加载验证已完成。" -ForegroundColor Green
