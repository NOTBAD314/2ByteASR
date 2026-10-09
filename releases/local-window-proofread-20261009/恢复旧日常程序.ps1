param([switch]$Restore)
$ErrorActionPreference='Stop'
$repoRoot=[IO.Path]::GetFullPath((Split-Path (Split-Path $PSScriptRoot -Parent) -Parent))
$daily=[IO.Path]::GetFullPath((Join-Path $repoRoot 'dist/2ByteASR'))
$backup=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'previous-daily/2ByteASR'))
$withdrawn=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'replaced-new-daily/2ByteASR'))
foreach ($target in @($daily,$backup,$withdrawn)) {
 if (-not $target.StartsWith($repoRoot+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'Path outside the repository' }
}
Write-Output "Current: $daily"
Write-Output "Backup: $backup"
if (-not $Restore) { Write-Output 'Read-only. Add -Restore after saving and closing the application.'; return }
$running=Get-CimInstance Win32_Process -Filter "Name='2ByteASR.exe'" | Where-Object { $_.ExecutablePath -and [IO.Path]::GetFullPath($_.ExecutablePath) -eq (Join-Path $daily '2ByteASR.exe') }
if ($running) { throw 'Save and close the daily application before restoring.' }
if (-not (Test-Path -LiteralPath $backup) -or -not (Test-Path -LiteralPath $daily)) { throw 'Complete backup and current directory required.' }
if (Test-Path -LiteralPath $withdrawn) { throw 'A prior restore already exists; no directory will be overwritten.' }
New-Item -ItemType Directory -Path (Split-Path $withdrawn -Parent) | Out-Null
Move-Item -LiteralPath $daily -Destination $withdrawn
try { Move-Item -LiteralPath $backup -Destination $daily }
catch { Move-Item -LiteralPath $withdrawn -Destination $daily; throw }
Write-Output 'Old daily program restored. User projects and settings were not moved.'
