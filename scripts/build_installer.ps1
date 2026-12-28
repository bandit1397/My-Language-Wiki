# Makes dist\MyLanguageWiki-<version>-setup.exe from dist\MyLanguageWiki. Run build.ps1 first.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$py = Join-Path $root '.venv\Scripts\python.exe'
$source = Join-Path $root 'dist\MyLanguageWiki'
$version = & $py -c 'import mlw; print(mlw.__version__)'
if (-not (Test-Path "$source\MyLanguageWiki.exe")) { throw 'Run scripts\build.ps1 first.' }
if (Test-Path "$source\MyLanguageWikiData") { throw 'dist\MyLanguageWiki holds user data. It must not go into the installer.' }

# NSIS (zlib license) is only needed on the development computer. It is unpacked, not installed.
$nsis = Join-Path $root 'build\nsis'
$make = Join-Path $nsis 'nsis-3.13\makensis.exe'
if (-not (Test-Path $make)) {
    New-Item -ItemType Directory -Force $nsis | Out-Null
    $zip = Join-Path $nsis 'nsis.zip'
    curl.exe -sfL -o $zip 'https://downloads.sourceforge.net/project/nsis/NSIS%203/3.13/nsis-3.13.zip'
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne 'BA63DFFC4410EE89193E1CB5A41989991BD77C61068DA17E3156D136B7B0B3D8') { throw 'NSIS download does not match the pinned hash.' }
    Expand-Archive $zip $nsis -Force
}
$out = Join-Path $root "dist\MyLanguageWiki-$version-setup.exe"
& $make /V2 /WX "/DVERSION=$version" "/DSOURCE=$source" "/DOUT=$out" scripts\installer.nsi
if ($LASTEXITCODE -ne 0) { throw 'makensis failed.' }
Get-FileHash $out -Algorithm SHA256 | Format-List Hash
'{0:N0} bytes' -f (Get-Item $out).Length
