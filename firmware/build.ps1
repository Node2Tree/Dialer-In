param(
    [ValidateSet('build','flash','monitor')][string]$Action='build',
    [string]$Port='COM3'
)
$ErrorActionPreference='Stop'
if(Test-Path "$PSScriptRoot\environment.ps1"){
    . "$PSScriptRoot\environment.ps1"
}
if(-not $env:IDF_PATH){throw '请使用 ESP-IDF 终端'}
python "$env:IDF_PATH\tools\idf.py" -C $PSScriptRoot -p $Port -b 115200 $Action
exit $LASTEXITCODE
