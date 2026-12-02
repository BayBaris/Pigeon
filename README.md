# Pigeon
Özelleştirilmiş haber başlıklarınız için yerel haberci

Windows'ta her gün bir kez, sağ altta açılan bir haber bülteni. Oyun sektörü, bilgisayar mühendisliği
ve yapay zekâ haberlerini RSS kaynaklarından toplar, kurallarla sınıflandırır ve alan başına 6 haber
gösterir.

## Kurulum

Gerekenler: Windows 10/11 ve Python 3.11 ya da üstü.

```powershell
py -3 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

Oturum açılışında kendiliğinden başlaması için Görev Zamanlayıcı görevini kur. `-StartNow` görevi
hemen de başlatır:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_task.ps1 -StartNow
```

`-ExecutionPolicy Bypass` yalnız bu çalıştırma için geçerlidir; sistem ayarını değiştirmez. Görevi
kurmadan ne yapacağını görmek için `-DryRun` ekle.

Kaldırmak için:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\uninstall_task.ps1
```

Kaldırma veritabanına ve günlüğe dokunmaz; ikisi de `%LOCALAPPDATA%\Pigeon` altındadır.

## Kullanım

- Bülten her gün 11:00–12:00 arasında bir kez açılır. Tam ekran bir oyun ya da sunum açıksa
  kapanana kadar bekler.
- Tepsi simgesine sol tıklamak bülteni her zaman açar. Sağ tık menüsünde "Bugünlük sustur" ve
  "Ayar klasörünü aç" vardır.
- Bir habere tıklamak onu tarayıcıda açar. Üzerine gelince ★ kaydeder, ⊘ listeden kaldırır.
  Kaydedilenler pop-up'ın altından açılır.

## Ayarlar

`config/` klasöründe:

| Dosya | İçerik |
|---|---|
| `settings.yaml` | gösterim saatleri, alan başına haber sayısı, haber yaşı |
| `sources.yaml` | RSS kaynakları, alanları ve ağırlıkları |
| `interests.yaml` | konu ve terim listesi, dışlanan konular |

Kişisel değişiklikleri `settings.local.yaml` dosyasına yaz. Yalnız değiştirdiğin anahtarları içerir
ve depoya girmez:

```yaml
display_window: {start: "10:00", end: "11:00"}
```

## Komut satırı

| Komut | Ne yapar |
|---|---|
| `python -m app verify-sources` | kaynakları çeker, doğrulama raporu basar |
| `python -m app run --dry-run` | günün listesini konsola basar, gösterimi kaydetmez |
| `python -m app popup` | günün listesini pop-up olarak önizler |
| `python -m app tray` | tepsi uygulamasını başlatır |
| `python -m app evaluate --days 7` | açılan, kaydedilen ve ⊘ oranlarıyla isabet raporu |

Günlük dosyası: `%LOCALAPPDATA%\Pigeon\logs\pigeon.log`.

## Geliştirme

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
```

## Lisans

MIT
