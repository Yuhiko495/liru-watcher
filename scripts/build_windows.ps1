# 构建单文件 Windows 发布物（在项目根目录运行）
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

python -m PyInstaller --noconfirm --clean .\packaging\LiRuWatcher.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 构建失败' }

$dist = Join-Path $root 'dist'
$exe = Join-Path $dist 'LiRuWatcher.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw "没有找到构建产物 $exe" }
$version = (Select-String -Path .\liru_app\__init__.py -Pattern 'VERSION = "([^"]+)"').Matches[0].Groups[1].Value
$release = Join-Path $root 'release'
New-Item -ItemType Directory -Force -Path $release | Out-Null
$target = Join-Path $release "LiRuWatcher-v$version-win64.exe"
Copy-Item -LiteralPath $exe -Destination $target -Force
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $target).Hash.ToLower()
"$hash *LiRuWatcher-v$version-win64.exe" | Set-Content -Encoding ascii (Join-Path $release "LiRuWatcher-v$version-win64.exe.sha256")
Write-Host "已生成 $target ($([math]::Round((Get-Item $target).Length / 1MB, 1)) MB)"
Write-Host "SHA256 $hash"
