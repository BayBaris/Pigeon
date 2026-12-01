# Testleri ve (araç kuruluysa) yorum kapısını çalıştırır; ilk hatada 1 ile çıkar.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'

if (-not (Test-Path $python)) {
    Write-Host 'HATA  .venv yok. Kurulum: py -3 -m venv .venv; .venv\Scripts\pip install -r requirements-dev.txt'
    exit 1
}

Push-Location $root
try {
    & $python -m pytest -q
    if ($LASTEXITCODE -ne 0) { exit 1 }

    $tool = Join-Path $HOME '.claude\tools\comment-check\bin\Debug\net10.0\comment-check.dll'
    if (Test-Path $tool) {
        $out = dotnet $tool check
        if ($LASTEXITCODE -ne 0) {
            $out | ForEach-Object { Write-Host $_ }
            exit 1
        }
        $new = dotnet $tool new --count
        Write-Host "OK  yorum kuralları temiz (yeni yorum satırı bulgusu: $new)"
    } else {
        Write-Host 'ATLANDI  comment-check kurulu değil, yorum kapısı çalışmadı'
    }
} finally {
    Pop-Location
}
