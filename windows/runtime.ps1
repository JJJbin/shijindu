$ErrorActionPreference = 'Stop'
function Fetch-Zip($url, $hash, $dest) {
    $archive = Join-Path $env:RUNNER_TEMP "$dest.zip"
    curl.exe --retry 3 -fsSL $url -o $archive
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash $archive).Hash -ne $hash) { throw "Dependency check failed for $dest" }
    Expand-Archive -Path $archive -DestinationPath ".local/$dest"
}
Fetch-Zip 'https://www.python.org/ftp/python/3.14.7/python-3.14.7-embed-amd64.zip' 'd297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15' 'embed'
Fetch-Zip 'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.2903.40/microsoft.web.webview2.1.0.2903.40.nupkg' 'ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74' 'webview'
$app = '.local/win'
New-Item -Type Directory $app | Out-Null
Move-Item .local/embed "$app/runtime"
Set-Content "$app/runtime/python314._pth" -Value @('python314.zip','.','code') -Encoding ascii
Copy-Item .local/webview/lib/net462/Microsoft.Web.WebView2.Core.dll $app
Copy-Item .local/webview/lib/net462/Microsoft.Web.WebView2.WinForms.dll $app
Copy-Item .local/webview/runtimes/win-x64/native/WebView2Loader.dll $app
Copy-Item .local/webview/LICENSE.txt "$app/WebView2-LICENSE.txt"
python -X utf8 -B portable/package.py 2> "$env:RUNNER_TEMP/package.log"
if ($LASTEXITCODE) { Get-Content "$env:RUNNER_TEMP/package.log" | ForEach-Object { Write-Host "::error::$($_.ToString())" }; throw "Packaging failed" }
