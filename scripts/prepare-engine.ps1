$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$destination = Join-Path $root "runtime\llama"
New-Item -ItemType Directory -Force -Path $destination | Out-Null
$headers = @{ "User-Agent" = "Local-AI-Studio-Agent"; "Accept" = "application/vnd.github+json" }
if ($env:GITHUB_TOKEN) { $headers["Authorization"] = "Bearer $env:GITHUB_TOKEN" }
$releases = Invoke-RestMethod -Uri "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=30" -Headers $headers -TimeoutSec 60
$release = $null; $asset = $null
foreach ($item in $releases) {
    if ($item.tag_name -notmatch '^b\d+$') { continue }
    $candidate = $item.assets | Where-Object { $_.name -eq "llama-$($item.tag_name)-bin-win-cpu-x64.zip" } | Select-Object -First 1
    if ($candidate) { $release = $item; $asset = $candidate; break }
}
if (-not $asset) { throw "llama.cpp Windows CPU x64 패키지를 찾지 못했습니다." }
$zip = Join-Path $env:TEMP "las-agent-llama-cpu.zip"
for ($attempt = 1; $attempt -le 5; $attempt++) {
    try {
        Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip -Headers $headers -TimeoutSec 180
        if ((Get-Item $zip).Length -lt 1MB) { throw "다운로드 파일 크기가 비정상입니다." }
        break
    } catch {
        if ($attempt -eq 5) { throw }
        Start-Sleep -Seconds ([Math]::Min(20, 2 * $attempt))
    }
}
$temp = Join-Path $destination "_extract"
if (Test-Path $temp) { Remove-Item -Recurse -Force $temp }
New-Item -ItemType Directory -Force -Path $temp | Out-Null
Expand-Archive -Path $zip -DestinationPath $temp -Force
$server = Get-ChildItem -Path $temp -Filter "llama-server.exe" -Recurse | Select-Object -First 1
if (-not $server) { throw "압축 파일에서 llama-server.exe를 찾지 못했습니다." }
Get-ChildItem -Path $temp -Force | Copy-Item -Destination $destination -Recurse -Force
$final = Get-ChildItem -Path $destination -Filter "llama-server.exe" -Recurse | Where-Object { $_.FullName -notlike "*_extract*" } | Select-Object -First 1
if (-not $final) { throw "llama-server.exe 설치 검증에 실패했습니다." }
Remove-Item -Recurse -Force $temp; Remove-Item -Force $zip
Write-Host "llama.cpp $($release.tag_name) installed: $($final.FullName)"
