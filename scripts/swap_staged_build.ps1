# 换入暂存构建（2026-09-03 识别管线轮）
# 用法：先完全退出正在运行的 2ByteASR（托盘/任务管理器确认无 2ByteASR.exe），
# 然后在仓库根执行：powershell -ExecutionPolicy Bypass -File scripts\swap_staged_build.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Staging = Join-Path $Root "dist-staging\2ByteASR"
$Target = Join-Path $Root "dist\2ByteASR"

if (Get-Process 2ByteASR -ErrorAction SilentlyContinue) {
    throw "2ByteASR 仍在运行，请先完全退出（含托盘）再换包。"
}
if (-not (Test-Path -LiteralPath $Staging)) {
    throw "暂存构建不存在：$Staging"
}
if (Test-Path -LiteralPath $Target) {
    Remove-Item -LiteralPath $Target -Recurse -Force
}
Move-Item -LiteralPath $Staging -Destination $Target
Remove-Item -LiteralPath (Join-Path $Root "dist-staging") -Force -ErrorAction SilentlyContinue
Write-Host "已换入新构建：$Target（含云端预检/Grok 登陆校对/仲裁提速/探测防挂死）"
