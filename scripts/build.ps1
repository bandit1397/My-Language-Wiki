# Windows offline package builder. Output: dist\MyLanguageWiki\ and dist\*.zip
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw 'Create .venv first (see README.md).' }
# Other software on PATH (e.g. Anaconda) can leak incompatible DLLs into the package.
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$version = & $py -c 'import mlw; print(mlw.__version__)'

$pyiArgs = @('-m', 'PyInstaller', '--noconfirm', '--log-level', 'WARN', '--windowed', '--onedir',
    '--name', 'MyLanguageWiki', '--paths', $root, '--specpath', 'build',
    '--add-data', "$root\mlw\data\sample_dictionary.json;mlw/data",
    '--exclude-module', 'PySide6.QtNetwork', '--exclude-module', 'PySide6.QtQml',
    '--exclude-module', 'PySide6.QtQuick', '--exclude-module', 'tkinter',
    'scripts\launcher.py')
& $py @pyiArgs
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

& $py scripts\check_bundle.py
if ($LASTEXITCODE -ne 0) { throw 'Unexpected DLL in the package.' }

$out = Join-Path $root 'dist\MyLanguageWiki'
Copy-Item (Join-Path $PSScriptRoot 'selftest.bat') $out
Copy-Item (Join-Path $PSScriptRoot '*.txt') $out
Copy-Item (Join-Path $root 'LICENSES.md') $out

$report = Join-Path $root 'build\selftest.txt'
if (Test-Path $report) { Remove-Item $report }
$p = Start-Process (Join-Path $out 'MyLanguageWiki.exe') -ArgumentList '--self-test', "`"$report`"" -Wait -PassThru
Get-Content $report -Encoding UTF8
if ($p.ExitCode -ne 0) { throw 'Self-test of the packaged program failed.' }

$zip = Join-Path $root "dist\MyLanguageWiki-$version-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($out, $zip, 'Optimal', $true, [Text.Encoding]::UTF8)
Get-FileHash $zip -Algorithm SHA256 | Format-List Hash
'{0:N0} MB folder, {1:N0} MB zip' -f ((Get-ChildItem $out -Recurse | Measure-Object Length -Sum).Sum / 1MB), ((Get-Item $zip).Length / 1MB)
