$ErrorActionPreference = 'Stop'
$envPath = Join-Path $PSScriptRoot '.env'
$examplePath = Join-Path $PSScriptRoot '.env.example'

if (-not (Test-Path -LiteralPath $envPath)) {
    Copy-Item -LiteralPath $examplePath -Destination $envPath
    Write-Host 'Created local .env from .env.example.' -ForegroundColor Cyan
}

Write-Host ''
Write-Host 'Paste a NEW Gemini API key from Google AI Studio. Input is hidden.' -ForegroundColor Yellow
$secureKey = Read-Host 'Gemini API key' -AsSecureString
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
try {
    $apiKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
}
if ([string]::IsNullOrWhiteSpace($apiKey)) {
    Write-Error 'No key entered. .env was not changed.'
    exit 1
}

$lines = @(Get-Content -LiteralPath $envPath)
$found = $false
for ($i = 0; $i -lt $lines.Count; $i++) {
    if ($lines[$i] -match '^\s*GEMINI_API_KEY=') {
        $lines[$i] = 'GEMINI_API_KEY=' + $apiKey
        $found = $true
        break
    }
}
if (-not $found) { $lines += ('GEMINI_API_KEY=' + $apiKey) }
# Migrate only the old project default. Preserve any intentional custom model setting.
$modelFound = $false
for ($i = 0; $i -lt $lines.Count; $i++) {
    if ($lines[$i] -match '^\s*GEMINI_MODEL=') {
        $modelFound = $true
        if ($lines[$i] -match '^\s*GEMINI_MODEL=gemini-2\.5-flash\s*$') {
            $lines[$i] = 'GEMINI_MODEL=gemini-3.8-flash'
            Write-Host 'Updated the old default model to gemini-3.8-flash.' -ForegroundColor Cyan
        }
        break
    }
}
if (-not $modelFound) { $lines += 'GEMINI_MODEL=gemini-3.8-flash' }
$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[System.IO.File]::WriteAllLines($envPath, [string[]]$lines, $utf8NoBom)
$apiKey = $null
$secureKey.Dispose()
Write-Host 'Gemini key saved in .env. It is excluded by .gitignore and is not included in the downloadable ZIP.' -ForegroundColor Green
Write-Host 'Restart Deal-It to apply the key.'
