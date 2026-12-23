$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if(!(Test-Path '.local/pid')){throw '没有本工程保存的后台服务进程记录'}
$launcher=[int](Get-Content '.local/pid')
$listener=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if(!$listener){Write-Output '本机联调服务已停止';return}
$proc=Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
if(($proc.ParentProcessId -ne $launcher -and $proc.ProcessId -ne $launcher) -or $proc.CommandLine -notmatch '\s-m backend\.lab$'){throw '8765 监听进程不是该工程启动的联调服务'}
Stop-Process -Id $proc.ProcessId
Write-Output '本机联调服务已停止'
