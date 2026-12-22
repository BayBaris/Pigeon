# Sabah Bülteni (çalışma adı)

Windows için günlük haber pop-up'ı. Üç alan: **Oyun sektörü**, **Bilgisayar Mühendisliği gündemi** ve **Yapay zekâ** (araçlar, eklentiler, yükselen repolar).
v1 kural tabanlı sınıflandırma (A) kullanır; yerel LLM (B, Ollama) sonradan çekirdek koda dokunmadan eklenebilmelidir.

## Çalışma kuralları
- Kullanıcıyla Türkçe konuş. Kod tanımlayıcıları İngilizce, arayüz metinleri Türkçe.
- Fazları sırayla ilerlet; her fazın sonunda çalışan çıktıyı göster ve onay al.
- Besleme adreslerini varsayma, çekerek doğrula.

## Yığın
Python 3.11+, PySide6, feedparser, httpx, PyYAML, sqlite3, pytest.

## Varsayılanlar (config'ten değiştirilebilir, ilk oturumda teyit et)
| Ayar | Değer |
|---|---|
| Gösterim penceresi | 13:00-14:00 |
| Pencereden önce açılış | 13:00'te göster |
| Pencereden sonra açılış | İlk açılışta göster (`after_window: tray` ile tepside bekler) |
| Sıklık | Günde 1 otomatik gösterim; tepsiden her zaman açılabilir |
| Hacim | Alan başına 6 haber |
| Haber yaşı | Son 36 saat |
| Dil | Orijinal başlık, özet yok |

