[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet(
        "moss", "firered_vad", "firered_aed", "qwen_asr", "speaker_embedding",
        "qwen_aligner", "whisper_turbo", "sensevoice", "paraformer", "funasr_nano",
        "firered_llm", "glm_asr_nano", "canary_qwen", "omni_asr_llm_7b"
    )]
    [string[]]$ModelKey
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BaseSetup = Join-Path $PSScriptRoot "setup_environment.ps1"
$LockPath = Join-Path $ProjectRoot "dependencies.lock.json"
$WheelsDir = Join-Path $ProjectRoot "wheels"

$requested = @($ModelKey | ForEach-Object { [string]$_ } | Select-Object -Unique)
$advancedIsolated = @(
    $requested | Where-Object {
        $_ -in @("firered_llm", "glm_asr_nano", "canary_qwen", "omni_asr_llm_7b")
    }
)
$verifiedIsolated = @($advancedIsolated | Where-Object { $_ -eq "firered_llm" })
$unverifiedIsolated = @($advancedIsolated | Where-Object { $_ -ne "firered_llm" })
if ($verifiedIsolated.Count -gt 0) {
    & (Join-Path $PSScriptRoot "setup_firered_llm_backend.ps1")
    if ($LASTEXITCODE -ne 0) {
        throw "FireRedASR2-LLM 独立 Runtime 安装失败。"
    }
}
if ($unverifiedIsolated.Count -gt 0) {
    Write-Host "[Backend] Advanced model weights are managed separately from their isolated runtimes: $($unverifiedIsolated -join ', ')" -ForegroundColor Yellow
    Write-Host "[Backend] The main UI environment will not be modified. Runtime selection remains disabled until its adapter passes verification." -ForegroundColor DarkGray
}
$standardRequested = @($requested | Where-Object { $_ -notin $advancedIsolated })
if ($standardRequested.Count -eq 0) {
    Write-Host "[Backend ready] Weight download may continue without changing .venv-main." -ForegroundColor Green
    exit 0
}
$requested = $standardRequested

# Reuse all path, Python installer and pinned-torch helpers from the base setup.
# It is idempotent and normally finishes in seconds once the workbench exists.
. $BaseSetup
# Phase A：Main/MOSS 依赖契约的唯一真相（deployment lock，== 精确版本）。
. (Join-Path $PSScriptRoot "environment-lock.ps1")

$MainPython = Join-Path $ProjectRoot ".venv-main\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $MainPython)) {
    throw "The base workbench environment is missing. Run 2ByteASR Configure first."
}
Write-Host "[Backend] Reusing the shared main environment: $MainPython" -ForegroundColor DarkGray

$findLinks = @()
if (Test-Path -LiteralPath $WheelsDir) {
    # Do not add --no-index here: optional engines such as FunASR may have a
    # package that is intentionally not bundled in the small Setup.
    $findLinks = @("--find-links", $WheelsDir)
}

function Install-MainPackages {
    param([Parameter(Mandatory = $true)][string[]]$Packages)
    if ($Packages.Count -eq 0) { return }
    Write-Host "[Backend] Installing selected model dependencies: $($Packages -join ', ')" -ForegroundColor Cyan
    Invoke-External $Uv (@("pip", "install", "--python", $MainPython) + $Packages + $findLinks)
}

