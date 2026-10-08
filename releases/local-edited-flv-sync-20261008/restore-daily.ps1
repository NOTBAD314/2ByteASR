param([switch]$Restore)
$ErrorActionPreference = 'Stop'
$deliveryRoot = (Resolve-Path -LiteralPath $PSScriptRoot).Path
$workspaceRoot = Split-Path (Split-Path $deliveryRoot -Parent) -Parent
$dailyPath = Join-Path $workspaceRoot 'dist\2ByteASR'
$backupPath = Join-Path $deliveryRoot 'previous-daily\2ByteASR'
$retainedPath = Join-Path $deliveryRoot 'withdrawn-current\2ByteASR'
$record = Get-Content -LiteralPath (Join-Path $deliveryRoot 'deployment.json') -Raw | ConvertFrom-Json
Write-Output "日常程序：$dailyPath"
Write-Output "前版备份：$backupPath"
Write-Output '本脚本默认只读；-Restore 才恢复程序，不搬迁模型权重，不改用户工程/配置。'
if (-not $Restore) { return }
if (Get-Process -Name '2ByteASR' -ErrorAction SilentlyContinue) { throw '请先保存工程并正常退出，脚本不会结束进程。' }
foreach ($target in @($dailyPath, $backupPath, $retainedPath)) {
    $absolute = [IO.Path]::GetFullPath($target)
    if (-not $absolute.StartsWith($workspaceRoot + '\', [StringComparison]::OrdinalIgnoreCase)) { throw '目标越界。' }
}
if (Test-Path -LiteralPath $retainedPath) { throw '已有保留目录，未覆盖。' }
if ((Get-FileHash -LiteralPath (Join-Path $backupPath '2ByteASR.exe')).Hash -ne $record.previous_exe_sha256) { throw '备份身份不同。' }
if ((Get-FileHash -LiteralPath (Join-Path $dailyPath '2ByteASR.exe')).Hash -ne $record.new_exe_sha256) { throw '当前程序身份不同。' }
New-Item -ItemType Directory -Path (Split-Path $retainedPath -Parent) -Force | Out-Null
Move-Item -LiteralPath $dailyPath -Destination $retainedPath
try { Move-Item -LiteralPath $backupPath -Destination $dailyPath }
catch { Move-Item -LiteralPath $retainedPath -Destination $dailyPath; throw }
Write-Output '程序恢复完成；当前更新保留于 withdrawn-current，不搬迁模型权重。'