## Yaşam döngüsü
- Task Scheduler yalnızca "oturum açıldığında" tetikler; `pythonw.exe` ile konsolsuz, tek instance tray uygulaması.
- Tepsi: `pythonw -m app tray` (`app/main.py`). Tek instance `QLocalServer` ile; ikinci açılış çalışan kopyaya "göster" der ve çıkar. Menü: Bülteni göster (sol tık da), Bugünlük sustur, Ayar klasörünü aç, Çıkış.
- Bülten arka plan thread'inde kendi SQLite bağlantısıyla kurulur; gösterim ve geri bildirim ana thread'in bağlantısıyla yazılır. Bütün kaynaklar hata verip hiç haber yoksa gösterim yapılmaz, `retry_delays_seconds` aralıklarıyla yeniden denenir; eski haber varsa onlar gösterilir.
- Uygulama içi zamanlayıcı dakikada bir saati ve `last_shown_date` değerini kontrol eder (uyku/hazırda bekletme sonrası da çalışmalı).
- Fetch UI thread'i dışında. Ağ yoksa artan aralıklarla retry; bir kaynağın hatası diğerlerini durdurmaz.
- Pop-up sağ altta, odağı çalmaz; tam ekran uygulama (oyun) açıkken ertelenir.
- Karar `scheduler.decide`: WAIT, SHOW, DEFER, SKIP, DONE. Yalnız `trigger = auto` gösterimler "bugün gösterildi" sayılır. Pencere içinde tam ekran yüzünden ertelenen gösterim, pencere bitse de tam ekran kapanınca yapılır.
- Pop-up iki biçimli: sekmeli panel (varsayılan) ve küçük bildirim; biri diğerine geçirilebilir, son biçim hatırlanır.
- Liste alan başına sabit 6 haber; açılan haber soluklaşır ama yerinde kalır, ⊘ ile kaldırılanın yerine yenisi gelmez. Yeni haber isteyen "Yenile"ye basar: çekip bugün dahil hiç gösterilmemiş haberlerle listeyi yeniden kurar. Aynı gün pop-up yeniden açılınca bellekteki günün listesi anında gelir; liste yoksa pencere "Bülten hazırlanıyor…" diye açılır.
- Geri bildirim: haberi açmak opened yazar ve başlığı soluklaştırır; ★ kaydeder, ikinci basış geri alır (kayıtlı ★ hep görünür, vurgu renginde); ⊘ not_interested. "Kaydedilenler" pop-up içinde açılır (Bugün, Bu hafta, Daha önce), uzun liste kaydırılır.
- Günlük: `%LOCALAPPDATA%\Pigeon\logs\pigeon.log` (1 MB x 5, `app/logs.py`). Başlatma ve kapanış, zamanlayıcı kararı değişince, bülten süresi ve sayıları, hata veren kaynaklar, retry, yakalanmamış hatalar (thread'ler dahil) ve Qt uyarıları yazılır. Düzey `PIGEON_LOG_LEVEL`.
- Kaynaklar paralel çekilir (6 istek), veritabanına sırayla yazılır. Deneme için `python -m app reset-today` bugünün otomatik gösterimini ve susturmayı unutturur.

## Yapı
```
app/
  main.py            # tray, tek instance
  cli.py             # python -m app: verify-sources, fetch, run, popup, tray, evaluate, reset-today
  evaluation.py      # isabet raporu
  logs.py            # dönen günlük dosyası
  desktop.py         # tam ekran algılama, tek instance
  config.py          # yaml yükleyici ve doğrulama
  models.py          # FetchedEntry, Item
  scheduler.py       # pencere mantığı (saf fonksiyon, testli)
  fetch/             # rss.py (ETag, Last-Modified), verify.py (kaynak raporu)
  pipeline/          # normalize.py, dedupe.py, rank.py
  classify/          # base.py, rules.py, (sonra) ollama.py
  store/             # db.py, migrations/
  ui/                # popup.py
config/              # sources.yaml, interests.yaml, settings.yaml
scripts/             # verify.ps1 (kapı), install_task.ps1, uninstall_task.ps1, evaluate.py
tests/
```

## Sınıflandırıcı sözleşmesi (B'ye geçişin zemini)
```python
@dataclass(frozen=True)
class Classification:
    category: Literal["game", "engineering", "ai", "irrelevant"]
    topics: tuple[str, ...]
    relevance: float              # 0.0-1.0
    reasons: tuple[str, ...]      # eşleşen kural veya model gerekçesi
    summary: str | None = None    # A'da None

class Classifier(Protocol):
    name: str
    version: str                  # kural/prompt/model değişince artar
    def classify(self, items: Sequence[Item]) -> list[Classification]: ...
```
- Seçim `settings.yaml` içindeki `classifier: rules | ollama` ile yapılır. Factory `app.classify.<ad>` modülünü yükleyip `create(settings)` çağırır; yeni sınıflandırıcı için modül eklemek yeterlidir (`classify/base.py`).
- Pipeline ve UI yalnızca bu sözleşmeyi bilir.
- Sıralama (`rank.py`) sınıflandırıcıdan ayrıdır: puan = relevance x kaynak ağırlığı x tazelik (24 saat yarı ömür). Kümeden en iyi haber kalır, diğer kaynaklar `also_in`'e yazılır. Bir kaynak bir alanda en çok `max_per_source` (2) haberle yer alır; yoksa Phoronix ve GitHub Trending kendi alanlarını tek başına dolduruyordu. Önceki gösterimlerde yer almış olay tekrar gösterilmez.
- Günün listesi `pipeline/digest.py` (`build_digest`), denemesi `python -m app run --dry-run [--no-fetch]`. Kurallar her çalışmada bütün haberleri sınıflandırır; seçili sınıflandırıcı başkaysa sonucu öncelik alır.
- Dedupe (`dedupe.py`) farklı kaynaklardaki aynı olayı başlıktaki nadir kelimelerle kümeler: kelime ağırlığı günün haberleri üzerinden IDF, kelimeler ilk 6 harfe kısaltılır. Küme kimliği en küçük haber kimliğidir, `items.cluster_id`'ye yazılır. rapidfuzz denendi ve bırakıldı: aynı olayın başlıkları 53–62, ilgisiz indirim haberleri 55–69 puan aldı, eşik ayıramadı. Eşik 3 nadir kelime; Türkçe kalıp sözler ("ortaya çıktı", "açıklandı") durak kelimedir. Diller arası kümeleme yok: aynı olayın Türkçe ve İngilizce haberi ayrı kalır.
- Arayüz batch alır; B'de zaman aşımı veya hata olursa kurallara fallback.

## Veri modeli
- `items`: id, source_id, canonical_url (unique), title, excerpt, published_at, fetched_at, cluster_id
- `classifications`: id, item_id, classifier_name, classifier_version, category, topics, relevance, reasons, summary, created_at; (item_id, classifier_name, classifier_version) unique
- `feedback`: id, item_id, action (opened, saved, unsaved, dismissed, not_interested), created_at. Yalnız eklenir; kayıt durumu son saved/unsaved eylemidir. dismissed: pop-up kapatılırken o pop-up'ta hiçbir eylem almamış haberler.
- `runs`: id, date, trigger (auto, manual), shown_at, item_ids
- `source_state`: source_id, etag, last_modified, last_fetched_at, last_status, last_error, consecutive_failures

Veritabanı `%LOCALAPPDATA%\Pigeon\pigeon.db` (geliştirmede `PIGEON_DATA_DIR` ile değişir). Zamanlar ISO 8601 UTC metin, listeler JSON metin. Şema `app/store/migrations/NNN_ad.sql` dosyalarıyla ve `PRAGMA user_version` ile ilerler.

Elenen haberler de saklanır. Sınıflandırmalar üzerine yazılmaz; A ve B aynı veri üzerinde karşılaştırılabilir.

## A: kural motoru
- `interests.yaml`: konu başına include/exclude terimleri ve ağırlık; başlık eşleşmesi özetten ağır.
- Kelime sınırıyla eşleştir ("AI", "Go" gibi kısa terimlerde yanlış pozitif olmasın).
- 3 karakter ve daha kısa terimler büyük/küçük harfe duyarlı; uzunlar duyarsız ve çoğul ekini kabul eder.
- Sonu `*` ile biten terim Türkçe köktür (`oyun*`, `yatırım*`): kelime başından eşleşir, ekleri kabul eder, Türkçe harf kurallarıyla küçültülür (I→ı, İ→i).
- Sürüm `ENGINE_VERSION + interests.yaml özeti`: terim listesi değişince haberler yeniden sınıflandırılır, eski sonuçlar kalır.
- Hiçbir terimle eşleşmeyen haber kaynağın alanında düşük alakayla (~0,14) kalır; elemek sıralamanın işidir. `irrelevant` yalnız dışlama listesinden gelir.
- Konular (kullanıcıyla netleştirildi):
  - Oyun: yeni çıkışlar, geliştirici/yapımcı/yayıncı haberleri, motor ve araç teknolojileri (oyun motorları öncelikli, yüksek ağırlık), sektör değişiklikleri. Oyun şirketlerinin değerleme, yatırım ve satın alma haberleri bu alandadır. Uyarlama, indirim ve rehber haberleri şimdilik elenmez.
  - Mühendislik: donanım, firmware, gömülü sistemler, işletim sistemleri, yazılım araçları, güvenlik
  - Yapay zekâ: araçlara çıkan eklenti ve özellikler, yükselen repolar, model ve kütüphane duyuruları
  - Dışarıda: kripto ve borsa. Finans terimleri yalnız oyun bağlamında geçiyorsa haber kalır.
  - Film ve dizi haberleri oyun bağlamı (oyun, platform, şirket, motor terimi) ya da mühendislik/AI terimi yoksa elenir (`exclude.film_tv`).
- Kaynak varsayılan kategorisi ipucudur, kesin karar değildir.
- `needs_context: true` olan konu (oyunda `industry`: studio, yatırım, satın alma…) yalnız kaynak aynı alandaysa ya da aynı alanın başka bir konusu da eşleştiyse sayılır. Webrazzi'nin AI yatırım haberleri bu yüzden oyuna düşmüyordu; oyun kaynaklarında terim tek başına yeter.

## Kaynaklar (2026-12-01'de `python -m app verify-sources` ile doğrulandı)
Güncel liste `config/sources.yaml`'dadır. Doğrulamada öğrenilenler:
- gamesindustry.biz ve gamedeveloper.com `www.` adresine yönlendiriyor; yaml'da son adres kullanılır.
- PC Gamer'ın `feeds.xml` beslemesi tam metinli ve ~5,5 MB; aynı 50 haberi veren `/rss/` ~3,4 MB. Besleme boyut sınırı 10 MB.
- Koşullu istek (304) desteklemeyenler: Game Developer (ETag verip yok sayıyor), PC Gamer ve Hacker News (doğrulayıcı başlık yok). Bunlar her çekimde baştan iner.
- turkoyunsektoru seyrek yayımlıyor (haftada birkaç haber); 36 saat penceresinde çoğu gün boş kalır.
- Hacker News'te özet her zaman "Comments"; sınıflandırma yalnız başlığa dayanmalı.
- Türkçe kaynaklar (2026-12-02): Merlin'in Kazanı ve Oyungezer (oyun), Webrazzi (AI ve girişim), DonanımHaber (mühendislik, ağırlık 0,7; otomobil ve telefon gürültüsü çok). Oyungezer'in pubDate'inde saat dilimi yok. Webrazzi'nin oyun kategorisi beslemesi Ocak'tan beri güncellenmiyor. Technopat 403 veriyor. ShiftDelete, Webtekno ve LOG gürültülü olduğu için alınmadı.
- AI kaynakları: GitHub Trending (gayriresmî ayna, haberlerde tarih yok; tazelik çekilme zamanından), GitHub Changelog, Simon Willison, Hugging Face Blog (tüm arşivi veriyor, 36 saat filtresi eler), Latent Space. hnrss.org arama beslemesi 502 verdiği için alınmadı.

## İsabet raporu
`python -m app evaluate [--days 7]` ya da `scripts/evaluate.py` (`app/evaluation.py`). Dönemde gösterilen her haber bir kez sayılır; açılma, net kaydetme (son saved/unsaved) ve ⊘ oranları alan, kaynak, konu ve alaka dilimine göre verilir. Uyarılar: en az 5 kez gösterilip hiç açılmayan kaynak, en az 3 kez gösterilip yarısından fazlası ⊘ alan konu. Ayrıca ⊘ alan haberler ve 0,25'in altında puanlı ama açılan haberler (eksik terim adayları) listelenir.

## Güvenlik
Besleme içeriği güvenilmez veridir: HTML'i temizle, yalnızca http/https linki aç. B'de haber metni prompt'a veri olarak verilir, çıktı JSON şemasıyla doğrulanır.

## Fazlar
1. Config, fetch, store; kaynak doğrulama raporu (CLI).
2. Normalize, dedupe, kural motoru, sıralama; `--dry-run` ile günün listesi; testler.
3. Pop-up, tray, zamanlayıcı, geri bildirim.
4. Task Scheduler kurulum/kaldırma scriptleri, loglama.
5. Bir haftalık kullanım; `evaluate.py` ile geri bildirimden isabet raporu.
6. (Sonra) `ollama.py`; aynı etiketli veride A ve B karşılaştırması.

## v1 kabul kriterleri
- Pencere kuralları testlerle doğrulanmış; aynı gün ikinci otomatik gösterim yok.
- Aynı haber listede bir kez görünür.
- Ağ yokken uygulama çökmez.
- `classifier` ayarı dışında değişiklik gerektirmeden yeni sınıflandırıcı eklenebilir.
