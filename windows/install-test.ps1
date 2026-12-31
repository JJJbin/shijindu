if ($env:GITHUB_ACTIONS -ne 'true') { throw 'Use only a disposable GitHub-hosted VM' }
$ErrorActionPreference='Stop'
$compiler=Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Inno Setup 6\ISCC.exe'
if (!(Test-Path $compiler)) {
    choco install innosetup --no-progress -y
    if ($LASTEXITCODE) {throw 'Inno Setup unavailable'}
}
$log=& $compiler /Q windows\setup.iss 2>&1
if ($LASTEXITCODE) {throw ($log -join ' | ')}
$file='Shijindu-3.0.0-beta.1-windows-x64.exe'
$exe=Resolve-Path "dist/$file"
$app=Join-Path $env:LOCALAPPDATA 'Programs\Shijindu'
if(Test-Path $app) {throw 'Expected an empty machine'}
function Install-Sample {
    $p=Start-Process $exe -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait -PassThru
    if ($p.ExitCode -or !(Test-Path "$app\Shijindu.exe")) {throw "Installation failed $($p.ExitCode)"}
}
Install-Sample
Get-ChildItem '.local/win' -Recurse -File | ForEach-Object {
    $dest=Join-Path $app ([IO.Path]::GetRelativePath((Resolve-Path '.local/win').Path,$_.FullName))
    if ((Get-FileHash $dest).Hash -ne (Get-FileHash $_.FullName).Hash) {throw "Installed file mismatch"}
}
$log=python -X utf8 -B -u portable/verify.py "$app" 2>&1
if ($LASTEXITCODE) {throw ($log -join ' | ')}
$log
$log=python -X utf8 -B -u windows/codex-check.py "$app" 2>&1
if ($LASTEXITCODE) {throw ($log -join " | ")}
$log
$desk=Start-Process "$app\Shijindu.exe" -PassThru
Start-Sleep 8
$desk.Refresh()
if ($desk.HasExited -or !$desk.Responding -or !$desk.MainWindowHandle) { throw 'Installed window unavailable' }
if (!$desk.CloseMainWindow() -or !$desk.WaitForExit(12000)) { throw 'Installed app failed to close' }
$marker=Join-Path $env:LOCALAPPDATA 'Shijindu\retention-test.txt'
New-Item -Type File -Force -Path $marker | Out-Null
Install-Sample
if (!(Test-Path $marker)) {throw "Data missing after reinstall"}
$un=Start-Process "$app\unins000.exe" -ArgumentList '/VERYSILENT','/NORESTART' -Wait -PassThru
if ($un.ExitCode -or (Test-Path "$app\Shijindu.exe") -or !(Test-Path $marker)) {throw 'Uninstall or retention check failed'}
$hash=(Get-FileHash $exe).Hash.ToLowerInvariant()
Set-Content "$exe.sha256" "$hash  $file" -Encoding ascii
Write-Host "PASS install, reinstall, uninstall, retention, sha256 $hash"
