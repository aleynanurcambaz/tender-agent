# İhale asistanı: prototip

Son günlerin ihale ilanlarını toplar ve her uydurma firma için uygunluğa göre sıralar. Başvuru yapmaz; son kararı her zaman kullanıcı verir.

## Akış (LangGraph, `orkestrator.py`)

```
tara ──> oku x N ──> dogrula ──> elestir x N ──> orkestre ──> ele x (firma x ilan) ──> sirala ──> raporla x F ──> insan
          ▲                                          │
          └──────────── yeniden oku ─────────────────┘  (alıntı yok ya da eleştirmen itiraz etti; karar LLM'de, en fazla 2 tur kodda)
```

| Düğüm | Tip | Ne yapar |
|---|---|---|
| `tara` | araç düğümü | Resmi Gazete ihale ilanlarını ve `ilanlar_elle/` klasörünü okur. |
| `oku` | LLM agent, paralel (Send API) | **İlan okuyucu:** ilanı kriterlere çevirir, her kritere ilandan birebir alıntı ekler. |
| `dogrula` | deterministik doğrulayıcı | Alıntılar ilan metninde var mı diye bakar, bulunamayanları işaretler. |
| `elestir` | LLM agent, paralel (Send API) | **Eleştirmen (critic):** okuyucudan ayrı bir bağlamda, metinde bulunan her alıntının kriteri (tür, oran, tutar) gerçekten destekleyip desteklemediğine bakar. Onay ya da sorun listesi döndürür. Satış/kiralama ilanlarında çağrılmaz; hata verirse akış durmaz. |
| `orkestre` | LLM agent, hibrit | **Orkestratör:** doğrulayıcının ya da eleştirmenin sorun bulduğu her ilan için "yeniden oku" (okuyucuya ek talimatla) ya da "kabul et" kararı verir. Sınırlar kodda: en fazla 2 tur, uydurma kimlikler yok sayılır, LLM hata verirse ilan yeniden okunur. Sorun yoksa LLM çağrılmaz. |
| `ele` | LLM agent, paralel | **Ön eleme:** kriterleri firma profiliyle karşılaştırır, 0-100 puan ve "incele / belki / uygun değil" kararı verir. |
| `sirala` | kod | Her firma için puana göre sıralı bir liste çıkarır. |
| `raporla` | LLM agent, firma başına paralel | **Raporlayıcı:** her firma için brifing yazar: öncelikli ihaleler, eksikler, yaklaşan tarihler. Uydurma kimlikleri atar. Aday ihale yoksa LLM çağrılmaz. |
| `insan` | insan onayı (interrupt) | Sistem durur, kullanıcı ilgilendiği ihaleleri seçer. |

Her ilan yalnızca bir kez okunur; ön eleme ise her firma için ayrı çalışır. Böylece aynı ilan listesi her firmada farklı sıralanır.

## Çalıştırma

```bash
cd prototip
uv run streamlit run app.py                     # arayüz (demo)
uv run calistir.py --gun 3                      # komut satırı
uv run python test_orkestre.py                  # orkestratör testi (LLM çağırmaz)
uv run calistir.py --sadece-tara --gun 7        # LLM çağırmadan ilanları listeler
```

Sonuçlar `veri/sonuclar/` altında önbelleklenir. Aynı ilan LLM'e ikinci kez gönderilmez. Bu yüzden demodan önce bir kez çalıştırmak, demoyu hızlandırır.

## Uydurma firmalar

`firmalar/` altında üç uydurma firma var: bilişim, inşaat ve tıbbi malzeme. Yeni bir firma eklemek için aynı alanları içeren bir JSON dosyası koymak yeterli.

## Ölçüm

```bash
uv run olcum.py etiket-dosyasi --gun 14   # olcum/etiketler.csv dosyasını oluşturur
# ekip "uygun" sütununa e / h yazar
uv run calistir.py --gun 14 --secimsiz    # sistem tahminleri
uv run olcum.py hesapla                   # precision / recall
LLM_BACKEND=api uv run model_karsilastir.py  # aynı ilanlar Opus / Sonnet / Haiku / karma ile
```

Model karşılaştırmasının 16 Aralık sonuçları: `olcum/model_karsilastirma.md`.

## LLM arka ucu

| Ortam değişkeni | Ne yapar |
|---|---|
| `LLM_BACKEND=claude-cli` (varsayılan) | Yerel `claude -p` çalışır ve Claude Code'a giriş yapılmış üyeliği kullanır. Yalnızca ekibin kendi az sayıdaki denemeleri için. |
| `LLM_BACKEND=api` | Anthropic API kullanılır. Kimlik için `ANTHROPIC_API_KEY` ya da `ant auth login` gerekir. Ölçüm ve demo bu arka uçla yapılmalı. |
| `LLM_MODEL` / `LLM_EFFORT` | Varsayılan değerler `claude-opus-5-5` ve `low`. |

## İlan kaynakları

- **Resmi Gazete, "Artırma, Eksiltme ve İhale İlânları":** Herkese açıktır; ilanlar kendini dürüstçe tanıtan bir User-Agent ile ve istekler arasında 1 saniye beklenerek alınır. Günde yaklaşık 9 ilan gelir, çoğu 4734 dışıdır.
- **`ilanlar_elle/`:** Bu klasöre `.txt`, `.md` veya `.pdf` biçiminde ilan metni koyun; tarama sırasında o metinler de okunur. Tarayıcıyla kopyaladığınız EKAP ya da ilan.gov.tr ilanları buraya konur.
- **ilan.gov.tr API'si kullanılmıyor.** Tarayıcı dışındaki istemcilere 403 döndürüyor. Tarayıcı taklidiyle bu engel aşılmaz.
## Gözetimsiz çalıştırma, sınırlar ve hata politikası

Bkz. [RUNBOOK.md](RUNBOOK.md). Kritik yol ölçümü: `LLM_BACKEND=api uv run kritik_yol.py`.
