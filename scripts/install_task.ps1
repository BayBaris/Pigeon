# Pigeon'u oturum açılışında tepside başlatan Görev Zamanlayıcı görevini kurar; görev varsa günceller.
# Kullanım: powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 [-StartNow] [-DryRun]
param(
    [string]$TaskName = 'Pigeon',
    [int]$DelaySeconds = 60,
    [switch]$StartNow,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'

if (-not (Test-Path $pythonw)) {
    Write-Host "HATA  $pythonw bulunamadı."
    Write-Host '      Önce sanal ortamı kur: py -3 -m venv .venv; .venv\Scripts\pip install -r requirements.txt'
    exit 1
}

$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $pythonw -Argument '-m app tray' -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
# Oturum açılır açılmaz ağ ve tepsi hazır olmayabiliyor; gecikme ISO 8601 süresi olarak yazılır.
$trigger.Delay = 'PT{0}S' -f $DelaySeconds
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew
$task = New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description 'Pigeon günlük haber bülteni (tepsi uygulaması)'

if ($DryRun) {
    Write-Host "Görev adı      : $TaskName"
    Write-Host "Kullanıcı      : $user (yalnız oturum açıkken, yönetici yetkisi olmadan)"
    Write-Host "Tetikleyici    : oturum açılışı, $DelaySeconds sn gecikmeli"
    Write-Host "Program        : $pythonw"
    Write-Host "Argümanlar     : -m app tray"
    Write-Host "Çalışma klasörü: $root"
    Write-Host 'Ayarlar        : pilde de çalışır, süre sınırı yok, ikinci kopya başlatılmaz'
    Write-Host 'DryRun: görev kurulmadı.'
    exit 0
}

Register-ScheduledTask -TaskName $TaskName -InputObject $task -Force | Out-Null
Write-Host "OK  '$TaskName' görevi kuruldu: oturum açılışından $DelaySeconds sn sonra Pigeon tepside başlayacak."

if ($StartNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host 'OK  Pigeon şimdi başlatıldı.'
}
