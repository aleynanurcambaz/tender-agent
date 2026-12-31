# Runbook: gözetimsiz çalıştırma

Bu belge sistemin insan başında olmadan nasıl çalıştırılacağını, hangi sınırlarla çalıştığını ve bir şey ters gidince ne olduğunu tanımlar.

## Komut

```bash
cd prototip
LLM_BACKEND=api uv run calistir.py --gun 3 --secimsiz
```

- `--secimsiz`: insan onayı adımında beklemez; liste ve brifingler üretilir, seçim boş geçilir.
- Gereken: `ANTHROPIC_API_KEY` (yalnız `.env` içinde; repoya girmez), `uv`.
- Önce kontrol: `uv run python test_orkestre.py` (LLM çağırmaz, 8 senaryo).

## Sınırlar (kodda sabit)

| Sınır | Değer | Nerede |
|---|---|---|
| Yeniden okuma turu | en fazla 2 | `orkestrator.MAX_TUR` |
| Aynı anda LLM çağrısı | 4 | `orkestrator.PARALELLIK` -> `max_concurrency` |
| Graf adım tavanı | 25 (en uzun yol yaklaşık 13) | `orkestrator.RECURSION_LIMIT` -> `recursion_limit` |
| Çağrı başına zaman aşımı | 600 sn (`claude -p`) | `llm._claude_cli` |
| Çağrı başına deneme | 2, yalnız geçici ya da biçim hatasında | `llm.DENEME` |
| Agent turu ve araçları | tek tur, araç yok (`--tools ""`), oturum kaydı yok | `llm._claude_cli` |
| Yanıt uzunluğu | 16 000 token | `llm._api` |
| İlan metni | ilk 60 000 karakter | `agentlar.ilan_oku`, `agentlar.elestir` |

## Hata ve fallback politikası

| Durum | Ne olur |
|---|---|
| Zaman aşımı, bozuk JSON, şemaya uymayan çıktı | 1 kez yeniden denenir; yine olmazsa `LLMHatasi`, öğe raporda HATA olarak görünür, akış sürer |
| Model reddi ya da `max_tokens` | Yeniden denenmez (kalıcı); öğe HATA olarak işaretlenir |
| API 429/5xx | Anthropic SDK kendisi yeniden dener |
| Güvenlik sınıflandırıcısı reddi | Sunucu taraflı fallback başka modelle tekrarlar |
| Orkestratör (LLM) hata verir ya da karar vermez | Sorunlu ilan varsayılan olarak yeniden okunur |
| Eleştirmen hata verir | Akış durmaz; ilan "onaylandı" sayılmaz, durumu "hata" olur |
| LLM uydurma kimlik ya da kriter numarası döndürür | Kod atar |
| Ön eleme puanı ile kararı çelişir | Kod kuralı uygular (60+ incele, 30-59 belki); düzeltme olay loguna yazılır |
| İki turdan sonra hâlâ doğrulanamayan alıntı | Raporda "doğrulanamadı" olarak kalır, gizlenmez |

## Yeniden başlatma ve maliyet

- Her agent çıktısı `veri/sonuclar/` altına JSON olarak yazılır (okuma, eleştiri, ön eleme, rapor). Çöken bir çalıştırma aynı komutla yeniden başlatılır; bitmiş adımlar LLM'e tekrar gönderilmez.
- Yazımlar ilan kimliği (ve eleştiride özetin hash'i) ile anahtarlanır; yeniden çalıştırmak aynı dosyayı yazar, yinelenen bir yan etki oluşmaz.
- Sistem dışarıya hiçbir şey göndermez (teklif, e-posta, e-imza yok).
- 27 ilan, 3 firma, boş önbellek: yaklaşık 139 sn ve 2,19 dolar (Opus 5.5). Önbellekten: 1 sn altı.

## Hook'lar (geliştirme sırasında, Claude Code)

- `PreToolUse` (`.claude/hooks/kural_kontrol.py`): EKAP ve ilan.gov.tr'ye istek ile `.env` erişimini exit 2 ile engeller.
- `Stop` (`.claude/hooks/testleri_calistir.py`): testler geçmeden işin bitmesine izin vermez.

## Performans ölçümü

`LLM_BACKEND=api uv run kritik_yol.py` grafı boş önbellekle bir kez çalıştırır; her aşamanın en yavaş çağrısını (kritik yol) ve dalların boşta bekleme süresini (slack) `veri/kritik_yol/sonuc.md` dosyasına yazar.