function Ensure-MainTorch {
    $gpuPresent = (Get-Command nvidia-smi -ErrorAction SilentlyContinue) -and -not $env:2BYTEASR_CPU_ONLY
    if ($gpuPresent) {
        Install-CompatibleCudaTorch $MainPython "selected local models"
        return
    }
    $torchSpec = "torch==$CudaTorchVersion+cpu"
    $audioSpec = "torchaudio==$CudaAudioVersion+cpu"
    $previousEap = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & $MainPython -c "import torch, torchaudio, sys; sys.exit(0 if torch.__version__ == '$CudaTorchVersion+cpu' and torchaudio.__version__ == '$CudaAudioVersion+cpu' else 1)" 2>$null
        $torchReady = $LASTEXITCODE -eq 0
    } finally {
        $ErrorActionPreference = $previousEap
    }
    if ($torchReady) {
        Write-Host "[Backend] CPU PyTorch is ready: $CudaTorchVersion+cpu" -ForegroundColor DarkGray
        return
    }
    if (-not (Test-Path -LiteralPath $WheelsDir)) {
        throw "Bundled CPU PyTorch wheels are missing. Reinstall the full Setup or retry online."
    }
    Write-Host "[Backend] Installing CPU PyTorch for a CPU-capable local model..." -ForegroundColor Cyan
    Remove-IncompleteTorchInstallation $MainPython
    $cpuTorchArgs = @("pip", "install", "--python", $MainPython, "--upgrade", $torchSpec, $audioSpec, "--no-index", "--find-links", $WheelsDir, "--reinstall-package", "torch", "--reinstall-package", "torchaudio")
    Invoke-External $Uv $cpuTorchArgs
    $previousEap = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & $MainPython -c "import torch, torchaudio, sys; sys.exit(0 if torch.__version__ == '$CudaTorchVersion+cpu' and torchaudio.__version__ == '$CudaAudioVersion+cpu' else 1)" 2>$null
        $torchReady = $LASTEXITCODE -eq 0
    } finally {
        $ErrorActionPreference = $previousEap
    }
    if (-not $torchReady) {
        throw "CPU PyTorch and TorchAudio did not install as a matching pair. Close 2ByteASR and retry model repair."
    }
}

$needsMainTorch = @($requested | Where-Object {
    $_ -in @(
        "moss", "firered_vad", "firered_aed", "qwen_asr", "speaker_embedding",
        "qwen_aligner", "whisper_turbo", "sensevoice", "paraformer", "funasr_nano"
    )
}).Count -gt 0
if ($needsMainTorch) { Ensure-MainTorch }

$mainPackages = @()
# Main 环境契约包（Phase A）：FireRedASR2S 的 eager import 链
# （fireredasr2s → fireredasr2 → fireredasr_llm → transformers）让"只使用
# FireRedVAD"也必须安装 transformers；版本从 lock 精确读取，不得让 pip
# 从 wheels/ 多版本中自行选择。
$mainContract = @(Get-EnvironmentPackages -Role main)
if (@($requested | Where-Object { $_ -in @("moss", "speaker_embedding") }).Count -gt 0) {
    $mainPackages += @("speechbrain==1.0.3", "kaldiio==2.18.1", "kaldi-native-fbank==1.22.3")
}
if (@($requested | Where-Object { $_ -in @("firered_vad", "firered_aed") }).Count -gt 0) {
    # FireRedVAD/AED 的 transformers/huggingface_hub 需求来自 lock 契约
    $mainPackages += @("kaldiio==2.18.1", "kaldi-native-fbank==1.22.3", "soundfile==0.14.0", "sentencepiece==0.2.2") + $mainContract
}
if (@($requested | Where-Object { $_ -in @("qwen_asr", "qwen_aligner") }).Count -gt 0) {
    $mainPackages += @("qwen-asr==0.0.6")
}
if ("whisper_turbo" -in $requested) {
    $mainPackages += @("soundfile==0.14.0") + $mainContract
}
if (@($requested | Where-Object { $_ -in @("sensevoice", "paraformer", "funasr_nano") }).Count -gt 0) {
    # FunASR's loose dependency currently selects Transformers 5.x, while
    # qwen-asr 0.0.6 requires exactly 4.57.6. Keep both engines usable when a
    # user installs them into the same shared main environment.
    $mainPackages += @("funasr==1.4.1") + $mainContract
}
Install-MainPackages @($mainPackages | Select-Object -Unique)

if (@($requested | Where-Object { $_ -in @("firered_vad", "firered_aed") }).Count -gt 0) {
    Ensure-PinnedSource $Lock.sources.firered "FireRedASR2S" "fireredasr2s\__init__.py"
    & (Join-Path $PSScriptRoot "harden_firered_source.ps1")
}

