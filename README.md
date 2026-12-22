# Pigeon

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
![Dil](https://img.shields.io/github/languages/top/BayBaris/Pigeon?style=for-the-badge)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?style=for-the-badge&logo=windows&logoColor=white)
![Yıldız](https://img.shields.io/github/stars/BayBaris/Pigeon?style=for-the-badge)
![Lisans](https://img.shields.io/github/license/BayBaris/Pigeon?style=for-the-badge)
![Son commit](https://img.shields.io/github/last-commit/BayBaris/Pigeon?style=for-the-badge)
![Durum](https://img.shields.io/badge/Durum-Aktif%20geli%C5%9Ftirme-2EA043?style=for-the-badge)

Özelleştirilmiş haber başlıklarınız için yerel haberci: Windows'ta her gün bir kez sağ altta açılan, oyun sektörü, bilgisayar mühendisliği ve yapay zekâ haberlerini toplayan bir bülten.

## 🍞 Hakkında

Kendi günlük haber ihtiyacım için başladığım kişisel bir proje. Pigeon tepside sessizce çalışır, RSS kaynaklarını kendisi çeker, haberleri kurallarla üç alana ayırır ve her gün bir kez, odağı çalmadan kısa bir liste gösterir.

- **Üç alan, alan başına 6 haber:** Oyun sektörü, Bilgisayar mühendisliği, Yapay zekâ
- **17 kaynak:** GamesIndustry.biz, Game Developer, PC Gamer, IGN, Hacker News, Ars Technica, Phoronix, GitHub Trending, Hugging Face ve diğerleri; Türkçe tarafta Merlin'in Kazanı, Oyungezer, Webrazzi, DonanımHaber ve Türk Oyun Sektörü
- **Kural tabanlı sınıflandırma:** başlık ve özetteki terimler kelime sınırıyla eşleşir; Türkçe kökler eklerle birlikte tanınır
- **Tekrarsız liste:** farklı kaynaklardaki aynı olay tek satırda gösterilir, diğer kaynaklar "+3" olarak yazılır
- **Doğru zamanda gösterim:** günde bir kez, 13:00'ten sonraki ilk fırsatta açılır; tam ekran bir oyun ya da sunum açıksa kapanana kadar bekler
- **Geri bildirim:** okunan haber soluklaşır, ★ ile kaydedilir, ⊘ ile kaldırılır; bu tepkilerden isabet raporu çıkar
- **Yerel ve hafif:** veriler bilgisayarında, SQLite'ta kalır; hesap ya da sunucu gerekmez

## Görseller

![Sekmeli panel](Media/popup-panel.png)

![Küçük bildirim biçimi](Media/popup-compact.png)

![Kaydedilenler](Media/popup-saved.png)

## Kurulum

### Gereksinimler

| Gereksinim | Sürüm |
|---|---|
| İşletim sistemi | Windows 10 ya da 11 |
| Python | 3.11 ya da üstü |
| Bağımlılıklar | PySide6, feedparser, httpx, PyYAML (`requirements.txt`) |

### Windows

Depoyu indir ya da klonla, sonra klasörde:

```powershell
py -3 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

Oturum açılışında kendiliğinden başlaması için Görev Zamanlayıcı görevini kur. `-StartNow` görevi hemen de başlatır:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_task.ps1 -StartNow
```

`-ExecutionPolicy Bypass` yalnız bu çalıştırma için geçerlidir, sistem ayarını değiştirmez. Görev yönetici yetkisi istemez ve oturum açılışından 60 saniye sonra başlar. Kurmadan ne yapacağını görmek için `-DryRun` ekle.

Kaldırmak için:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\uninstall_task.ps1
```

Kaldırma veritabanına ve günlüğe dokunmaz; ikisi de `%LOCALAPPDATA%\Pigeon` altındadır.

## Kullanım

- Bülten her gün 13:00'te bir kez açılır. Bilgisayar daha geç açılırsa bülten o zaman gelir. 14:00'ten sonra kendiliğinden gelmesini istemiyorsan `settings.local.yaml` dosyasına `after_window: tray` yaz; Pigeon tepside bekler.
- Tepsi simgesine sol tıklamak bülteni her zaman açar. Sağ tık menüsünde Bülteni göster, Bugünlük sustur, Ayar klasörünü aç ve Çıkış vardır.
- Bir habere tıklamak onu tarayıcıda açar. Üzerine gelince ★ kaydeder (ikinci basış geri alır), ⊘ listeden kaldırır.
- Sağ üstteki düğme paneli küçük bildirim biçimine geçirir; son seçilen biçim hatırlanır.
- Alttaki "Yenile" kaynakları yeniden çeker ve henüz gösterilmemiş haberlerle listeyi yeniden kurar. "Kaydedilenler" kaydettiğin haberleri Bugün, Bu hafta ve Daha önce diye gruplar.

### Komut satırı

| Komut | Ne yapar |
|---|---|
| `python -m app verify-sources` | kaynakları çeker, her biri için doğrulama raporu basar |
| `python -m app run --dry-run` | günün listesini konsola basar, gösterimi kaydetmez |
| `python -m app popup` | günün listesini pop-up olarak önizler |
| `python -m app tray` | tepsi uygulamasını başlatır |
| `python -m app evaluate --days 7` | açılan, kaydedilen ve ⊘ oranlarıyla isabet raporu basar |

## Yapılandırma

Ayarlar `config/` klasöründedir:

| Dosya | İçerik |
|---|---|
| `settings.yaml` | gösterim saatleri, alan başına haber sayısı, haber yaşı (36 saat), sıralama |
| `sources.yaml` | RSS kaynakları, varsayılan alanları ve ağırlıkları |
| `interests.yaml` | konu ve terim listesi, ağırlıklar, dışlanan konular (kripto, borsa, film ve dizi) |

Kişisel değişiklikleri `config/settings.local.yaml` dosyasına yaz. Dosya yalnız değiştirdiğin anahtarları içerir ve depoya girmez:

```yaml
display_window: {start: "11:00", end: "12:00"}
```

`interests.yaml`'da sonu `*` ile biten terimler Türkçe köktür ve ekli halleriyle eşleşir (`oyun*` → oyunları, oyuncu).

## 🍞 Teknik Bilgiler

| | |
|---|---|
| Dil | Python 3.11+ |
| Arayüz | PySide6 (Qt 6): tepsi simgesi, çerçevesiz ve odak çalmayan pop-up |
| Veri | SQLite, sürümlenen migration dosyalarıyla |
| Ağ | httpx ile koşullu istek (ETag, Last-Modified), 6 kaynak paralel |
| Besleme | feedparser; HTML temizlenir, yalnız http ve https bağlantıları açılır |
| Test | pytest |

Öne çıkan kararlar:

- **Değiştirilebilir sınıflandırıcı:** pipeline ve arayüz yalnız bir `Classifier` sözleşmesini tanır. Yeni bir sınıflandırıcı (örneğin yerel bir dil modeli) `app/classify/` altına bir modül eklenip ayarda seçilerek devreye girer; hata verirse kurallara düşülür.
- **Tekrar ayıklama:** aynı olayın farklı kaynaklardaki haberleri, başlıklarındaki o güne özgü nadir kelimelerle (IDF) kümelenir.
- **Sıralama:** puan = alaka × kaynak ağırlığı × tazelik (24 saatte yarıya iner); bir kaynak bir alanda önce en çok 2 haberle yer alır.
- **Zamanlayıcı:** gösterim kararı saf ve testli bir fonksiyondur; uygulama dakikada bir sorar, uykudan dönüşte kaçan gösterimi yakalar.

Proje yapısı:

```
app/
  main.py          tepsi uygulaması, zamanlayıcı, geri bildirim
  cli.py           komut satırı
  scheduler.py     gösterim penceresi kararı
  fetch/           RSS çekimi ve kaynak doğrulama
  pipeline/        normalleştirme, tekrar ayıklama, sıralama, günün listesi
  classify/        sınıflandırıcı sözleşmesi ve kural motoru
  store/           SQLite deposu ve migration'lar
  ui/popup.py      pop-up
  evaluation.py    isabet raporu
config/            ayarlar, kaynaklar, ilgi alanları
scripts/           kurulum, kaldırma, doğrulama kapısı, rapor
tests/
```

## Geliştirici kurulumu

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
```

`verify.ps1` testleri çalıştırır. Geliştirme sırasında veritabanını başka bir klasöre almak için `PIGEON_DATA_DIR`, günlük ayrıntısını artırmak için `PIGEON_LOG_LEVEL=DEBUG` kullanılabilir. Günlük dosyası `%LOCALAPPDATA%\Pigeon\logs\pigeon.log` altındadır.

## Lisans ve Teşekkürler

Kod MIT lisansıyla yayımlanmıştır (`LICENSE`). Haber başlıkları ve özetleri ilgili yayıncılara aittir; Pigeon bunları yalnızca bilgisayarında saklar ve bağlantı olarak açar.

Pigeon şu açık kaynak projelerin üzerinde çalışır: [PySide6](https://doc.qt.io/qtforpython-6/) (LGPL), [feedparser](https://github.com/kurtmckee/feedparser), [httpx](https://www.python-httpx.org/), [PyYAML](https://pyyaml.org/) ve [pytest](https://pytest.org/).

## 💃 Benimle İletişim

[![LinkedIn](https://img.shields.io/badge/LinkedIn-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/baybarisk)
[![GitHub](https://img.shields.io/badge/GitHub-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/BayBaris)
[![Instagram](https://img.shields.io/badge/Instagram-E4405F?style=for-the-badge&logo=instagram&logoColor=white)](https://www.instagram.com/baybarisk/)

Barış Karakaya · Bilgisayar Mühendisi · Game Designer · Gamification
