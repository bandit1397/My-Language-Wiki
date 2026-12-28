# Windows offline package builder. Output: dist\MyLanguageWiki\ and dist\*.zip
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw 'Create .venv first (see README.md).' }
# Other software on PATH (e.g. Anaconda) can leak incompatible DLLs into the package.
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$version = & $py -c 'import mlw; print(mlw.__version__)'

$pyiArgs = @('-m', 'PyInstaller', '--noconfirm', '--log-level', 'WARN', '--windowed', '--onedir', '--icon', "$root\scripts\app.ico",
    '--add-data', "$root\mlw\data\icons;mlw/data/icons",
    '--name', 'MyLanguageWiki', '--paths', $root, '--specpath', 'build',
    '--add-data', "$root\mlw\data\*.json;mlw/data", '--add-data', "$root\mlw\data\*.txt;mlw/data", '--add-data', "$root\mlw\data\*.md;mlw/data",
    '--collect-all', 'en_core_web_sm', '--collect-all', 'zh_core_web_sm',
    '--collect-all', 'sudachipy', '--collect-all', 'sudachidict_small', '--collect-data', 'pypinyin',
    '--collect-submodules', 'spacy.lang.en', '--collect-submodules', 'spacy.lang.zh', '--collect-submodules', 'spacy.pipeline',
    '--collect-data', 'rapidocr', '--hidden-import', 'olefile', '--add-data', "$root\dictdata\ocr\korean_PP-OCRv5_rec_mobile.onnx;ocr",
    '--hidden-import', 'tokenizers', '--add-data', "$root\dictdata\embedding;embedding",
    '--add-data', "$root\dictdata\voice;voice", '--add-data', "$root\dictdata\whisper;whisper",
    '--collect-binaries', 'ctranslate2', '--hidden-import', 'ctranslate2', '--hidden-import', 'sqlcipher3._sqlite3', '--exclude-module', 'onnx', '--exclude-module', 'torch', '--exclude-module', 'transformers',
    '--copy-metadata', 'spacy', '--copy-metadata', 'spacy-legacy', '--copy-metadata', 'thinc', '--copy-metadata', 'srsly',
    '--exclude-module', 'jieba', '--exclude-module', 'IPython', '--exclude-module', 'pytest',
    '--exclude-module', 'PySide6.QtNetwork', '--exclude-module', 'PySide6.QtQml',
    '--exclude-module', 'PySide6.QtQuick', '--exclude-module', 'tkinter',
    'scripts\launcher.py')
if (-not (Test-Path "$root\dictdata\ocr\korean_PP-OCRv5_rec_mobile.onnx")) { throw 'OCR model missing. Run: python -m dictbuild.fetch' }
if (-not (Test-Path "$root\dictdata\embedding\model.onnx") -or -not (Test-Path "$root\dictdata\embedding\tokenizer.json")) { throw 'Embedding model missing. Run: python -m dictbuild.fetch' }
foreach ($f in 'voice\model.onnx', 'voice\english.json', 'whisper\model.bin') { if (-not (Test-Path "$root\dictdata\$f")) { throw "$f missing. Run: python -m dictbuild.fetch" } }
& $py @pyiArgs
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

& $py scripts\check_bundle.py
if ($LASTEXITCODE -ne 0) { throw 'Unexpected DLL in the package.' }

$out = Join-Path $root 'dist\MyLanguageWiki'
# Video support of OpenCV is not used.
Remove-Item (Join-Path $out '_internal\cv2\opencv_videoio_ffmpeg*.dll')
Get-ChildItem (Join-Path $out '_internal') -Recurse -Include 'libportaudio*-asio.dll', 'libportaudio32bit.dll', 'libportaudioarm64.dll', 'libportaudio.dylib', 'cudnn64_9.dll' | Remove-Item
Copy-Item (Join-Path $PSScriptRoot 'selftest.bat') $out
Copy-Item (Join-Path $PSScriptRoot '*.txt') $out
Copy-Item (Join-Path $root 'LICENSES.md') $out
& $py scripts\collect_licenses.py (Join-Path $out 'licenses')
if ($LASTEXITCODE -ne 0) { throw 'License texts failed.' }
& $py scripts\make_manual.py "$root\build\manual.html"
if ($LASTEXITCODE -ne 0) { throw 'Manual failed.' }
# The name is Korean. Keep this script ASCII because Windows PowerShell 5.1 misreads UTF-8 without BOM.
Copy-Item "$root\build\manual.html" (Join-Path $out (-join [char[]](0xC0AC,0xC6A9,0xC124,0xBA85,0xC11C) + '.html'))
$dict = Join-Path $root 'dictdata\mlw_dictionary.db'
if (-not (Test-Path $dict)) { throw 'Dictionary missing. Run: python -m dictbuild.build' }
New-Item -ItemType Directory -Force (Join-Path $out 'dictionary') | Out-Null
Copy-Item $dict (Join-Path $out 'dictionary')

$report = Join-Path $root 'build\selftest.txt'
if (Test-Path $report) { Remove-Item $report }
$p = Start-Process (Join-Path $out 'MyLanguageWiki.exe') -ArgumentList '--self-test', "`"$report`"" -Wait -PassThru
Get-Content $report -Encoding UTF8
if ($p.ExitCode -ne 0) { throw 'Self-test of the packaged program failed.' }

# Start the program the way a user does and make sure the main window (not an error box) opens.
$env:MLW_DATA_DIR = Join-Path $root 'build\startup-data'
if (Test-Path $env:MLW_DATA_DIR) { Remove-Item $env:MLW_DATA_DIR -Recurse -Force }
$p = Start-Process (Join-Path $out 'MyLanguageWiki.exe') -PassThru
for ($i = 0; $i -lt 80 -and -not $p.MainWindowTitle -and -not $p.HasExited; $i++) { Start-Sleep -Milliseconds 250; $p.Refresh() }
$title = $p.MainWindowTitle
if (-not $p.HasExited) { [void]$p.CloseMainWindow(); if (-not $p.WaitForExit(8000)) { Stop-Process -Id $p.Id -Force } }
if ($title -ne 'My Language Wiki' -or $p.ExitCode -ne 0) { throw "Startup check failed. Window: '$title'" }
"startup check: main window opened and closed normally"

$zip = Join-Path $root "dist\MyLanguageWiki-$version-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($out, $zip, 'Optimal', $true, [Text.Encoding]::UTF8)
Get-FileHash $zip -Algorithm SHA256 | Format-List Hash
'{0:N0} MB folder, {1:N0} MB zip' -f ((Get-ChildItem $out -Recurse | Measure-Object Length -Sum).Sum / 1MB), ((Get-Item $zip).Length / 1MB)
