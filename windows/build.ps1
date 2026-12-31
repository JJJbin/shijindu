$ErrorActionPreference='Stop'
$root=Resolve-Path '.local/win'
$csc="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$refs=@('/nologo','/win32icon:windows\Shijindu.ico','/platform:x64','/codepage:65001','/r:System.Windows.Forms.dll','/r:System.Drawing.dll','/r:System.Web.Extensions.dll',"/r:$root\Microsoft.Web.WebView2.Core.dll","/r:$root\Microsoft.Web.WebView2.WinForms.dll")
$log=& $csc @refs /target:winexe "/out:$root\Shijindu.exe" windows\Desk.cs
if ($LASTEXITCODE) { throw ($log -join ' | ') }
$log=& $csc @refs /target:exe /define:SMOKE "/out:$root\Exercise.exe" windows\Desk.cs windows\Smoke.cs
if ($LASTEXITCODE) { throw ($log -join ' | ') }
$test=Join-Path $env:RUNNER_TEMP 'WindowTest'
New-Item -Type Directory $test | Out-Null
$env:LOCALAPPDATA=$test
$env:USERPROFILE=$test
$env:CODEX_HOME=Join-Path $test '.codex'
$proc=Start-Process "$root\Exercise.exe" -PassThru -RedirectStandardError "$test\err.log" -RedirectStandardOutput "$test\out.log"
if (!$proc.WaitForExit(75000)) { $proc.Kill(); throw "Window timeout" }
if ($proc.ExitCode -ne 0 -or !(Select-String -Quiet -Path "$test\out.log" -Pattern 'PASS native')) {
    throw ("Window test failed " + ((Get-Content "$test\err.log" -Tail 12) -join ' | '))
}
Get-Content "$test\out.log"
Remove-Item "$root\Exercise.exe"
