$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$py=(Resolve-Path '..\.venv-qwen-audit\Scripts\python.exe').Path
New-Item -ItemType Directory -Force '.local' | Out-Null
if(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue){throw '本地 8765 端口已在使用'}
if(!(Test-Path 'dist/build/h5/index.html')){npm.cmd run build:h5;if($LASTEXITCODE){throw '请先安装依赖并完成 H5 编译'}}
& $py -B -m backend.lab
