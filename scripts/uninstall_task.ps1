# Pigeon'un Görev Zamanlayıcı görevini durdurup kaldırır; veritabanına ve günlüğe dokunmaz.
# Kullanım: powershell -ExecutionPolicy Bypass -File scripts\uninstall_task.ps1 [-DryRun]
param(
    [string]$TaskName = 'Pigeon',
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue

if (-not $task) {
    Write-Host "'$TaskName' adında görev yok; kaldırılacak bir şey bulunmadı."
    exit 0
}

if ($DryRun) {
    Write-Host "Kaldırılacak görev: $TaskName (durum: $($task.State))"
    Write-Host 'DryRun: görev kaldırılmadı.'
    exit 0
}

if ($task.State -eq 'Running') {
    Stop-ScheduledTask -TaskName $TaskName
}
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "OK  '$TaskName' görevi kaldırıldı."
Write-Host "    Veriler duruyor: $env:LOCALAPPDATA\Pigeon (silmek istersen bu klasörü sil)."
Write-Host '    Pigeon elle başlatıldıysa tepsideki simgeden Çıkış ile kapat.'
