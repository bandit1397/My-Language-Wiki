# Copies one installed Ollama model to a folder (e.g. a USB drive) for a PC without internet.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\export_model.ps1 -Model qwen3:4b -To E:\ollama-models
param([Parameter(Mandatory)][string]$Model, [Parameter(Mandatory)][string]$To, [string]$From)
$ErrorActionPreference = 'Stop'
if (-not $From) { $From = $env:OLLAMA_MODELS }
if (-not $From) { $From = [Environment]::GetEnvironmentVariable('OLLAMA_MODELS', 'User') }
if (-not $From) { $From = Join-Path $env:USERPROFILE '.ollama\models' }
$name, $tag = $Model -split ':', 2
if (-not $tag) { $tag = 'latest' }
$relative = "manifests\registry.ollama.ai\library\$name\$tag"
$manifest = Join-Path $From $relative
if (-not (Test-Path -LiteralPath $manifest)) { throw "Model not found: $manifest" }
$data = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
$blobs = @($data.config.digest) + @($data.layers | ForEach-Object { $_.digest }) | Select-Object -Unique
New-Item -ItemType Directory -Force (Join-Path $To 'blobs'), (Split-Path (Join-Path $To $relative)) | Out-Null
foreach ($digest in $blobs) {
    $file = $digest -replace ':', '-'
    $target = Join-Path $To "blobs\$file"
    Copy-Item -LiteralPath (Join-Path $From "blobs\$file") -Destination $target
    $hash = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
    if ("sha256:$hash" -ne $digest) { throw "Copy is damaged: $file" }
}
Copy-Item -LiteralPath $manifest -Destination (Join-Path $To $relative)
"OK: $Model, $($blobs.Count) files verified, saved to $To"