if ("moss" -in $requested) {
    Ensure-PinnedSource $Lock.sources.moss "MOSS-Transcribe-Diarize" "pyproject.toml"
    $MossSource = Resolve-ProjectPath $Lock.sources.moss.path
    Write-Host "[Backend] Creating MOSS Python $($Lock.python.moss) on demand..." -ForegroundColor Cyan
    $MossPythonExe = Ensure-SystemPython ([string]$Lock.python.moss) "MOSS"
    New-StdlibVenv $MossPythonExe $MossEnv
    $MossPython = Join-Path $MossEnv "Scripts\python.exe"
    Invoke-External $Uv (@("pip", "install", "--python", $MossPython, "pip==26.1.2") + $OfflineArgs)
    Invoke-External $Uv (@("pip", "install", "--python", $MossPython, "setuptools==$SetuptoolsVersion", "wheel==$WheelVersion") + $OfflineArgs)
    # Phase A（错误 B 修复）：先按 lock 契约精确安装 MOSS 依赖组合
    # （transformers==5.14.1 + huggingface_hub==1.24.0 + tokenizers +
    # safetensors），再 editable 安装——pyproject 的宽范围约束
    # （transformers>=5,<6 / torch>=2.8）此时已被满足，pip 不会从
    # wheels/ 多版本或索引中漂移。不再安装 main 的 hub==0.36.2 pin
    # （该 pin 会把 MOSS 降级成 import transformers 即失败的组合）。
    $mossContract = @(Get-EnvironmentPackages -Role moss)
    $mossTorch = Get-EnvironmentDependency -Role moss -Name torch
    Invoke-External $Uv (@("pip", "install", "--python", $MossPython) + $mossContract + $findLinks)
    # MOSS requires CUDA torch when GPU is present. Never silently install +cpu for moss.
    $gpuForMoss = (Get-Command nvidia-smi -ErrorAction SilentlyContinue) -and -not $env:2BYTEASR_CPU_ONLY
    if ($gpuForMoss) {
        # Use the same CUDA torch selection as base setup (cu128 for Blackwell/RTX50 if available).
        $tag = if ($CudaTorchModernTag -and (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
            $cap = & nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>$null | Select-Object -First 1
            $maj = 0; [void][int]::TryParse(([string]$cap -split '\.')[0] -replace '[^0-9]','',[ref]$maj)
            if ($maj -ge 12) { $CudaTorchModernTag } else { $CudaTorchTag }
        } else { $CudaTorchTag }
        $torchSpec = "torch==$mossTorch+$tag"
        $audioSpec = "torchaudio==$CudaAudioVersion+$tag"
        Write-Host "[Backend] MOSS installing CUDA torch $torchSpec (tag=$tag)" -ForegroundColor Cyan
        Invoke-External $Uv (@("pip", "install", "--python", $MossPython, $torchSpec, $audioSpec) + $findLinks)
    } else {
        Write-Host "[Backend] MOSS falling back to CPU torch (no nvidia-smi or 2BYTEASR_CPU_ONLY)" -ForegroundColor Yellow
        Invoke-External $Uv (@("pip", "install", "--python", $MossPython, "torch==$mossTorch+cpu") + $findLinks)
    }
    Invoke-External $Uv (@("pip", "install", "--python", $MossPython, "-e", "$MossSource[torch-runtime]") + $findLinks)
    if ($gpuForMoss) {
        # Double-check after editable
        & $MossPython -c "import torch; print('[MOSS torch]', torch.__version__, 'cuda=', getattr(torch.version,'cuda',None))"
    }
}

# Optional installs may recreate the project cache after the base setup cleaned
# it. It contains duplicate packages, so remove only this known cache path.
if ($UsingProjectUvCache -and (Test-Path -LiteralPath $ProjectUvCache)) {
    $resolvedRoot = [IO.Path]::GetFullPath($ProjectRoot).TrimEnd('\')
    $resolvedCache = [IO.Path]::GetFullPath($ProjectUvCache).TrimEnd('\')
    if ($resolvedCache.Equals($resolvedRoot + "\.uv-cache", [StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $resolvedCache -Recurse -Force
        Write-Host "[Cleanup] Removed the selected model dependency cache." -ForegroundColor Green
    }
}

Write-Host "[Backend ready] The selected model runtime is installed." -ForegroundColor Green
